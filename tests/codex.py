"""The files for Codex fit each other. Needs Python 3.9 or later, and reaches no network."""

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NAME, SERVER = "carbon@100monkeys-ai", "carbon"
# What the local program asks a person about, under its own names and the server's.
LANDING = {
    "land",
    "publish",
    "lanes.land",
    "lanes.approve",
    "snapshots.cut",
    "snapshots.revert",
    "snapshots.approve",
    "archives.render",
    "archives.push",
    "archives.approve",
    "archives.set_remote",
    "changesets.revert",
    "clearances.review",
    "imports.start_git",
    "sites.publish",
    "pipelines.run",
    "pipelines.resume",
}


def read(path):
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


def manifest():
    return read(".codex-plugin/plugin.json")


def hooks():
    """Every hook as (event, matcher, hook)."""
    for event, groups in read(manifest()["hooks"])["hooks"].items():
        for group in groups:
            for hook in group["hooks"]:
                yield event, group.get("matcher", ""), hook


class Manifest(unittest.TestCase):
    def test_it_names_files_of_its_own(self):
        # Without them Codex takes those of Claude Code, which it cannot fill in.
        codex = manifest()
        self.assertEqual(codex["name"], read(".claude-plugin/plugin.json")["name"])
        self.assertNotIn("version", codex)
        for key in ["hooks", "mcpServers"]:
            self.assertTrue(codex[key].startswith("./codex/"), key)
            text = (ROOT / codex[key]).read_text(encoding="utf-8")
            self.assertNotIn("user_config", text)
            self.assertNotIn("CLAUDE", text)


class Program(unittest.TestCase):
    def setUp(self):
        self.server = read(manifest()["mcpServers"])["mcpServers"][SERVER]

    def test_it_is_started_as_in_claude_code_but_for_codex(self):
        args = self.server["args"]
        self.assertEqual(self.server["command"], "carbon")
        self.assertEqual(args[:5], ["mcp", "proxy", "--agents", "--harness", "codex"])
        claude = read(".mcp.json")["mcpServers"]["carbon"]["args"]
        pairs, others = list(zip(args, args[1:])), list(zip(claude, claude[1:]))
        for option in ["--first", "--before", "--runs", "--release"]:
            of = [value for key, value in others if key == option]
            self.assertEqual([value for key, value in pairs if key == option], of, option)

    def test_codex_waits_for_it_before_the_first_turn(self):
        # Codex starts a turn without the tools of a server that is not required.
        # The program first asks the Carbon server for them, which takes seconds.
        self.assertIs(self.server.get("required"), True)
        self.assertGreaterEqual(self.server["startup_timeout_sec"], 60)

    def test_it_gets_what_it_needs_of_the_environment_and_no_token(self):
        # Codex passes on only a few variables. The keychain needs the first two.
        passed = self.server["env_vars"]
        for name in ["DBUS_SESSION_BUS_ADDRESS", "XDG_RUNTIME_DIR", "CARBON_PROFILE", "CARBON_HELPERS"]:
            self.assertIn(name, passed)
        self.assertNotIn("CARBON_TOKEN", passed)


class Hooks(unittest.TestCase):
    def test_every_carbon_call_is_named_or_blocked(self):
        named = [(m, h) for e, m, h in hooks() if e == "PreToolUse"]
        self.assertEqual(len(named), 1)
        matcher, hook = named[0]
        for tool in ["cortex_ground", "lanes_land", "land"]:
            self.assertTrue(re.fullmatch(matcher, f"mcp__{SERVER}__{tool}"), tool)
        self.assertEqual((hook["server"], hook["tool"]), (SERVER, "name_caller"))
        self.assertEqual(hook["onFailure"], "block")
        # No agent here: Codex has none to fill in for a main agent, and the
        # hook would fail. The program takes it from what Codex adds itself.
        self.assertEqual(
            hook["input"],
            {"id": "${tool_use_id}", "session": "${session_id}", "input": "${tool_input}"},
        )

    def test_a_compaction_is_reported(self):
        told = [h for e, _, h in hooks() if e == "PostCompact"]
        self.assertEqual([(h["server"], h["tool"]) for h in told], [(SERVER, "compacted")])
        self.assertEqual(told[0]["input"], {"session": "${session_id}"})

    def test_agents_are_told_what_to_do_when_they_start(self):
        words = {}
        for event, _, hook in hooks():
            if hook["type"] == "command":
                started = re.fullmatch(
                    r'sh "\$PLUGIN_ROOT/hooks/start\.sh" (codex-\w+) --harness codex', hook["command"]
                )
                words[event] = started.group(1)
        self.assertEqual(words, {"SessionStart": "codex-session", "SubagentStart": "codex-helper"})
        for event, word in words.items():
            for state in ["", "-no-seat", "-no-carbon"]:
                text = read(f"texts/{word}{state}.json")
                self.assertEqual(text["hookSpecificOutput"]["hookEventName"], event)
                self.assertNotIn("Claude", json.dumps(text))
                self.assertNotIn("/plugin", json.dumps(text))
            text = read(f"texts/{word}.json")["hookSpecificOutput"]["additionalContext"]
            self.assertIn("`cortex_ground`", text)
            self.assertIn("part", text)


class Settings(unittest.TestCase):
    def setUp(self):
        self.text = (ROOT / "settings/codex.toml").read_text(encoding="utf-8")

    def test_they_take_the_shell_away(self):
        features = self.text.split("[features]\n")[1].split("\n[")[0]
        for name in ["shell_tool", "unified_exec"]:
            self.assertIn(f"{name} = false", features)

    def test_they_ask_before_code_lands(self):
        table = re.escape(f'[plugins."{NAME}".mcp_servers.{SERVER}.tools.')
        asked = re.findall(table + r'"([\w.]+)"\]\napproval_mode = "prompt"\n', self.text)
        self.assertEqual(sorted(asked), sorted(LANDING))


class Readme(unittest.TestCase):
    def test_it_says_what_a_person_has_to_know(self):
        text = (ROOT / "README.md").read_text(encoding="utf-8").split("## In Codex\n")[1]
        for part in [
            "codex plugin marketplace add 100monkeys-ai/carbon-plugin\n",
            f"codex plugin add {NAME}\n",
            "Trust all and continue",
            "Codex 0.180.0",
            "`carbon:worker`",
            "CARBON_HELPERS",
            "settings/codex.toml",
        ]:
            self.assertIn(part, text)


if __name__ == "__main__":
    unittest.main()
