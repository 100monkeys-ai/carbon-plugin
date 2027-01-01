"""The plugin's files fit each other. Needs Python 3.9 or later and `sh`, and reaches no network."""

import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PLUGIN, MARKET = "carbon", "100monkeys-ai"
PREFIX = "mcp__plugin_carbon_carbon__"
# The tools of the local program that only hooks may call.
FOR_HOOKS = {"name_caller", "helper_started", "helper_ended", "helper_begun", "start_failed", "turn_ended", "compacted", "run_ended"}
SHELLS = {"Bash", "PowerShell", "Monitor", "REPL"}
# The first version of `carbon` that knows every option in .mcp.json.
CARBON = "5.8.0"


def once(pairs):
    """An object in a file. Of a key that stands twice a reader keeps only the last one."""
    found = dict(pairs)
    if len(found) < len(pairs):
        raise ValueError(f"a key stands twice among {[key for key, _ in pairs]}")
    return found


def read(path):
    return json.loads((ROOT / path).read_text(encoding="utf-8"), object_pairs_hook=once)


def hooks():
    """Every hook as (event, matcher, hook)."""
    for event, groups in read("hooks/hooks.json")["hooks"].items():
        for group in groups:
            for hook in group["hooks"]:
                yield event, group.get("matcher", ""), hook


class Manifest(unittest.TestCase):
    def test_names_agree(self):
        market = read(".claude-plugin/marketplace.json")
        self.assertEqual(read(".claude-plugin/plugin.json")["name"], PLUGIN)
        self.assertEqual(market["name"], MARKET)
        self.assertEqual([(p["name"], p["source"]) for p in market["plugins"]], [(PLUGIN, "./")])

    def test_no_version_is_given(self):
        # With one, people would stay on it until it changes.
        market = read(".claude-plugin/marketplace.json")
        for entry in [read(".claude-plugin/plugin.json"), market, *market["plugins"]]:
            self.assertNotIn("version", entry)

    def test_every_question_can_be_left_as_it_is(self):
        # Claude Code does not start the program while a value it uses is missing.
        options = read(".claude-plugin/plugin.json")["userConfig"]
        for name, option in options.items():
            self.assertIn("default", option, name)
            self.assertNotIn("required", option, name)
        self.assertIs(options["ask"]["default"], True)
        # Until a person chooses, a new version of the plugin refuses nothing new.
        self.assertIs(options["work_from_items"]["default"], False)
        self.assertIs(options["write_to_starter"]["default"], True)
        for name in ["ask", "work_from_items", "write_to_starter"]:
            self.assertEqual(options[name]["type"], "boolean", name)
        used = set(re.findall(r"\$\{user_config\.(\w+)\}", (ROOT / ".mcp.json").read_text()))
        self.assertEqual(used, set(options))


class Pipeline(unittest.TestCase):
    def test_the_run_may_wait_for_room_for_hours(self):
        # A run that names no limit ends after six hours, its waits included.
        # Read as text: a run of these tests installs no YAML reader.
        text = (ROOT / ".carbon/pipelines/carbon-plugin-ci.yaml").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"^    timeout: (.*)$", text, re.M), ["12h"])


class Program(unittest.TestCase):
    def setUp(self):
        self.server = read(".mcp.json")["mcpServers"]["carbon"]

    def test_it_is_the_installed_carbon(self):
        self.assertEqual(self.server["command"], "carbon")
        self.assertEqual(self.server["args"][:3], ["mcp", "proxy", "--agents"])

    def test_grounding_comes_first_and_only_notices_before_it(self):
        args = self.server["args"]
        pairs = list(zip(args, args[1:]))
        self.assertEqual([v for k, v in pairs if k == "--first"], ["cortex.ground"])
        self.assertEqual(
            [v for k, v in pairs if k == "--before"],
            ["notices.list", "notices.get", "notices.ack"],
        )

    def test_watch_can_wait_for_the_runs_of_a_pipeline(self):
        args = self.server["args"]
        self.assertEqual(args.count("--runs"), 1)
        self.assertEqual(args[args.index("--runs") + 1], "pipelines.runs")

    def test_it_ends_its_sessions_when_it_is_told_to_stop(self):
        args = self.server["args"]
        self.assertEqual(args.count("--release"), 1)
        self.assertEqual(args[args.index("--release") + 1], "seats.release")


