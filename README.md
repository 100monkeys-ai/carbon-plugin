# Carbon for Claude Code, Codex and Grok

A plugin for working with [Carbon Forge](https://carbonforge.dev). This page is about Claude Code first; what is different in Codex is under [In Codex](#in-codex). For Grok there is [a page of its own](grok/README.md).

- **One plugin, every agent.** The main agent and each helper agent work in a session of their own, on the seats you gave them. You set up no profile for each helper.
- **Grounded before they act.** An agent reads a workspace's grounding before its first other call, and again after its context was compacted. Until it has, its calls are refused.
- **No shell needed for Carbon.** Agents get the server's tools, and tools to write a copy of the code, patch, land, publish and wait for a run.
- **No agent holds a token.** One local program holds them, in memory only.

## What you need

- Claude Code 2.1.328 or later. An older one may ignore that it is too old, so check with `claude --version`.
- Linux or macOS. Windows has not been tried.
- The [`carbon`](https://carbon-scm.com/docs/cli/install) command line on your `PATH`, version 5.8.0 or later. Upgrade it before you update the plugin: with an older one there are no Carbon tools, and no helper can start in any project.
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
| Helpers work only from items | No. [What it does](#helpers-that-work-only-from-items) |
| Helpers may write to the agent that started them | Yes. [What it does](#messages-to-the-agent-that-started-a-helper) |

You can change them later with the same two commands. Your answers are kept in your own Claude Code settings. A repository you open cannot change them.

**When there are more helpers than sessions.** A seat has a limit on how many sessions it can have at once. A helper past that limit is refused, and told so. Raise the seat's limit on Carbon Forge, or make a second seat for helpers and enter its profile. Two Claude Code windows open at once need two sessions as well. Once a helper has finished, its place is free for the next one. If it goes on later, it gets a session again and first reads its grounding again.

## Several seats from one chat

Tell the main agent what you want done and on which seats, by their names on Carbon Forge. For example, with two seats named `website` and `billing`:

> Start a coordinator on `website` and have it repair the search page. Start another on `billing` for the open items there.

Both work at the same time, and you go on in the same chat. To say something to one of them, tell the main agent which one it is for.

| Agent type | What it does |
| --- | --- |
| `carbon:coordinator` | Runs one seat, and starts workers of its own |
| `carbon:worker` | Does one task and reports. Where it was given an item, it works from that and reports there |

- **The agent that starts a helper chooses its seat** and writes the seat's name into its brief. The helper gives that name in its first call.
- **You need a profile for each seat, with the seat's name,** made as under [What you need](#what-you-need): `carbon -w <workspace-uuid> config profiles create <seat> --grant <grant-uuid>`. A name without a profile is refused. The seat also needs room for one more session.
- **A helper that names no seat** works under the profile for helper agents, as above.
- **A coordinator's proposals and questions** wait for you on Carbon Forge, whoever started it.
- **When you close Claude Code,** the sessions of all its agents end. The seats and their work stay.

## Helpers that work only from items

An agent that starts a helper can tell it anything, and what it says there stands in no record. For the plugin's own two types of helper you can rule that out with the setting **Helpers work only from items**. It is **off until** you switch it on: `/plugin configure carbon@100monkeys-ai`, then `/reload-plugins`. While it is on:

- **A worker starts only with this text,** with its seat and its item filled in. The item has to be open and assigned to that seat, and it shows on Carbon Forge as what the worker's session works from.

  > You hold the seat `<seat>`. Your item is `<item>`. Ground in Carbon Forge, then read your seat's grounding, your brief, your notices and your item. Work from those.

- **A coordinator starts only with this one,** with its seat filled in.

  > You hold the seat `<seat>`. Ground in Carbon Forge, then read your seat's grounding, your brief, your notices and the items of your seat. Work from those.

- **An agent can be sent only one message:** `Ground in Carbon Forge, read your notices, and work from those.` Everything else is refused, also when you typed it. Only messages to the agent that started a helper have [a setting of their own](#messages-to-the-agent-that-started-a-helper). What you want to say to another seat goes on its item, or in a notice.
- **The other fields of a start** say nothing of their own: the description is the helper's seat or its item, and its name is its seat or left out.
- **A helper of another type** starts as ever, but gets no Carbon call. A type of your own that is named `worker` or `coordinator` can't be told from the plugin's when it starts, so it is held like them. Give it another name.
- **A workflow** is refused.
- **A helper starts others of these two types only on seats under its own.** It first has to work from a start itself, and its grounding has to be answered. The main agent can start one on any seat you have a profile for.
- **A start begins a new helper.** One that ran before goes on when it is sent the one message, unless its start is over. Then start a new one.
- **Each start serves one helper,** the one Claude Code reports for it. Until that report comes, the first of its type that begins to run after it can work. A start that failed or was denied serves none. When the agent that made it is done and its turn ends, a start without a helper is over. Any other helper gets no Carbon call but the first, the grounding. After `/reload-plugins` or a restart, helpers have to be started anew. After `/clear` they work on.

A worker needs a seat of its own, under the seat of the agent that starts it: Carbon Forge lets only a seat above another one, or a person, say what it works from. The profile of that seat has to name its workspace, as one made under [What you need](#what-you-need) does.

**Whoever may change the plugin's settings on your computer can switch this off.** It is a setting of yours, not a rule of Carbon Forge: nobody there sees whether it is on. It holds in Claude Code only, not in Codex or Grok.

Before each start, message and workflow, Claude Code asks the plugin's local program. **When that program does not run, they are all refused, in every project, also with both settings off,** because the program is what knows your settings. That is so when `carbon` is missing or too old, or the profiles by type of helper are entered wrongly. `/mcp` shows whether it runs. To go on without Carbon, switch the plugin off in `/plugin`. When it runs and Carbon Forge gives no answer, a worker can't start, because its item can't be read. A program whose main agent has no seat refuses none of them: no agent gets a Carbon call then.

### Messages to the agent that started a helper

Whether a helper may write to the agent that started it, in its own words, is a second setting: **Helpers may write to the agent that started them**. It is **allowed until** you switch it off, and it holds whatever the other setting is. Every other message goes by the other setting.

- **The agent is named by its id,** or `main` for the one you chat with. A helper reads which it is when it grounds.
- **Switched off,** a message to a name is refused too, because it could be that agent's. One to another agent's id is not.
- **A helper in the foreground** has no need to write to it: the agent waits for it anyway, and gets the last thing it says. The local program does not know who started such a helper, or one whose start was not reported to it. While helpers work only from items, it can't write in its own words. While they do not, nothing it writes is refused, also with this setting off.
- **The one fixed message** goes through in every case.
- **Names of helpers:** while this is switched off, or helpers work only from items, no helper can be named `main` or like another agent's id. A message to it would pass for one to that agent. For the same reason no start goes on with a helper that ran before.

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

**Files.** The tools read and write only inside the folder for copies. `discard` deletes only a copy that `materialize` made. Copies are also deleted by themselves: a helper's when the helper has finished, and all others when Claude Code ends. When only the program stops, as with `/reload-plugins` or in a crash, an agent that goes on within ten minutes keeps its copies. After that time the rest is deleted by a program that runs or starts then, or by hand with `carbon mcp clear-copies`. It is the same when Claude Code ends without telling the program.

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
| There are no Carbon tools, `carbon` is missing or too old | Install or upgrade `carbon` to 5.8.0 or later, then start Claude Code again. Until then no helper can start, in any project. To go on without Carbon, switch the plugin off in `/plugin` |
| A helper could not be started or written to | Where [helpers work only from items](#helpers-that-work-only-from-items), the refusal says which text to use or what is wrong with the item. Otherwise the local program does not run: see `/mcp`, and whether `carbon` is there and new enough |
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
