#!/usr/bin/env python3
"""Starts Claude Code with this plugin against a stand-in server. Run it before each release.

    python3 tests/release.py [--claude PATH] [--carbon PATH] [--model NAME]

It needs Claude Code, signed in, and the `carbon` to be released. It asks a real
model a few short questions, for at most 1 USD a conversation, and says what they cost.

It reaches no Carbon server but its own, on 127.0.0.1. `carbon` is started
through a script that gives it a configuration made for this test, so it reads
neither your profiles nor your sign-in. Claude Code runs in its default
permission mode, with nobody at the keyboard: a question to a person counts as
a refusal there.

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
WORKSPACE, GRANT = "w-5", "6f1c2a3b-0000-4000-8000-0000000000a1"
TOOLS = {
    "cortex.ground": [],
    "notices.ack": ["note"],
    "lanes.get": ["label"],
    "lanes.land": ["label", "intent"],
    "pipelines.run": ["pipeline"],
    "tokens.exchange": ["grant", "session_label"],
    "tokens.renew": [],
    "me.set_current_workspace": [],
}
NEVER_OFFERED = ["tokens_", "me_set_current_workspace", "name_caller", "helper_started", "compacted"]
OWN = ["materialize", "discard", "patch", "land", "publish", "watch"]


class Server(ThreadingHTTPServer):
    """A stand-in for a Carbon server. It notes each call and does nothing."""

    def __init__(self, api):
        super().__init__(("127.0.0.1", 0), Handler)
        self.api, self.calls, self.sessions, self.lock = api, [], {}, threading.Lock()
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
                return {
                    "access_token": token,
                    "token_type": "Bearer",
                    "expires_in": 3600,
                    "grant": {"id": args["grant"], "seat": "worker"},
                    "session": {"id": token, "label": args["session_label"]},
                }
            self.calls.append((self.sessions.get(token, "a person"), tool, args))
        if tool == "cortex.ground":
            return {"text": "This workspace is a stand-in for a test. Read lanes when you are asked to."}
        if tool == "pipelines.runs":
            return {"runs": []}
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
        config.write_text(f'[profiles.lead]\nserver = "{url}"\nworkspace = "{WORKSPACE}"\ngrant = "{GRANT}"\n')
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

    def without_asking(self):
        """A copy of the plugin in which `ask` is off."""
        place = self.folder / "without-asking"
        shutil.copytree(ROOT, place, ignore=shutil.ignore_patterns(".carbon", "__pycache__"))
        file = place / ".claude-plugin/plugin.json"
        manifest = json.loads(file.read_text())
        manifest["userConfig"]["ask"]["default"] = False
        file.write_text(json.dumps(manifest))
        return place

    def talk(self, name, program, messages, allowed, plugins=(ROOT,)):
        """Says each of `messages` once the one before is done. Answers all Claude Code wrote."""
        work = self.folder / f"{name}-work"
        work.mkdir()
        command = [self.args.claude, "-p", "--model", self.args.model, "--permission-mode", "default"]
        command += ["--setting-sources", "", "--no-session-persistence", "--tools", "Agent"]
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
        errors = open(self.folder / f"{name}.err", "w")
        pipes = {"stdin": subprocess.PIPE, "stdout": subprocess.PIPE, "stderr": errors}
        claude = subprocess.Popen(command, cwd=work, env=env, text=True, **pipes)
        end = threading.Timer(300, claude.kill)
        end.start()
        lines = []
        try:
            for message in messages:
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
        _, tools = self.landings("without", [self.without_asking(), other], log)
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
    newest = ["mcp", "proxy", "--agents", "--check", "--release", "seats.release"]
    if subprocess.run([args.carbon, *newest], capture_output=True).returncode not in (0, 1):
        sys.exit(f"{args.carbon} is too old for this plugin.")
    folder = Path(tempfile.mkdtemp(prefix="carbon-plugin-release-"))
    trial = Trial(args, folder)
    for part in [trial.each_agent, trial.asking, trial.compaction]:
        part()
    print(f"{trial.failed} failed. Cost {trial.cost:.2f} USD. What was said is in {folder}")
    sys.exit(1 if trial.failed else 0)


if __name__ == "__main__":
    main()
