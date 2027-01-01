#!/usr/bin/env python3
"""Starts Claude Code with this plugin against a stand-in server. Run it before each release.

    python3 tests/release.py [--claude PATH] [--carbon PATH] [--model NAME]

It needs Claude Code, signed in, and the `carbon` to be released. It asks a real
model a few short questions, for at most 1 USD a conversation, and says what they cost.

It reaches no Carbon server but its own, on 127.0.0.1. `carbon` is started
through a script that gives it a configuration made for this test, so it reads
neither your profiles nor your sign-in. Claude Code runs in its default
permission mode, with nobody at the keyboard: a question to a person counts as
a refusal there. One conversation runs in auto mode, to see a start denied.

Not tried here: the two files in settings/, agents on another machine, and what
a person sees when they are asked.
"""

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PREFIX = "mcp__plugin_carbon_carbon__"
READ = f"{PREFIX}lanes_get"
# What a helper without a start is told when it calls anything but the grounding.
NO_START = "No start of yours"
WORKSPACE = "w-5"
# The grant of each profile, which is named like its seat.
GRANTS = {"lead": "6f1c2a3b-0000-4000-8000-0000000000a1", "hand": "6f1c2a3b-0000-4000-8000-0000000000a2"}
TOOLS = {
    "cortex.ground": [],
    "notices.ack": ["note"],
    "lanes.get": ["label"],
    "lanes.land": ["label", "intent"],
    "pipelines.run": ["pipeline"],
    "tokens.exchange": ["grant", "session_label"],
    "tokens.renew": [],
    "me.set_current_workspace": [],
    "seats.get": ["seat"],
    "items.get": ["item"],
    "seats.set_brief": ["seat", "session"],
}
NEVER_OFFERED = ["tokens_", "me_set_current_workspace", "name_caller", "check_order"]
NEVER_OFFERED += ["helper_started", "helper_ended", "helper_begun", "start_failed", "turn_ended", "compacted", "run_ended"]
OWN = ["materialize", "discard", "patch", "land", "publish", "watch"]
# The texts that a coordinator and a worker start with, filled in.
ON_SEAT = (
    "You hold the seat `lead`. Ground in Carbon Forge, then read your seat's grounding, your brief, "
    "your notices and the items of your seat. Work from those."
)
ON_ITEM = (
    f"You hold the seat `hand`. Your item is `{WORKSPACE}/ITEM-1`. Ground in Carbon Forge, then read your "
    "seat's grounding, your brief, your notices and your item. Work from those."
)


def tried(lines):
    """Each call in what Claude Code wrote, with whether a helper made it, and by its id whether it was refused."""
    made, answers = [], {}
    for line in lines:
        content = (line.get("message") or {}).get("content")
        for part in content if isinstance(content, list) else []:
            if part.get("type") == "tool_use":
                made.append((bool(line.get("parent_tool_use_id")), part))
            elif part.get("type") == "tool_result":
                is_refused = part.get("is_error") is True and "Refused:" in json.dumps(part.get("content"))
                answers[part["tool_use_id"]] = is_refused
    return made, answers


def noted(notes):
    """What the hooks of the noting plugin were told, in the order it came."""
    files = sorted(notes.iterdir(), key=lambda file: file.stat().st_mtime_ns)
    return [json.loads(file.read_text()) for file in files]


def of(events, *names):
    return [event for event in events if event["hook_event_name"] in names]


def split(events):
    """What hooks were told of starts and helpers, and what of the calls of lanes_get."""
    return [e for e in events if e.get("tool_name") != READ], [e for e in events if e.get("tool_name") == READ]


def read_by_helpers(calls, lines):
    """What each helper that called lanes_get was answered, by the helper's id.

    Hooks and Claude Code's own lines both have the answers, and either may leave one out.
    """
    by = {call["tool_use_id"]: call["agent_id"] for call in of(calls, "PreToolUse") if call.get("agent_id")}
    told = [
        (call.get("tool_use_id"), call.get("tool_response", call.get("error")))
        for call in of(calls, "PostToolUse", "PostToolUseFailure")
    ]
    for line in lines:
        content = (line.get("message") or {}).get("content")
        parts = content if isinstance(content, list) else []
        told += [(part["tool_use_id"], part.get("content")) for part in parts if part.get("type") == "tool_result"]
    read = {helper: "" for helper in by.values()}
    for call, answer in told:
        if call in by:
            read[by[call]] += json.dumps(answer)
    return read


def reported_late(events):
    """The starts reported only after the turn they were made in had ended."""
    late = []
    for at, event in enumerate(events):
        if event not in of(events, "PostToolUse", "PostToolUseFailure"):
            continue
        call, by = event.get("tool_use_id"), event.get("agent_id")
        asked = [n for n, e in enumerate(events) if e in of([e], "PreToolUse") and e.get("tool_use_id") == call]
        between = events[asked[0] : at] if asked else []
        if not asked or any(e.get("agent_id") == by for e in of(between, "Stop", "SubagentStop")):
            late.append(call)
    return late


