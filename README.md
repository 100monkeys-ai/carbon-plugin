# Carbon for Claude Code

A Claude Code plugin for working with [Carbon Forge](https://carbonforge.dev).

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

**When there are more helpers than sessions.** A seat has a limit on how many sessions it can have at once. A helper past that limit is refused, and told so. Raise the seat's limit on Carbon Forge, or make a second seat for helpers and enter its profile. Two Claude Code windows open at once need two sessions as well.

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

The plugin downloads nothing. The program reads your sign-in from where `carbon` keeps it, exchanges it for a short-lived token for each agent, and writes none of them down. When Claude Code stops it, it ends the agents' sessions, so the seat is free again.

**Files.** The tools read and write only inside the folder for copies. `discard` deletes only a copy that `materialize` made.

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

For a helper there is the agent type `carbon:worker`. It has no shell and writes no files, whatever your settings are.

## When something is refused

| The agent reports | What to do |
| --- | --- |
| There are no Carbon tools, `carbon` is missing or too old | Install or upgrade `carbon` to 5.3.0 or later, then start Claude Code again |
| A profile is missing or has no seat | Make one as under [What you need](#what-you-need). Then `/plugin configure carbon@100monkeys-ai`, and `/reload-plugins` |
| The seat is at its cap of open sessions | Something else works on the seat, for example `carbon` in a shell. End its session there: `carbon --profile <profile> call seats.release '{"seat": "<seat>", "reason": "handoff"}'`. Or raise the seat's limit |
| A call came without an id, or no hook said who made it | An agent that started before the plugin was switched on may have no hooks: start a new agent. Otherwise look in `/plugin` whether `carbon` is switched on, and in `/hooks` for its hooks |
| This version of the harness is not supported | Claude Code changed what this plugin needs. Please open an issue |

## About this repository

The source is the code tree `repos/carbon-plugin` in Carbon. This GitHub repository is a mirror of it: nothing is committed here, and pull requests cannot be merged. Issues are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md).

[Apache License 2.0](LICENSE).