class Hooks(unittest.TestCase):
    def test_a_key_that_stands_twice_is_seen(self):
        with self.assertRaises(ValueError):
            json.loads('{"Stop": 1, "Stop": 2}', object_pairs_hook=once)

    def test_the_end_of_a_helper_is_told_twice_over(self):
        # Its copies go, and the starts it made are over.
        told = [h["tool"] for e, _, h in hooks() if e == "SubagentStop"]
        self.assertEqual(sorted(told), ["helper_ended", "turn_ended"])

    def test_the_end_of_the_run_is_told_and_a_cleared_chat_is_none(self):
        # The copies of code go at that word, and after `/clear` helpers go on.
        told = [(m, h) for e, m, h in hooks() if e == "SessionEnd"]
        self.assertEqual([h["tool"] for _, h in told], ["run_ended"])
        matcher = told[0][0]
        for reason in ["logout", "prompt_input_exit", "bypass_permissions_disabled", "other"]:
            self.assertTrue(re.fullmatch(matcher, reason), reason)
        for reason in ["clear", "resume"]:
            self.assertFalse(re.fullmatch(matcher, reason), reason)

    def test_every_carbon_call_is_named_or_blocked(self):
        named = [(m, h) for e, m, h in hooks() if e == "PreToolUse" and h["tool"] != "check_order"]
        self.assertEqual(len(named), 1)
        matcher, hook = named[0]
        for tool in ["cortex_ground", "lanes_land", "land", "name_caller"]:
            self.assertTrue(re.fullmatch(matcher, PREFIX + tool), tool)
        self.assertEqual(hook["tool"], "name_caller")
        self.assertEqual(hook["onFailure"], "block")
        self.assertEqual(
            hook["input"],
            {
                "id": "${tool_use_id}",
                "session": "${session_id}",
                "agent": "${agent_id}",
                "kind": "${agent_type}",
                "input": "${tool_input}",
            },
        )

    def test_a_compaction_and_a_helpers_start_and_end_are_reported(self):
        told = {(e, m, h["tool"]) for e, m, h in hooks() if h["type"] == "mcp_tool"}
        self.assertLessEqual(
            {
                ("SessionStart", "compact|clear", "compacted"),
                ("PostCompact", "", "compacted"),
                ("SubagentStart", "", "helper_started"),
                ("SubagentStop", "", "helper_ended"),
            },
            told,
        )

    def test_hooks_use_only_the_program_and_the_start_script(self):
        for event, _, hook in hooks():
            if hook["type"] == "mcp_tool":
                self.assertEqual(hook["server"], f"plugin:{PLUGIN}:carbon")
                self.assertIn(hook["tool"], FOR_HOOKS | {"check_order"})
                self.assertEqual(hook["input"]["agent"], "${agent_id}")
                self.assertEqual(hook["input"]["session"], "${session_id}")
            else:
                self.assertEqual(hook["type"], "command")
                self.assertEqual(hook["command"], "sh")
                self.assertEqual(hook["args"][0], "${CLAUDE_PLUGIN_ROOT}/hooks/start.sh")
                word = {"SessionStart": "session", "SubagentStart": "helper"}[event]
                self.assertEqual(hook["args"][1], word)
                # The program is asked about the profiles it is started with, and
                # with both settings, which one that is too old does not know.
                started = read(".mcp.json")["mcpServers"]["carbon"]["args"]
                at = started.index("--main")
                self.assertEqual(hook["args"][2:], started[at : at + 12])
                options = ["--main", "--helpers", "--helper-types", "--release", "--work-from-items", "--write-to-starter"]
                self.assertEqual(hook["args"][2::2], options)


