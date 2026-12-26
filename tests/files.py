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
FOR_HOOKS = {"name_caller", "helper_started", "compacted"}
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

    def test_a_compaction_and_a_helpers_start_are_reported(self):
        told = {(e, m, h["tool"]) for e, m, h in hooks() if h["type"] == "mcp_tool"}
        self.assertLessEqual(
            {
                ("SessionStart", "compact|clear", "compacted"),
                ("PostCompact", "", "compacted"),
                ("SubagentStart", "", "helper_started"),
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
                self.assertEqual(hook["args"][1:], [word])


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
                ["/bin/sh", str(ROOT / "hooks/start.sh"), word],
                env={"PATH": folder},
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=20,
            )
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        return json.loads(done.stdout)

    def test_a_ready_carbon_is_asked_with_the_right_words(self):
        ready = '[ "$*" = "mcp proxy --agents --check" ]'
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


class WithoutAShell(unittest.TestCase):
    def test_the_worker_has_no_shell_and_writes_no_files(self):
        head = (ROOT / "agents/worker.md").read_text(encoding="utf-8").split("---")[1]
        tools = re.search(r"^tools: (.*)$", head, re.M).group(1).split(", ")
        self.assertEqual(tools, ["Read", "Grep", "Glob", "ToolSearch", PREFIX + "*"])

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
