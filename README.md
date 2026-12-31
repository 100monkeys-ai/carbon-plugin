# Carbon for Claude Code, Codex and Grok

A plugin for working with [Carbon Forge](https://carbonforge.dev). This page is about Claude Code first; what is different in Codex is under [In Codex](#in-codex). For Grok there is [a page of its own](grok/README.md).

- **One plugin, every agent.** The main agent and each helper agent work in a session of their own, on the seats you gave them. You set up no profile for each helper.
- **Grounded before they act.** An agent reads a workspace's grounding before its first other call, and again after its context was compacted. Until it has, its calls are refused.
- **No shell needed for Carbon.** Agents get the server's tools, and tools to write a copy of the code, patch, land, publish and wait for a run.
- **No agent holds a token.** One local program holds them, in memory only.

## What you need

- Claude Code 2.1.328 or later. An older one may ignore that it is too old, so check with `claude --version`.
- Linux or macOS. Windows has not been tried.
- The [`carbon`](https://carbon-scm.com/docs/cli/install) command line on your `PATH`, version 5.3.0 or later.
- Yourself signed in, and a profile for a seat:

  ```sh
  carbon auth login
  carbon -w <workspace-uuid> config profiles create main --grant <grant-uuid> --activate
  ```

  You make the seat and its grant on Carbon Forge, under Settings › Agent grants. The plugin never works with your own sign-in: that would make an agent look like you.

  This says `ready` when that profile is there and has a seat, and otherwise what is missing. It does not see whether you are signed in:

  ```sh
  carbon mcp proxy --agents --check --main main && echo ready
  ```

## Install

In Claude Code:

```text
/plugin marketplace add 100monkeys-ai/carbon-plugin
/plugin install carbon@100monkeys-ai
/plugin configure carbon@100monkeys-ai
/reload-plugins
```

`/plugin configure` asks the questions below; Claude Code may install a plugin without asking them. **You can leave every one as it is** if the profile `carbon` uses by default has a seat. `/reload-plugins` starts the plugin with your answers. If it says that this would cost an uncached request and stops, enter `/reload-plugins --force`.

| Question | Left as it is |
| --- | --- |
| Profile for the main agent | The one `carbon` uses by default. It needs a seat |
| Profile for helper agents | The main agent's. Each helper gets a session of its own on the same seat |
| Profiles by type of helper | None |
| Folder for copies | The folder `carbon` in your home folder |
| Ask me before landing and publishing | Yes |

You can change them later with the same two commands. Your answers are kept in your own Claude Code settings. A repository you open cannot change them.

**When there are more helpers than sessions.** A seat has a limit on how many sessions it can have at once. A helper past that limit is refused, and told so. Raise the seat's limit on Carbon Forge, or make a second seat for helpers and enter its profile. Two Claude Code windows open at once need two sessions as well. Once a helper has finished, its place is free for the next one. If it goes on later, it gets a session again and first reads its grounding again. An older `carbon` keeps the place of a finished helper until its session runs out.

## Several seats from one chat

This needs `carbon` 5.7.0 or later.

Tell the main agent what you want done and on which seats, by their names on Carbon Forge. For example, with two seats named `website` and `billing`:

> Start a coordinator on `website` and have it repair the search page. Start another on `billing` for the open items there.

Both work at the same time, and you go on in the same chat. To say something to one of them, tell the main agent which one it is for.

| Agent type | What it does |
| --- | --- |
| `carbon:coordinator` | Runs one seat, and starts workers of its own |
| `carbon:worker` | Does one task and reports |

- **The agent that starts a helper chooses its seat** and writes the seat's name into its brief. The helper gives that name in its first call.
- **You need a profile for each seat, with the seat's name,** made as under [What you need](#what-you-need): `carbon -w <workspace-uuid> config profiles create <seat> --grant <grant-uuid>`. A name without a profile is refused. The seat also needs room for one more session.
- **A helper that names no seat** works under the profile for helper agents, as above.
- **A coordinator's proposals and questions** wait for you on Carbon Forge, whoever started it.
- **When you close Claude Code,** the sessions of all its agents end. The seats and their work stay.

## Updates

Each published change is a new version. Claude Code does not update plugins from other people by itself unless you switch it on:

- **By itself:** `/plugin`, **Marketplaces**, `100monkeys-ai`, then turn on auto-update.
- **By hand:** `claude plugin update carbon@100monkeys-ai` in your shell.

`carbon` is updated apart from the plugin, with `carbon upgrade`.

## What runs on your computer

| What | When | What it does |
| --- | --- | --- |
| `carbon mcp proxy --agents` | As long as Claude Code runs | Passes the agents' calls to the server your profile names, and nowhere else |
| [`hooks/start.sh`](hooks/start.sh) | When a session or a helper starts | Checks that `carbon` is there and prints one of the [texts](texts) |

The plugin downloads nothing. The program reads your sign-in from where `carbon` keeps it, exchanges it for a short-lived token for each agent, and writes none of them down. When Claude Code stops it, it tries to end the agents' sessions, so that the seat is free again. Claude Code may kill it before that is done; the next program then gives each agent its own session back.

**Files.** The tools read and write only inside the folder for copies. `discard` deletes only a copy that `materialize` made. Copies are also deleted by themselves: a helper's when the helper has finished, and all others when Claude Code ends. What a crash leaves over goes at the next start, or by hand with `carbon mcp clear-copies`. This needs `carbon` 5.7.0 or later; an older one leaves copies until they are discarded.

**Pages.** Nobody is asked before an agent writes a page. In a public workspace, anyone can read it at once.

**Never offered to an agent:** starting programs, signing in or out, changing the settings of `carbon`, upgrading it, and making or ending tokens.

## How it knows which agent calls

Claude Code gives each call an id. Before a call, a hook tells the local program which agent the id belongs to. What an agent writes about its own name is not read. The program refuses a call when it has no id, when no hook named its owner, when two owners were named, or when another plugin changed the call on its way.

**What this cannot do**

- Agents under one user of a computer are told apart. They are not walled off from each other.
- If this plugin's hooks are switched off while another plugin's hooks call its tools, that plugin can give a call a false owner. Install only plugins you trust. A company can close this: `allowManagedHooksOnly` and a plugin that managed settings switch on, as in [`settings/company.json`](settings/company.json).
- It can prove that the grounding was handed to an agent, not that the agent took it in.
- An agent with a shell can use your sign-in without this plugin. See the next section.

## Agents without a shell

A plugin cannot change what Claude Code allows. These two files can. Read them before you use them, and merge them with what you already have.

| File | For | What it does |
| --- | --- | --- |
| [`settings/person.json`](settings/person.json) | You: `~/.claude/settings.json` | Takes away the shell and other ways to run programs. Asks you about everything that is not listed |
| [`settings/company.json`](settings/company.json) | An administrator: `managed-settings.json` | The same, but refuses what is not listed. Switches this plugin on for everybody, and allows hooks, skills, agents and MCP servers only from it |

- **Tests and builds** then run in a pipeline on the lane.
- **The company file and landing.** Where everything unlisted is refused, a question to a person counts as a refusal. So under that file agents cannot land, review, approve, publish, or start a pipeline by hand while `ask` is `true`. Pipelines that a lane's update starts still run. Set it to `false` when the seats' own rights are enough for you.
- **Your own commands.** Both files take the whole shell away. Do not put back a command that can run other commands, such as `python`, `node`, `npm`, `make`, `env` or `ssh`: each of them is a whole shell.
- **Another folder for copies** needs its path in the `Read(...)` rule too.
- **MCP servers you added yourself** keep working under the file for a person. One that can run programs gives the shell back.

The agent types `carbon:worker` and `carbon:coordinator` have no shell and write no files, whatever your settings are. A coordinator can start helpers of other types too, and those have the tools your settings leave them.

## When something is refused

| The agent reports | What to do |
| --- | --- |
| There are no Carbon tools, `carbon` is missing or too old | Install or upgrade `carbon` to 5.3.0 or later, then start Claude Code again |
| A profile is missing or has no seat | Make one as under [What you need](#what-you-need). Then `/plugin configure carbon@100monkeys-ai`, and `/reload-plugins` |
| The seat is at its cap of open sessions | Something else works on the seat, or a program that was killed left its session open. The refusal names the open session after `Open now`, for example `main-0a1b2c3d`. Only if nothing uses it any more, end it in a shell: `carbon -w <workspace> --profile <profile> --session <session> call seats.release '{"seat": "<seat>", "reason": "handoff"}'`. Or raise the seat's limit |
| A call came without an id, or no hook said who made it | An agent that started before the plugin was switched on may have no hooks: start a new agent. Otherwise look in `/plugin` whether `carbon` is switched on, and in `/hooks` for its hooks |
| This version of the harness is not supported | Claude Code changed what this plugin needs. Please open an issue |

## In Codex

The same plugin serves [Codex](https://github.com/openai/codex), with files of its own. The main agent and each helper agent, also one that a helper started, work in a session of their own there too.

**You need**

- Codex 0.180.0. That is the version the plugin was made for. It rests on things Codex does not document, so with another version every call may be refused.
- `carbon` 5.4.0 or later, yourself signed in, and a profile for a seat, as under [What you need](#what-you-need).
- Linux or macOS. Windows has not been tried.

**Install,** in your shell:

```sh
codex plugin marketplace add 100monkeys-ai/carbon-plugin
codex plugin add carbon@100monkeys-ai
```

Then start Codex. **It asks you once to trust the plugin's hooks.** Look at them, then choose **Trust all and continue**. Until you do, no hook says who makes a call, and every Carbon call is refused. Codex asks again after each update of the plugin. `/hooks` shows them later.

**Codex waits at its start** until Carbon's tools are there, usually some seconds. The same setting makes `codex exec` end with an error if the program cannot start, for example when `carbon` is missing.

**Which seat an agent works on.** A plugin of Codex cannot ask you questions, so your settings of `carbon` decide:

| Agent | Profile |
| --- | --- |
| Main agent | The one `carbon` uses by default: `carbon config profiles activate <name>` chooses it. `CARBON_PROFILE` in the environment comes before it |
| Helper agents | The one that `CARBON_HELPERS` names in the environment Codex is started in. Without it, the main agent's, each helper in a session of its own |

**The grounding comes in parts.** Codex cuts the middle out of a long answer. So an agent gets the grounding in parts of at most 35,000 bytes, one call each, and gives back a code from the middle of each. Its other calls are refused until it has. A code shows that the agent saw the middle of a part, not that it read every word. An agent that prints two parts together can lose text between them; each part tells it not to.

**What asks you first** is up to your settings in Codex. [`settings/codex.toml`](settings/codex.toml) has them ready to merge into `~/.codex/config.toml`: it takes the shell away, and asks you before code lands, is approved, cut or pushed. The plugin cannot enforce it, and settings that never ask make it empty. What the seat may do on the server holds in any case. A call that would land code without a lane is always refused.

**What Codex does not have**

- The agent type `carbon:worker`. A helper has the tools your settings give it.
- Profiles by type of helper.
- A file for a company. Codex's setting that allows only managed hooks leaves out this plugin's too, and then every call is refused.

**Updates:** `codex plugin marketplace upgrade 100monkeys-ai`, then `codex plugin add carbon@100monkeys-ai` again.

**If a call is refused** because no hook said which agent made it, look in `/hooks` whether the plugin's hooks are trusted and switched on. If Codex shows an old list of tools after you have signed in, start it again.

## In Grok

The plugin for the Grok CLI is in a folder of its own. [Carbon for Grok](grok/README.md) says how to install it.

## About this repository

The source is the code tree `repos/carbon-plugin` in Carbon. This GitHub repository is a mirror of it: nothing is committed here, and pull requests cannot be merged. Issues are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md).

[Apache License 2.0](LICENSE).