class Start(unittest.TestCase):
    """hooks/start.sh, with a stand-in for `carbon` on the PATH."""

    def say(self, word, carbon):
        with tempfile.TemporaryDirectory() as folder:
            for tool in ["cat"]:
                found = next(d for d in ["/bin", "/usr/bin"] if os.path.exists(f"{d}/{tool}"))
                os.symlink(f"{found}/{tool}", f"{folder}/{tool}")
            if carbon is not None:
                stand_in = Path(folder, "carbon")
                stand_in.write_text(f"#!/bin/sh\necho noise; echo noise >&2\n{carbon}\n")
                stand_in.chmod(0o755)
            done = subprocess.run(
                ["/bin/sh", str(ROOT / "hooks/start.sh"), word, "--main", "a lead", "--helpers", ""],
                env={"PATH": folder},
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=20,
            )
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        return json.loads(done.stdout)

    def test_a_ready_carbon_is_asked_with_the_right_words(self):
        ready = '[ "$#|$*" = "8|mcp proxy --agents --check --main a lead --helpers " ] || exit 2'
        for word, event in [("session", "SessionStart"), ("helper", "SubagentStart")]:
            said = self.say(word, ready)
            self.assertNotIn("systemMessage", said)
            self.assertEqual(said["hookSpecificOutput"]["hookEventName"], event)
            self.assertIn("`cortex_ground`", said["hookSpecificOutput"]["additionalContext"])

    def test_a_carbon_that_is_missing_or_too_old_is_said_once_to_the_person(self):
        for carbon in [None, "exit 2"]:
            said = self.say("session", carbon)
            self.assertIn("missing or too old", said["systemMessage"])
            self.assertIn("no Carbon tools", said["hookSpecificOutput"]["additionalContext"])
            said = self.say("helper", carbon)
            self.assertNotIn("systemMessage", said)
            self.assertIn("no Carbon tools", said["hookSpecificOutput"]["additionalContext"])

    def test_who_has_no_new_enough_carbon_is_told_what_stops_and_how_to_go_on(self):
        said = self.say("session", "exit 2")
        page = (ROOT / "README.md").read_text(encoding="utf-8")
        row = next(line for line in page.splitlines() if line.startswith("| There are no Carbon tools"))
        need = page.split("\n## What you need\n")[1].split("\n## ")[0]
        self.assertIn(f"version {CARBON} or later", need)
        for text in [said["systemMessage"], said["hookSpecificOutput"]["additionalContext"], row]:
            self.assertIn(f"{CARBON} or later", text)
            self.assertIn("no helper can start", text)
            self.assertIn("off in `/plugin`", text)

    def test_a_carbon_that_is_not_set_up_is_not_called_too_old(self):
        said = self.say("session", "exit 1")
        self.assertIn("/plugin configure carbon@100monkeys-ai", said["systemMessage"])
        self.assertIn("/reload-plugins", said["systemMessage"])
        for word, event in [("session", "SessionStart"), ("helper", "SubagentStart")]:
            said = self.say(word, "exit 1")
            self.assertEqual("systemMessage" in said, word == "session")
            self.assertEqual(said["hookSpecificOutput"]["hookEventName"], event)
            self.assertIn("`cortex_ground`", said["hookSpecificOutput"]["additionalContext"])
            self.assertNotIn("too old", json.dumps(said))

    def test_a_setting_that_is_neither_yes_nor_no_is_named_too(self):
        # The program answers it like a profile that is missing.
        said = self.say("session", "exit 1")
        texts = [said["systemMessage"], said["hookSpecificOutput"]["additionalContext"]]
        texts.append(self.say("helper", "exit 1")["hookSpecificOutput"]["additionalContext"])
        for text in texts:
            self.assertIn("neither `true` nor `false`", text)

    def test_who_is_not_set_up_is_told_why_no_helper_may_start(self):
        # The text comes at the start of a session, and a wrong profile may come later.
        said = self.say("session", "exit 1")["systemMessage"]
        for part in ["no helper can start", "`/mcp`"]:
            self.assertIn(part, said)


