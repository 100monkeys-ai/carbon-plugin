"""The files for Grok fit each other. Needs Python 3.9 or later and `sh`, and reaches no network."""

import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GROK = ROOT / "grok"
SERVER = "carbon"
TICKETS = "${CLAUDE_PLUGIN_DATA}/calls"


def read(path):
    return json.loads((GROK / path).read_text(encoding="utf-8"))


def hooks(event):
    """Every hook of an event as (matcher, hook)."""
    for group in read("hooks/hooks.json")["hooks"].get(event, []):
        for hook in group["hooks"]:
            yield group.get("matcher", ""), hook


def program():
    return read(".mcp.json")["mcpServers"][SERVER]


def pairs(args):
    return list(zip(args, args[1:]))


class Manifest(unittest.TestCase):
    def test_it_is_the_same_plugin(self):
        claude = json.loads((ROOT / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(read("plugin.json")["name"], claude["name"])
        # With one, people would stay on it until it changes.
        self.assertNotIn("version", read("plugin.json"))


class Program(unittest.TestCase):
    def test_it_is_started_as_in_claude_code_but_for_grok(self):
        args = program()["args"]
        self.assertEqual(program()["command"], "carbon")
        self.assertEqual(args[:5], ["mcp", "proxy", "--agents", "--harness", "grok"])
        self.assertIn(("--tickets", TICKETS), pairs(args))
        claude = json.loads((ROOT / ".mcp.json").read_text(encoding="utf-8"))
        claude = pairs(claude["mcpServers"]["carbon"]["args"])
        for option in ["--first", "--before", "--runs", "--release"]:
            of = [value for key, value in claude if key == option]
            ours = [value for key, value in pairs(args) if key == option]
            self.assertEqual([v.replace(".", "_") for v in ours], [v.replace(".", "_") for v in of])
        # An agent is told this name, and Grok lists it without the dot.
        self.assertIn(("--first", "cortex_ground"), pairs(args))

    def test_the_person_names_the_profiles_and_no_token_is_passed_on(self):
        args = pairs(program()["args"])
        self.assertIn(("--main", "${CARBON_PROFILE:-}"), args)
        self.assertIn(("--helpers", "${CARBON_HELPERS:-}"), args)
        # Grok passes on only a few variables. The keychain needs these two.
        env = program()["env"]
        for name in ["DBUS_SESSION_BUS_ADDRESS", "XDG_RUNTIME_DIR"]:
            self.assertEqual(env[name], "${%s:-}" % name)
        self.assertNotIn("TOKEN", json.dumps(program()))


class Hooks(unittest.TestCase):
    def test_every_carbon_call_is_named_or_blocked(self):
        named = list(hooks("PreToolUse"))
        self.assertEqual(len(named), 1)
        matcher, hook = named[0]
        for tool in ["cortex_ground", "lanes_land", "land"]:
            self.assertTrue(re.fullmatch(matcher, f"mcp__{SERVER}__{tool}"), tool)
        self.assertEqual((hook["type"], hook["command"]), ("command", "carbon"))
        self.assertEqual(hook["args"], ["mcp", "caller", TICKETS])
        self.assertIs(hook["failClosed"], True)

    def test_a_compaction_is_reported(self):
        told = list(hooks("PostCompact"))
        self.assertEqual([(m, h["command"], h["args"]) for m, h in told], [("", "carbon", ["mcp", "caller", TICKETS])])


class Start(unittest.TestCase):
    """grok/hooks/start.sh, with a stand-in for `carbon`."""

    def say(self, carbon):
        ((_, hook),) = hooks("SessionStart")
        self.assertEqual(hook["command"], "sh")
        self.assertEqual(hook["args"], ["${CLAUDE_PLUGIN_ROOT}/hooks/start.sh"])
        with tempfile.TemporaryDirectory() as folder:
            if carbon is not None:
                stand_in = Path(folder, "carbon")
                stand_in.write_text(f"#!/bin/sh\necho noise; echo noise >&2\n{carbon}\n")
                stand_in.chmod(0o755)
            done = subprocess.run(
                ["/bin/sh", str(GROK / "hooks/start.sh")],
                env={"PATH": folder, "GROK_PLUGIN_DATA": "/data", "CARBON_PROFILE": "a lead"},
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=20,
            )
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        return json.loads(done.stdout)["systemMessage"] if done.stdout else None

    def test_a_ready_carbon_is_asked_with_the_right_words(self):
        words = "mcp proxy --agents --check --harness grok --tickets /data/calls --main a lead --helpers "
        self.assertIsNone(self.say(f'[ "$*" = "{words}" ] || exit 2'))

    def test_the_person_is_told_what_is_missing(self):
        for carbon in [None, "exit 2"]:
            self.assertIn("missing or too old", self.say(carbon))
        said = self.say("exit 1")
        self.assertIn("seat", said)
        self.assertNotIn("too old", said)


class Worker(unittest.TestCase):
    def test_it_has_no_shell_and_writes_no_files(self):
        head = (GROK / "agents/worker.md").read_text(encoding="utf-8").split("---")[1]
        tools = set(re.search(r"^tools: (.*)$", head, re.M).group(1).split(", "))
        # Both names of what reaches an MCP server: Grok has two ways to run.
        self.assertLessEqual({"search_tool", "use_tool", "GetMcpTools", "CallMcpTool"}, tools)
        self.assertLessEqual(tools, {"search_tool", "use_tool", "GetMcpTools", "CallMcpTool", "read_file", "grep", "list_dir"})
        # Grok takes none of these from a plugin's agent.
        for key in ["mcpServers", "hooks", "permissionMode"]:
            self.assertNotIn(key, head)


class Readme(unittest.TestCase):
    def test_the_page_says_how_to_install_it(self):
        text = (GROK / "README.md").read_text(encoding="utf-8")
        for part in [
            "grok plugin install 100monkeys-ai/carbon-plugin#grok --trust\n",
            "/hooks-trust",
            "Grok 2.0.15",
            "CARBON_HELPERS",
            "`carbon:worker`",
            "grok plugin update carbon",
        ]:
            self.assertIn(part, text)

    def test_the_first_page_leads_there(self):
        self.assertIn("](grok/README.md)", (ROOT / "README.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
