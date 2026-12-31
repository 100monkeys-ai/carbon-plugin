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
FOR_HOOKS = {"name_caller", "helper_started", "helper_ended", "compacted"}
SHELLS = {"Bash", "PowerShell", "Monitor", "REPL"}


def read(path):
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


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
    def test_every_carbon_call_is_named_or_blocked(self):
        named = [(m, h) for e, m, h in hooks() if e == "PreToolUse"]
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
                self.assertIn(hook["tool"], FOR_HOOKS)
                self.assertEqual(hook["input"]["agent"], "${agent_id}")
                self.assertEqual(hook["input"]["session"], "${session_id}")
            else:
                self.assertEqual(hook["type"], "command")
                self.assertEqual(hook["command"], "sh")
                self.assertEqual(hook["args"][0], "${CLAUDE_PLUGIN_ROOT}/hooks/start.sh")
                word = {"SessionStart": "session", "SubagentStart": "helper"}[event]
                self.assertEqual(hook["args"][1], word)
                # The program is asked about the profiles it is started with, and
                # with its newest option, which one that is too old does not know.
                started = read(".mcp.json")["mcpServers"]["carbon"]["args"]
                at = started.index("--main")
                self.assertEqual(hook["args"][2:], started[at : at + 8])
                self.assertEqual(hook["args"][2::2], ["--main", "--helpers", "--helper-types", "--release"])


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
        for part in ["helper has finished", "Claude Code ends", "`carbon mcp clear-copies`"]:
            self.assertIn(part, files)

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
        self.assertEqual(self.tools("worker"), ["Read", "Grep", "Glob", "ToolSearch", PREFIX + "*"])

    def test_the_coordinator_can_also_start_helpers_and_write_to_them(self):
        self.assertEqual(sorted(self.tools("coordinator")), sorted([*self.tools("worker"), "Agent", "SendMessage"]))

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