class WorkFromItems(unittest.TestCase):
    """Clause 17 of ADR-0249: one start text for each type of helper, and one message."""

    WORKER = (
        "You hold the seat `<seat>`. Your item is `<item>`. Ground in Carbon Forge, then read your seat's "
        "grounding, your brief, your notices and your item. Work from those."
    )
    COORDINATOR = (
        "You hold the seat `<seat>`. Ground in Carbon Forge, then read your seat's grounding, your brief, "
        "your notices and the items of your seat. Work from those."
    )
    MESSAGE = "Ground in Carbon Forge, read your notices, and work from those."

    def given(self, option):
        args = read(".mcp.json")["mcpServers"]["carbon"]["args"]
        return [v for k, v in zip(args, args[1:]) if k == option]

    def test_the_program_is_given_the_texts_and_the_tools(self):
        self.assertEqual(
            self.given("--start"),
            [f"carbon:worker={self.WORKER}", f"carbon:coordinator={self.COORDINATOR}"],
        )
        self.assertEqual(self.given("--message"), [self.MESSAGE])
        self.assertEqual(self.given("--seats"), ["seats.get"])
        self.assertEqual(self.given("--item"), ["items.get"])
        self.assertEqual(self.given("--brief"), ["seats.set_brief"])

    def test_the_program_is_given_both_settings_of_the_person(self):
        for option in ["work_from_items", "write_to_starter"]:
            given = self.given("--" + option.replace("_", "-"))
            self.assertEqual(given, ["${user_config.%s}" % option])

    def test_a_start_a_message_and_a_workflow_are_asked_about_or_blocked(self):
        asked = {}
        for event, matcher, hook in hooks():
            if hook.get("tool") == "check_order":
                self.assertEqual(event, "PreToolUse")
                self.assertEqual(hook["onFailure"], "block")
                self.assertEqual(hook["input"]["input"], "${tool_input}")
                self.assertEqual(hook["input"]["kind"], "${agent_type}")
                asked[hook["input"]["what"]] = matcher
        self.assertEqual(set(asked), {"start", "message", "workflow"})
        for tool, what in [("Agent", "start"), ("Task", "start"), ("SendMessage", "message"), ("Workflow", "workflow")]:
            matching = [w for w, matcher in asked.items() if re.fullmatch(matcher, tool)]
            self.assertEqual(matching, [what], tool)

    def test_a_start_is_known_by_its_call_also_when_it_failed_or_was_denied(self):
        starts = [h for _, _, h in hooks() if h.get("tool") == "check_order" and h["input"]["what"] == "start"]
        self.assertEqual([h["input"].get("id") for h in starts], ["${tool_use_id}"])
        told = [(e, m, h) for e, m, h in hooks() if h.get("tool") == "start_failed"]
        self.assertEqual(sorted(event for event, _, _ in told), ["PermissionDenied", "PostToolUseFailure"])
        # Either way the start is over, so the program is told no difference.
        self.assertEqual(told[0][2]["input"], told[1][2]["input"])
        for _, matcher, hook in told:
            for tool in ["Agent", "Task"]:
                self.assertTrue(re.fullmatch(matcher, tool), tool)
            self.assertEqual(hook["input"]["id"], "${tool_use_id}")

    def test_the_program_is_told_when_the_turn_of_any_agent_ends(self):
        told = [(e, m) for e, m, h in hooks() if h.get("tool") == "turn_ended"]
        self.assertEqual(sorted(told), [("Stop", ""), ("SubagentStop", "")])

    def test_the_page_says_which_helper_a_start_serves(self):
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        line = next(line for line in text.splitlines() if line.startswith("- **Each start serves one helper"))
        for part in ["the one Claude Code reports for it", "failed or was denied", "its turn ends"]:
            self.assertIn(part, line)
        # Until the report a helper can work that the start was not made for.
        self.assertIn("Until that report comes, the first of its type that begins to run after it can work.", line)
        self.assertIn("Any other helper gets no Carbon call but the first, the grounding.", line)
        self.assertNotIn("without a start of its own", line)

    def test_the_page_says_what_holds_when_the_program_does_not_run(self):
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        text = text.split("\n## Helpers that work only from items\n")[1].split("\n## ")[0]
        line = next(line for line in text.splitlines() if "When that program does not run" in line)
        for part in ["in every project", "also with both settings off", "`/plugin`"]:
            self.assertIn(part, line)

    def test_the_page_says_which_types_are_held(self):
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        text = text.split("\n## Helpers that work only from items\n")[1].split("\n## ")[0]
        self.assertIn("A type of your own that is named `worker` or `coordinator`", text)
        # A helper of another type still starts with any text.
        self.assertIn("For the plugin's own two types", text)
        option = read(".claude-plugin/plugin.json")["userConfig"]["work_from_items"]["description"]
        self.assertIn("the plugin's own two types", option)
        self.assertNotIn("every instruction", option)

    def test_the_page_says_on_which_seats_a_helper_starts_others(self):
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        text = text.split("\n## Helpers that work only from items\n")[1].split("\n## ")[0]
        self.assertIn("**A helper starts others of these two types only on seats under its own.**", text)
        self.assertIn("The main agent can start one on any seat you have a profile for.", text)

    def test_the_page_says_when_a_helper_that_ran_before_does_not_go_on(self):
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        line = next(line for line in text.splitlines() if line.startswith("- **A start begins a new helper.**"))
        self.assertIn("unless its start is over", line)
        # A start that goes on with one would carry a message, so the other setting holds it too.
        up = text.split("\n### Messages to the agent that started a helper\n")[1].split("\n## ")[0]
        self.assertIn("no start goes on with a helper that ran before", up)

    def test_the_program_is_told_who_started_a_helper(self):
        told = [(e, m, h) for e, m, h in hooks() if h.get("tool") == "helper_begun"]
        self.assertEqual(len(told), 1)
        event, matcher, hook = told[0]
        # Only after the start is the new helper's id known.
        self.assertEqual(event, "PostToolUse")
        for tool in ["Agent", "Task"]:
            self.assertTrue(re.fullmatch(matcher, tool), tool)
        self.assertEqual(
            hook["input"],
            {
                "id": "${tool_use_id}",
                "session": "${session_id}",
                "agent": "${agent_id}",
                "kind": "${agent_type}",
                "response": "${tool_response}",
            },
        )

    def test_a_helper_is_told_to_whom_it_may_write(self):
        for name in ["worker", "coordinator"]:
            text = (ROOT / f"agents/{name}.md").read_text(encoding="utf-8")
            self.assertIn("the agent that started you", text, name)
            self.assertIn("the answer of `cortex_ground` says", text, name)

    def test_who_starts_helpers_is_told_what_the_description_may_say(self):
        main = read("texts/session.json")["hookSpecificOutput"]["additionalContext"]
        coordinator = (ROOT / "agents/coordinator.md").read_text(encoding="utf-8")
        for told in [main, coordinator]:
            self.assertIn("As `description` give the seat's name", told)

    def test_the_page_says_that_messages_up_are_a_setting_of_their_own(self):
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        text = text.split("\n## Helpers that work only from items\n")[1].split("\n## ")[0]
        for part in ["### Messages to the agent that started a helper", "allowed until", "whatever the other setting is"]:
            self.assertIn(part, text)

    def test_who_starts_helpers_is_told_the_texts(self):
        main = read("texts/session.json")["hookSpecificOutput"]["additionalContext"]
        coordinator = (ROOT / "agents/coordinator.md").read_text(encoding="utf-8")
        for told, texts in [
            (main, [self.WORKER, self.COORDINATOR, self.MESSAGE]),
            (coordinator, [self.WORKER, self.MESSAGE]),
        ]:
            for text in texts:
                self.assertIn(text, told)

    def test_a_worker_works_from_its_item(self):
        text = (ROOT / "agents/worker.md").read_text(encoding="utf-8")
        ground = next(line for line in text.splitlines() if line.startswith("- Ground first"))
        self.assertIn("`item`", ground)
        for part in ["the decision it serves", "the decision holds", "on the item and stop"]:
            self.assertIn(part, text)

    def test_a_worker_without_an_item_does_what_it_was_told(self):
        # Until a person switches it on, helpers need no item.
        text = (ROOT / "agents/worker.md").read_text(encoding="utf-8")
        self.assertNotIn("the work of one item", text)
        self.assertIn("- Where you were given an item, ", text)
        self.assertIn("- Without an item, do the task you were started with.", text)
        report = next(line for line in text.splitlines() if line.startswith("- Report"))
        self.assertIn("on your item where you have one", report)
        page = (ROOT / "README.md").read_text(encoding="utf-8")
        row = next(line for line in page.splitlines() if line.startswith("| `carbon:worker` |"))
        self.assertIn("one task", row)

    def test_who_starts_helpers_is_told_how_a_worker_starts_without_an_item(self):
        main = read("texts/session.json")["hookSpecificOutput"]["additionalContext"]
        coordinator = (ROOT / "agents/coordinator.md").read_text(encoding="utf-8")
        for told in [main, coordinator]:
            self.assertIn("Where the work has no item, tell the worker in your own words", told)
            # It is refused once the person has switched that off.
            self.assertIn("any other text is refused", told)

    def test_the_page_says_what_the_switch_does(self):
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("\n## Helpers that work only from items\n", text)
        text = text.split("\n## Helpers that work only from items\n")[1].split("\n## ")[0]
        for part in [self.WORKER, self.COORDINATOR, self.MESSAGE, "off until", "can switch this off"]:
            self.assertIn(part, text)