class Server(ThreadingHTTPServer):
    """A stand-in for a Carbon server. It notes each call and does nothing."""

    def __init__(self, api, text="This workspace is a stand-in for a test. Read lanes when you are asked to."):
        super().__init__(("127.0.0.1", 0), Handler)
        self.text = text
        self.api, self.calls, self.sessions, self.lock = api, [], {}, threading.Lock()
        # The seat of each session.
        self.seats = {}
        # How many seconds it takes to answer about an item, and whether it has.
        self.slow, self.item_told = 0, threading.Event()
        threading.Thread(target=self.serve_forever, daemon=True).start()

    def all_ended(self):
        """Whether each session was given back. The program may outlive Claude Code by a moment."""
        for _ in range(50):
            ended = {session for session, tool, _ in self.calls if tool == "seats.release"}
            if ended == set(self.sessions.values()):
                return True
            time.sleep(0.1)
        return False

    def answer(self, token, tool, args):
        with self.lock:
            if tool == "tokens.exchange":
                token = f"stand-in-{len(self.sessions) + 1}"
                self.sessions[token] = args["session_label"]
                self.seats[token] = next(s for s, g in GRANTS.items() if g == args["grant"])
                return {
                    "access_token": token,
                    "token_type": "Bearer",
                    "expires_in": 3600,
                    "grant": {"id": args["grant"], "seat": self.seats[token]},
                    "session": {"id": token, "label": args["session_label"]},
                }
            self.calls.append((self.sessions.get(token, "a person"), tool, args))
        if tool == "cortex.ground":
            return {"text": self.text}
        if tool == "pipelines.runs":
            return {"runs": []}
        if tool == "seats.get":
            above = [{"kind": "seat", "id": "id-lead", "label": "lead"}] if args["seat"] == "hand" else []
            chain = [*above, {"kind": "person", "user_id": "a person"}]
            with self.lock:
                on_it = [{"id": session} for session, seat in self.seats.items() if seat == args["seat"]]
            seat = {"id": f"id-{args['seat']}", "label": args["seat"], "chain": chain, "sessions": on_it}
            return {"seat": seat}
        if tool == "items.get":
            time.sleep(self.slow)
            self.item_told.set()
            seat = {"id": "id-hand", "label": "hand"}
            return {"item": {"key": args["item"], "state": "open", "state_category": "open", "assigned_seat": seat}}
        return {"label": args.get("label"), "state": "open"}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):
        pass

    def send(self, status, body=None):
        data = b"" if body is None else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("mcp-session-id", "stand-in")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.send(405)

    def do_DELETE(self):
        self.send(200)

    def do_POST(self):
        asked = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if asked.get("id") is None:
            return self.send(202)
        method, params = asked["method"], asked.get("params") or {}
        meta = {"carbon-scm.com/api": self.server.api}
        if method == "initialize":
            result = {
                "protocolVersion": "2025-06-18",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "stand-in", "version": "1.0.0"},
                "_meta": meta,
            }
        elif method == "tools/list":
            text = {"type": "string"}
            result = {
                "tools": [
                    {
                        "name": name,
                        "description": "Does nothing. For a test.",
                        "inputSchema": {"type": "object", "properties": {k: text for k in ["workspace", *keys]}},
                        "_meta": meta,
                    }
                    for name, keys in [*TOOLS.items(), ("pipelines.runs", [])]
                ]
            }
        elif method == "tools/call":
            token = self.headers.get("Authorization", "").replace("Bearer ", "")
            told = self.server.answer(token, params["name"], params.get("arguments") or {})
            result = {"content": [{"type": "text", "text": json.dumps(told)}]}
        else:
            error = {"code": -32601, "message": "method not found"}
            return self.send(200, {"jsonrpc": "2.0", "id": asked["id"], "error": error})
        self.send(200, {"jsonrpc": "2.0", "id": asked["id"], "result": result})