class SeatsByName(unittest.TestCase):
    def test_the_main_agent_is_told_how_to_start_coordinators(self):
        told = read("texts/session.json")["hookSpecificOutput"]["additionalContext"]
        for part in ["`carbon:coordinator`", "several at once", "`seat`"]:
            self.assertIn(part, told)

    def test_both_types_of_helper_name_their_seat_when_they_ground(self):
        for name in ["worker", "coordinator"]:
            text = (ROOT / f"agents/{name}.md").read_text(encoding="utf-8")
            line = next(line for line in text.splitlines() if line.startswith("- Ground first"))
            self.assertIn("`seat`", line, name)

    def test_the_page_says_how_a_person_uses_it(self):
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("\n## Several seats from one chat\n", text)
        text = text.split("\n## Several seats from one chat\n")[1].split("\n## ")[0]
        for part in ["`carbon:coordinator`", "`carbon:worker`", "at the same time"]:
            self.assertIn(part, text)


class Readme(unittest.TestCase):
    def test_it_says_how_to_set_the_plugin_up(self):
        # Claude Code may install a plugin without asking its questions.
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        steps = ["/plugin install carbon@100monkeys-ai\n", "/plugin configure carbon@100monkeys-ai\n", "/reload-plugins\n"]
        at = [text.find(step) for step in steps]
        self.assertNotIn(-1, at)
        self.assertEqual(at, sorted(at))

    def test_it_says_what_to_do_when_a_seat_is_at_its_cap(self):
        rows = (ROOT / "README.md").read_text(encoding="utf-8").split("## When something is refused")[1]
        row = next((line for line in rows.splitlines() if "at its cap" in line), "")
        self.assertIn("seats.release", row)
        self.assertIn("handoff", row)
        # Without the session's name the command asks for one more session.
        self.assertIn("carbon -w <workspace> --profile <profile> --session <session> call", row)

    def test_it_says_when_a_helpers_place_is_free_again(self):
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        start = "**When there are more helpers than sessions.**"
        places = next(line for line in text.splitlines() if line.startswith(start))
        for part in ["helper has finished", "free", "first reads its grounding again"]:
            self.assertIn(part, places)

    def test_it_says_when_copies_are_deleted(self):
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        files = next(line for line in text.splitlines() if line.startswith("**Files.**"))
        for part in ["helper has finished", "Claude Code ends", "within ten minutes", "`carbon mcp clear-copies`"]:
            self.assertIn(part, files)
        # An older `carbon` does not run with this plugin, so the page names no second version.
        self.assertNotIn("or later", files)

    def test_an_agent_tells_the_person_why_it_has_no_tools(self):
        # Claude Code shows a person nothing of what the stand-in tool says.
        for word in ["session", "helper"]:
            said = read(f"texts/{word}.json")["hookSpecificOutput"]["additionalContext"]
            self.assertIn("`Not ready`", said)


class WithoutAShell(unittest.TestCase):
    def tools(self, name):
        head = (ROOT / f"agents/{name}.md").read_text(encoding="utf-8").split("---")[1]
        return re.search(r"^tools: (.*)$", head, re.M).group(1).split(", ")

    def test_the_worker_has_no_shell_and_writes_no_files(self):
        self.assertEqual(self.tools("worker"), ["Read", "Grep", "Glob", "ToolSearch", "SendMessage", PREFIX + "*"])

    def test_the_coordinator_can_also_start_helpers(self):
        self.assertEqual(sorted(self.tools("coordinator")), sorted([*self.tools("worker"), "Agent"]))

    def test_both_settings_files_take_the_shell_away(self):
        for name, mode in [("person", "default"), ("company", "dontAsk")]:
            rules = read(f"settings/{name}.json")["permissions"]
            self.assertLessEqual(SHELLS, set(rules["deny"]), name)
            self.assertEqual(rules["defaultMode"], mode)
            self.assertEqual(rules["disableBypassPermissionsMode"], "disable")
            # In auto mode a classifier would answer in place of the person.
            self.assertEqual(rules.get("disableAutoMode"), "disable", name)
            self.assertIs(rules["blockWritesOutsideWorkingDirectories"], True)
            for rule in rules["allow"]:
                self.assertRegex(rule, r"^(mcp__plugin_carbon_carbon__\*|Read\(.+\))$")

    def test_the_company_file_locks_this_plugin_on(self):
        s = read("settings/company.json")
        this = {"source": "github", "repo": "100monkeys-ai/carbon-plugin"}
        self.assertIs(s["enabledPlugins"][f"{PLUGIN}@{MARKET}"], True)
        self.assertEqual(s["extraKnownMarketplaces"][MARKET]["source"], this)
        self.assertEqual(s["strictKnownMarketplaces"], [this])
        for key in ["allowManagedHooksOnly", "allowManagedPermissionRulesOnly", "disableSideloadFlags"]:
            self.assertIs(s[key], True, key)
        answers = s["pluginConfigs"][f"{PLUGIN}@{MARKET}"]["options"]
        self.assertLessEqual(set(answers), set(read(".claude-plugin/plugin.json")["userConfig"]))


class Links(unittest.TestCase):
    def test_every_file_the_texts_link_to_is_here(self):
        for text in ["README.md", "CONTRIBUTING.md"]:
            for link in re.findall(r"\]\((?!https?:)([^)#]+)", (ROOT / text).read_text(encoding="utf-8")):
                self.assertTrue((ROOT / link).exists(), f"{text}: {link}")


if __name__ == "__main__":
    unittest.main()