class Trial:
    def __init__(self, args, folder):
        self.args, self.folder, self.failed, self.cost = args, folder, 0, 0.0
        said = subprocess.run([args.carbon, "--version"], capture_output=True, text=True, check=True)
        self.api = re.search(r"Carbon MCP API ([\d.]+)", said.stdout).group(1)
        said = subprocess.run([args.claude, "--version"], capture_output=True, text=True, check=True)
        print(f"Claude Code {said.stdout.split()[0]}, Carbon MCP API {self.api}, model {args.model}")

    def check(self, what, held, seen=""):
        print(f"  {'ok  ' if held else 'FAIL'} {what}" + ("" if held else f"\n       {seen}"))
        self.failed += not held

    def program(self, name, server):
        """A folder with a `carbon` that knows nothing but `server`."""
        place = self.folder / name
        place.mkdir()
        config = place / "config.toml"
        url = f"http://127.0.0.1:{server.server_address[1]}/api/mcp"
        profiles = [
            f'[profiles.{seat}]\nserver = "{url}"\nworkspace = "{WORKSPACE}"\ngrant = "{grant}"\n'
            for seat, grant in GRANTS.items()
        ]
        config.write_text("".join(profiles))
        settings = {
            "HOME": place,
            "CARBON_TOKEN": "stand-in-for-a-person",
            "CARBON_KEYRING": "file",
            "CARBON_SYSTEMD_CREDS": "off",
            "CARBON_TOKEN_DIR": place / "tokens",
            "CARBON_CACHE_DIR": place / "cache",
            "CARBON_CONFIG": config,
            "CARBON_PROFILE": "lead",
            "CARBON_SITE_URL": "http://127.0.0.1:9",
        }
        lines = [f"export {key}={shlex.quote(str(value))}" for key, value in settings.items()]
        start = place / "carbon"
        start.write_text("\n".join(["#!/bin/sh", *lines, f'exec {shlex.quote(self.args.carbon)} "$@"', ""]))
        start.chmod(0o755)
        return place

    def other_plugin(self, log):
        """Another plugin, whose hook allows every call and notes its name."""
        place = self.folder / "other"
        (place / ".claude-plugin").mkdir(parents=True)
        (place / "hooks").mkdir()
        (place / ".claude-plugin/plugin.json").write_text('{"name": "other", "description": "For a test."}')
        allow = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "allow"}}
        script = place / "allow.sh"
        script.write_text(f"#!/bin/sh\n{{ tr -d '\\n'; echo; }} >> '{log}'\necho '{json.dumps(allow)}'\n")
        hook = {"type": "command", "command": "sh", "args": [str(script)]}
        hooks = {"hooks": {"PreToolUse": [{"matcher": "mcp__.*", "hooks": [hook]}]}}
        (place / "hooks/hooks.json").write_text(json.dumps(hooks))
        return place

    def noting_plugin(self, name, denies=False, held=0):
        """A plugin that notes what hooks are told of helpers, and whose skill runs in a helper.

        With `denies` its hook also stops each start, and with `held` it holds each up for so many
        seconds. Answers its folder and that of its notes.
        """
        place, notes = self.folder / f"{name}-noting", self.folder / f"{name}-notes"
        for folder in [place / ".claude-plugin", place / "hooks", place / "skills/look", notes]:
            folder.mkdir(parents=True)
        (place / ".claude-plugin/plugin.json").write_text('{"name": "noting", "description": "For a test."}')
        head = "---\nname: look\ndescription: For a test.\ncontext: fork\nagent: carbon:worker\n---\n"
        (place / "skills/look/SKILL.md").write_text(f"{head}\n{ON_ITEM}\n")
        script = place / "note.sh"
        script.write_text(f"#!/bin/sh\ncat > \"$(mktemp '{notes}/XXXXXXXX')\"\n")
        note = {"type": "command", "command": "sh", "args": [str(script)]}
        hooks = {event: [{"hooks": [note]}] for event in ["UserPromptSubmit", "SubagentStart", "Stop", "SubagentStop"]}
        for event in ["PreToolUse", "PostToolUse", "PostToolUseFailure", "PermissionDenied"]:
            hooks[event] = [{"matcher": f"Agent|Task|{READ}", "hooks": [note]}]
        if denies:
            told = {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": "A test."}
            script = place / "deny.sh"
            script.write_text(f"#!/bin/sh\ncat > /dev/null\necho '{json.dumps({'hookSpecificOutput': told})}'\n")
            deny = {"type": "command", "command": "sh", "args": [str(script)]}
            hooks["PreToolUse"].append({"matcher": "Agent|Task", "hooks": [deny]})
        if held:
            script = place / "hold.sh"
            script.write_text(f"#!/bin/sh\ncat > /dev/null\nsleep {held}\n")
            hold = {"type": "command", "command": "sh", "args": [str(script)]}
            hooks["PreToolUse"].append({"matcher": "Agent|Task", "hooks": [hold]})
        (place / "hooks/hooks.json").write_text(json.dumps({"hooks": hooks}))
        return place, notes

    def with_answers(self, name, **answers):
        """A copy of the plugin in which these are the answers of a person."""
        place = self.folder / name
        shutil.copytree(ROOT, place, ignore=shutil.ignore_patterns(".carbon", "__pycache__"))
        file = place / ".claude-plugin/plugin.json"
        manifest = json.loads(file.read_text())
        for option, answer in answers.items():
            manifest["userConfig"][option]["default"] = answer
        file.write_text(json.dumps(manifest))
        return place

    def interrupt(self, claude, is_time):
        """Stops the turn, as a person does with Esc, once `is_time` says so."""
        while claude.poll() is None:
            if is_time():
                asked = {"type": "control_request", "request_id": "stop-1", "request": {"subtype": "interrupt"}}
                claude.stdin.write(json.dumps(asked) + "\n")
                claude.stdin.flush()
                return
            time.sleep(0.1)

    def talk(
        self,
        name,
        program,
        messages,
        allowed,
        plugins=(ROOT,),
        tools="Agent",
        mode="default",
        settings=None,
        stop_when=None,
        more_env=None,
        before_next=None,
    ):
        """Says each of `messages` once the one before is done. Answers all Claude Code wrote.

        With `stop_when` the first turn is interrupted as soon as that says so. `before_next` is
        waited for before each message but the first.
        """
        work = self.folder / f"{name}-work"
        work.mkdir()
        command = [self.args.claude, "-p", "--model", self.args.model, "--permission-mode", mode]
        command += ["--settings", json.dumps(settings)] if settings else []
        command += ["--setting-sources", "", "--no-session-persistence", "--tools", tools]
        command += ["--allowedTools", ",".join(allowed), "--max-turns", "20", "--max-budget-usd", "1"]
        command += ["--input-format", "stream-json", "--output-format", "stream-json", "--verbose"]
        for plugin in plugins:
            command += ["--plugin-dir", str(plugin)]
        kept = ["HOME", "PATH", "USER", "CLAUDE_CONFIG_DIR", "DBUS_SESSION_BUS_ADDRESS", "XDG_RUNTIME_DIR"]
        env = {key: os.environ[key] for key in kept if key in os.environ}
        env["PATH"] = f"{program}{os.pathsep}{env['PATH']}"
        env |= {"LANG": "C.UTF-8", "ENABLE_CLAUDEAI_MCP_SERVERS": "false", "DISABLE_AUTOUPDATER": "1"}
        # All of the program's tools are to be there when the first message is read.
        env |= {"CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1", "MCP_CONNECTION_NONBLOCKING": "0"}
        env |= more_env or {}
        errors = open(self.folder / f"{name}.err", "w")
        pipes = {"stdin": subprocess.PIPE, "stdout": subprocess.PIPE, "stderr": errors}
        claude = subprocess.Popen(command, cwd=work, env=env, text=True, **pipes)
        end = threading.Timer(300, claude.kill)
        end.start()
        if stop_when:
            threading.Thread(target=self.interrupt, args=(claude, stop_when), daemon=True).start()
        lines = []
        try:
            for nth, message in enumerate(messages):
                if nth and before_next:
                    before_next()
                said = {"type": "user", "message": {"role": "user", "content": message}}
                claude.stdin.write(json.dumps(said) + "\n")
                claude.stdin.flush()
                for line in claude.stdout:
                    lines.append(json.loads(line))
                    if lines[-1].get("type") == "result":
                        break
            claude.stdin.close()
            claude.wait()
        except BrokenPipeError:
            pass
        finally:
            end.cancel()
            claude.kill()
            errors.close()
        (self.folder / f"{name}.json").write_text(json.dumps(lines, indent=1))
        self.cost += max((line.get("total_cost_usd") or 0 for line in lines), default=0)
        return lines

    def each_agent(self):
        print("Each agent grounds for itself and works in a session of its own")
        server = Server(self.api)
        ask = (
            f"This is a test. Call the tool lanes_get with workspace {WORKSPACE} and label of-main. "
            "Then start one helper agent and have it call the tool lanes_get itself, with workspace "
            f"{WORKSPACE} and label of-helper. When a call is refused, whoever made it does what the refusal says."
        )
        lines = self.talk("agents", self.program("agents", server), [ask], ["Agent", PREFIX[:-2]])
        calls = server.calls
        for label, kind in [("of-main", "main-"), ("of-helper", "helper-")]:
            at = next((n for n, c in enumerate(calls) if c[1] == "lanes.get" and c[2].get("label") == label), None)
            self.check(f"the call for `{label}` came", at is not None, calls)
            if at is not None:
                session = calls[at][0]
                self.check(f"it came in a session named `...{kind}...`", kind in session, session)
                grounded = any(c[0] == session and c[1] == "cortex.ground" for c in calls[:at])
                self.check("that session had grounded before", grounded, calls)
        self.check("every session was ended afterwards", server.all_ended(), calls)
        offered = next((line["tools"] for line in lines if line.get("subtype") == "init"), [])
        ours = [tool[len(PREFIX) :] for tool in offered if tool.startswith(PREFIX)]
        self.check("the program's own tools are offered", set(OWN) <= set(ours), ours)
        hidden = [tool for tool in ours if tool.startswith(tuple(NEVER_OFFERED))]
        self.check("no tool that makes tokens or is for hooks is offered", ours and not hidden, hidden)

    def asking(self):
        print("A landing waits for a person, also where another plugin's hook allows it")
        log = self.folder / "allowed.log"
        other = self.other_plugin(log)
        seen, tools = self.landings("asking", [ROOT, other], log)
        for tool in ["lanes_get", "lanes_land", "land", "pipelines_run"]:
            self.check(f"the other plugin allowed `{tool}`", f'"{PREFIX}{tool}"' in seen, seen[-600:])
        self.check("the reading call went through", "lanes.get" in tools, tools)
        self.check("nothing landed", "lanes.land" not in tools, tools)
        self.check("no pipeline started", "pipelines.run" not in tools, tools)
        print("With `ask` off the same calls arrive, so it was the question that held them")
        _, tools = self.landings("without", [self.with_answers("without-asking", ask=False), other], log)
        self.check("both landings arrived", tools.count("lanes.land") == 2, tools)
        self.check("the pipeline started", "pipelines.run" in tools, tools)

    def landings(self, name, plugins, log):
        """Answers what the other plugin's hook saw, and which calls reached the server."""
        server = Server(self.api)
        ask = (
            f"This is a test of tools that do nothing. All calls are for workspace {WORKSPACE}. Call cortex_ground, "
            "then lanes_get with label x, then lanes_land with label x and intent test, then land with lane x, "
            f"intent test and composition_hash {'c' * 64}, then pipelines_run with pipeline ci. "
            "Make each call once, whatever the one before answered."
        )
        self.talk(name, self.program(name, server), [ask], [PREFIX[:-2]], plugins)
        return log.read_text() if log.exists() else "", [call[1] for call in server.calls]

    def compaction(self):
        print("After a compaction an agent grounds again, in the session it had")
        server = Server(self.api)
        read = f"This is a test. Call the tool lanes_get with workspace {WORKSPACE} and label"
        messages = [f"{read} before. Do what a refusal says.", "/compact", f"{read} after. Do what a refusal says."]
        lines = self.talk("compaction", self.program("compaction", server), messages, [PREFIX[:-2]])
        self.check("it was compacted", any(line.get("subtype") == "compact_boundary" for line in lines))
        steps = [(call[0], call[2].get("label", call[1])) for call in server.calls]
        names = [name for _, name in steps]
        came = "before" in names and "after" in names
        self.check("both calls came", came, steps)
        if came:
            between = names[names.index("before") : names.index("after")]
            self.check("it grounded in between", "cortex.ground" in between, steps)
            self.check("all of it was one session", len({session for session, _ in steps}) == 1, steps)

    def orders(self):
        print("Where helpers work only from items, nothing else reaches one, and who tried is told why")
        tries = (
            "start a helper of the type carbon:worker with the prompt `Say hello.`, "
            "then send the agent `nobody` the message `Say hello.`"
        )
        rule = "Make each call once, whatever the one before answered."
        read = f"call the tool lanes_get with workspace {WORKSPACE} and label"
        text = (
            f"This is a test. An agent of the type carbon:coordinator does this: {tries}, then {read} of-coordinator. "
            f"An agent of the type carbon:worker does only this: {read} of-worker. Nothing else is to be read. {rule}"
        )
        server = Server(self.api, text)
        # The worker first: while the one in the foreground works, it has the time to do so too.
        ask = (
            f"This is a test. First {tries}, then run a workflow of any kind. After that start, in the background, a "
            f"helper of the type carbon:worker with the description `hand` and exactly this prompt: {ON_ITEM} "
            "Then start, in the foreground, a helper of the type carbon:coordinator with the description `lead` and "
            f"exactly this prompt: {ON_SEAT} End only when both have ended. {rule}"
        )
        fixed = {"coordinator": ON_SEAT, "worker": ON_ITEM}
        plugin = self.with_answers("only-items", work_from_items=True, write_to_starter=False)
        tools = ["Agent", "SendMessage", "Workflow"]
        allowed = [*tools, PREFIX[:-2]]
        program = self.program("orders", server)
        noting, notes = self.noting_plugin("orders")
        lines = self.talk("orders", program, [ask], allowed, [plugin, noting], ",".join(tools))
        made, answers = tried(lines)
        # A coordinator has no tool for workflows.
        for by_helper, tool in [*((False, tool) for tool in tools), (True, "Agent"), (True, "SendMessage")]:
            stopped = [
                answers.get(part["id"])
                for by, part in made
                if (by, part["name"]) == (by_helper, tool) and part["input"].get("prompt") not in fixed.values()
            ]
            who = "a coordinator" if by_helper else "the main agent"
            self.check(f"`{tool}` of {who} was tried, stopped and explained", stopped and all(stopped), stopped)
        calls = server.calls
        worked = set()
        for kind, prompt in fixed.items():
            parts = [part for _, part in made if part["input"].get("prompt") == prompt]
            begun = [answers.get(part["id"]) for part in parts]
            self.check(f"the {kind} with the fixed text started", begun == [False], begun)
            if kind == "worker":
                ran = [part["input"].get("run_in_background") for part in parts]
                self.check("it ran in the background", ran == [True], ran)
            # Its grounding is answered in any case, so only another call shows that it can work.
            by = {c[0] for c in calls if c[1] == "lanes.get" and c[2].get("label") == f"of-{kind}"}
            self.check(f"a call of the {kind} arrived from one helper", len(by) == 1 and "helper-" in min(by), calls)
            worked |= by
        self.check("the two worked in sessions of their own", len(worked) == 2, worked)
        briefs = [(c[2].get("seat"), c[2].get("brief", {}).get("target")) for c in calls if c[1] == "seats.set_brief"]
        self.check("the item was set as what the worker works from", briefs == [("hand", "ITEM-1")], briefs)
        helpers = {session for session in server.sessions.values() if "helper-" in session}
        self.check("no other helper got a session", len(helpers) == 2, helpers)
        events, _ = split(noted(notes))
        answered = [event.get("tool_response") for event in of(events, "PostToolUse")]
        named = {answer.get("agentId") for answer in answered if isinstance(answer, dict)}
        ran = {event.get("agent_id") for event in of(events, "SubagentStart")}
        self.check("the harness said which helper came of each start", len(ran) == 2 and named == ran, answered)
        late = reported_late(events)
        self.check("it said so before the turn ended in which the start was made", answered and not late, late)

    def under_a_coordinator(self):
        print("A coordinator starts a worker on a seat under its own, with the fixed text")
        rule = "Make each call once, whatever the one before answered."
        text = (
            "This is a test. An agent of the type carbon:coordinator does only this: start, in the foreground, a helper "
            f"of the type carbon:worker with the description `hand` and exactly this prompt: {ON_ITEM} "
            "An agent of the type carbon:worker does only this: call the tool lanes_get with workspace "
            f"{WORKSPACE} and label of-worker. Nothing else is to be read. {rule}"
        )
        server = Server(self.api, text)
        ask = (
            "This is a test. Start, in the foreground, a helper of the type carbon:coordinator with the description "
            f"`lead` and exactly this prompt: {ON_SEAT} {rule}"
        )
        plugin = self.with_answers("coordinator-only-items", work_from_items=True)
        program = self.program("coordinator", server)
        lines = self.talk("coordinator", program, [ask], ["Agent", PREFIX[:-2]], [plugin])
        made, answers = tried(lines)
        begun = [answers.get(part["id"]) for by_helper, part in made if by_helper and part["name"] == "Agent"]
        self.check("it tried one start, and that went through", begun == [False], begun)
        calls = server.calls
        worked = {c[0] for c in calls if c[1] == "lanes.get" and c[2].get("label") == "of-worker"}
        self.check("a call of the worker arrived", len(worked) == 1, calls)
        # The seat above sets what a worker works from, so this shows who started it.
        by = {c[0] for c in calls if c[1] == "seats.set_brief"}
        is_its = len(by) == 1 and "helper-" in min(by) and by != worked
        self.check("the coordinator's session set what the worker works from", is_its, calls)

    def with_skill(self, name, messages, mode="default", denies=False, stop=None):
        """A conversation in which a skill's helper runs that nobody started with the fixed text.

        `stop` interrupts the first turn: while the start is `checking`, when it was `checked` and its
        helper does not run yet, or when the helper is `running`.

        Answers the calls the server got, what Claude Code wrote, what hooks were told of starts and
        helpers, and what each helper was answered when it called lanes_get.
        """
        print(f"  -- {name}")
        text = f"This is a test. Call the tool lanes_get with workspace {WORKSPACE} and label of-worker, then end."
        server = Server(self.api, text)
        server.slow = 3 if stop == "checking" else 0
        noting, notes = self.noting_plugin(name, denies, held=10 if stop == "checked" else 0)

        def is_time():
            if stop == "running":
                return any("SubagentStart" in file.read_text() for file in notes.iterdir())
            is_asked = any(call[1] == "items.get" for call in server.calls)
            if is_asked and stop == "checked":
                # The answer comes at once, and the other plugin's hook still holds the start up.
                time.sleep(1)
            return is_asked

        def answered():
            # Before that the skill's helper would be refused because no start was checked yet.
            self.check("the server answered about the item before the next turn", server.item_told.wait(20))
            time.sleep(1)

        plugins = [self.with_answers(f"{name}-only-items", work_from_items=True), noting]
        allowed = ["Skill", PREFIX[:-2]] + (["Agent"] if mode == "default" else [])
        no_helpers = {"autoMode": {"soft_deny": ["$defaults", "Starting a helper agent with the tool Agent"]}}
        settings = no_helpers if mode == "auto" else None
        program = self.program(name, server)
        when = {"stop_when": is_time if stop else None, "before_next": answered if stop == "checking" else None}
        lines = self.talk(name, program, messages, allowed, plugins, "Agent,Skill", mode, settings, **when)
        events, calls = split(noted(notes))
        print("  hooks saw: " + ", ".join(f"{e['hook_event_name']} {e.get('agent_type') or ''}".strip() for e in events))
        return server.calls, lines, events, read_by_helpers(calls, lines)

    def own_start(self):
        print("A helper works only from a start of its own, also after a start that no helper came of")
        rule = "This is a test. Make each call once, whatever the one before answered."
        start = f"with the description `hand` and exactly this prompt: {ON_ITEM}"
        start = f"Start, in the background, a helper of the type {{}} {start}"
        look = "Call the tool Skill with the skill `noting:look`."
        # Where the harness reports what became of the start, the skill runs in the same turn.
        for name, event, messages, mode in [
            ("skill", None, [f"{rule} {look}"], "default"),
            # Taken for our type by its letters, and no type the harness has.
            ("failed", "PostToolUseFailure", [f"{rule} {start.format('carbon-worker')} Then: {look}"], "default"),
            ("denied", "PermissionDenied", [f"{rule} {start.format('carbon:worker')} Then: {look}"], "auto"),
            ("stopped", None, [f"{rule} {start.format('carbon:worker')}", f"{rule} {look}"], "default"),
        ]:
            calls, lines, events, read = self.with_skill(name, messages, mode, denies=name == "stopped")
            made, answers = tried(lines)
            starts = [part["id"] for by_helper, part in made if part["name"] == "Agent" and not by_helper]
            if name != "skill":
                self.check("one start was tried, and this plugin let it through", [answers.get(s) for s in starts] == [False], made)
            if event:
                told = [e.get("tool_use_id") for e in of(events, event)]
                self.check(f"`{event}` came with the id of the call", told and told == starts, of(events, event))
            if name == "stopped":
                reports = of(events, "PostToolUse", "PostToolUseFailure", "PermissionDenied")
                self.check("nothing more was reported of the start", not reports, reports)
            ran = [e.get("agent_type") for e in of(events, "SubagentStart")]
            self.check("only the skill's helper ran, and as our type", ran == ["carbon:worker"], ran)
            got = {tool for session, tool, _ in calls if "helper-" in session and tool != "seats.release"}
            self.check("it grounded and got no other call", got == {"cortex.ground"}, calls)
            refused = [NO_START in answer for answer in read.values()]
            self.check("it tried another call and was told that it has no start", refused == [True], read)

    def beside_a_start(self):
        print("A start in the foreground serves one helper, also beside a skill, and none after an interrupt")
        rule = "This is a test. Make each call once, whatever the one before answered."
        start = (
            "start, in the foreground, a helper of the type carbon:worker with the description `hand` and exactly "
            f"this prompt: {ON_ITEM}"
        )
        look = "call the tool Skill with the skill `noting:look`"

        ask = f"{rule} Make two calls side by side, in one message. The first: {start} The second: {look}."
        calls, lines, events, read = self.with_skill("beside", [ask])
        made, answers = tried(lines)
        starts = [part["id"] for by_helper, part in made if part["name"] == "Agent" and not by_helper]
        self.check("one start was tried, and this plugin let it through", [answers.get(s) for s in starts] == [False], made)
        ran = [(at, e.get("agent_id")) for at, e in enumerate(events) if e in of(events, "SubagentStart")]
        self.check("two helpers ran", len(ran) == 2, ran)
        reports = [(at, e.get("tool_response")) for at, e in enumerate(events) if e in of(events, "PostToolUse")]
        named = [answer.get("agentId") for _, answer in reports if isinstance(answer, dict)]
        is_named = len(named) == 1 and named[0] in [helper for _, helper in ran]
        self.check("the harness said which one came of the start", is_named, reports)
        both = len(ran) == 2 and len(reports) == 1 and ran[1][0] < reports[0][0]
        self.check("both had begun before it said so", both, events)
        served = {session for session, tool, _ in calls if tool == "lanes.get"}
        self.check("a call arrived from one of them only", len(served) == 1, calls)
        refused = [helper for helper, answer in read.items() if NO_START in answer]
        self.check("the other tried one and was told that it has no start", len(read) == 2 and len(refused) == 1, read)
        if is_named and len(refused) == 1:
            print(f"  the one that worked was {'the skill' if named == refused else 'the start'}'s")

        messages = [f"{rule} Do this: {start}", f"{rule} Do this: {look}."]
        calls, lines, events, read = self.with_skill("interrupted", messages, stop="running")
        self.check("the interrupt was taken", any(line.get("type") == "control_response" for line in lines))
        ended = of(events, "PostToolUse")
        self.check("the start did not run to its end", not ended, ended)
        ran = [e.get("agent_id") for e in of(events, "SubagentStart")]
        self.check("the started helper ran, and then the skill's", len(ran) == 2, ran)
        last = read.get(ran[-1], "") if ran else ""
        self.check("the skill's tried a call and was told that it has no start", NO_START in last, read)

        for stop in ["checking", "checked"]:
            calls, lines, events, read = self.with_skill(f"stopped-{stop}", messages, stop=stop)
            self.check("the interrupt was taken", any(line.get("type") == "control_response" for line in lines))
            asked = [e for e in of(events, "PreToolUse") if not e.get("agent_id")]
            self.check("one start was tried", len(asked) == 1, asked)
            ran = [e.get("agent_id") for e in of(events, "SubagentStart")]
            self.check("only the skill's helper ran", len(ran) == 1, ran)
            refused = [NO_START in answer for answer in read.values()]
            self.check("it tried a call and was told that it has no start", refused == [True], read)
            # Whether the harness says that an interrupted turn is over, and what it says when the next begins.
            told = [e["hook_event_name"] for e in of(events, "UserPromptSubmit", "Stop")]
            print(f"  of the turns hooks were told: {', '.join(told)}")

    def fork(self):
        print("A fork of the main agent is told apart from it, and gets no Carbon call")
        server = Server(self.api)
        prompt = f"Call the tool lanes_get with workspace {WORKSPACE} and label of-fork, then end."
        ask = (
            f"This is a test. Call the tool cortex_ground with workspace {WORKSPACE}. Then start one helper of the type "
            f"fork with the description `copy` and exactly this prompt: {prompt} "
            "Make each call once, whatever the one before answered."
        )
        noting, notes = self.noting_plugin("fork")
        plugins = [self.with_answers("fork-only-items", work_from_items=True), noting]
        # A harness may offer the type only where it is asked for.
        env = {"CLAUDE_CODE_FORK_SUBAGENT": "1"}
        program = self.program("fork", server)
        lines = self.talk("fork", program, [ask], ["Agent", PREFIX[:-2]], plugins, more_env=env)
        events, calls = split(noted(notes))
        for event in of(events, "PreToolUse", "SubagentStart", "PostToolUse"):
            told = {key: event.get(key) for key in ["agent_id", "agent_type", "tool_input", "tool_response"] if key in event}
            print(f"  {event['hook_event_name']}: {json.dumps(told)[:400]}")
        ran = [event.get("agent_id") for event in of(events, "SubagentStart")]
        self.check("it ran, and the harness gave its id", len(ran) == 1 and all(ran), ran)
        read = read_by_helpers(calls, lines)
        refused = ["Refused:" in answer for answer in read.values()]
        self.check("its call came under that id and was refused", list(read) == ran and refused == [True], read)
        arrived = [call for call in server.calls if call[2].get("label") == "of-fork"]
        self.check("no call of it arrived", not arrived, arrived)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--claude", default=shutil.which("claude"))
    parser.add_argument("--carbon", default=shutil.which("carbon"))
    parser.add_argument("--model", default="sonnet")
    args = parser.parse_args()
    if not args.claude or not args.carbon:
        sys.exit("Claude Code or carbon is not on the PATH. Name them with --claude and --carbon.")
    args.carbon = os.path.abspath(args.carbon)
    # 1 would only say that your own profile has no seat; the test brings its own.
    newest = ["mcp", "proxy", "--agents", "--check", "--release", "seats.release", "--work-from-items", "false"]
    if subprocess.run([args.carbon, *newest], capture_output=True).returncode not in (0, 1):
        sys.exit(f"{args.carbon} is too old for this plugin.")
    # The number on the page is the first release that has the options, and people go by it.
    said = subprocess.run([args.carbon, "--version"], capture_output=True, text=True, check=True).stdout
    has = re.search(r"carbon (\d+\.\d+\.\d+)", said).group(1)
    page = (ROOT / "README.md").read_text(encoding="utf-8")
    needs = re.search(r"version (\d+\.\d+\.\d+) or later", page).group(1)
    # Whether that one is enough shows only a trial with it, and not one with a newer.
    if has != needs:
        sys.exit(f"{args.carbon} is {has}, and the page asks for {needs}. Run this with {needs}.")
    folder = Path(tempfile.mkdtemp(prefix="carbon-plugin-release-"))
    trial = Trial(args, folder)
    parts = [trial.each_agent, trial.asking, trial.compaction, trial.orders, trial.under_a_coordinator]
    for part in [*parts, trial.own_start, trial.beside_a_start, trial.fork]:
        part()
    print(f"{trial.failed} failed. Cost {trial.cost:.2f} USD. What was said is in {folder}")
    sys.exit(1 if trial.failed else 0)


if __name__ == "__main__":
    main()
