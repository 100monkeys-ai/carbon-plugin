# Carbon for Grok

This folder is the plugin for the Grok CLI. The coordinator and each helper agent work with [Carbon Forge](https://carbonforge.dev) in a session of their own, on the seat you gave them. An agent reads a workspace's grounding before its first other call, and again after its context was compacted. Until it has, its calls are refused.

## What you need

- Grok 2.0.15. That is the version the plugin was made for.
- `carbon` 5.5.0 or later, yourself signed in, and a profile for a seat, as under [What you need](../README.md#what-you-need) on the first page.
- Linux or macOS. Windows has not been tried.

## Install

In your shell:

```sh
grok plugin install 100monkeys-ai/carbon-plugin#grok --trust
```

Then start Grok. Its hooks run only in a folder you trust: if Grok does not ask, enter `/hooks-trust`. Until you do, no hook says who makes a call, and every Carbon call is refused.

To update it: `grok plugin update carbon`.

## Which seat an agent works on

| Agent | Profile |
| --- | --- |
| Coordinator | The one `carbon` uses by default, or the one `CARBON_PROFILE` names in the environment Grok is started in |
| Helper agents | The one `CARBON_HELPERS` names there. Without it, the coordinator's, each helper in a session of its own |

A seat has a limit on how many sessions it can have at once. A helper past that limit is refused, and told so.

For a helper there is the agent type `carbon:worker`. It has no shell and writes no files.

## How it knows which agent calls

Before each Carbon call, a hook of the plugin asks Grok which agent makes it, and puts a ticket into the call. The ticket holds once, for that agent and that call. The local program takes it out, and refuses a call that has none. What an agent writes about its own name is not read.

- The tickets lie in the plugin's own data folder, which only your user can open. They hold no token and nothing of what a call says.
- **An agent with a shell, or one that may write files anywhere, can forge a ticket and so act under another agent's name.** Agents are told apart, not walled off from each other. The plugin's own type of helper, `carbon:worker`, has neither.
- A call of more than 128 KiB is refused, because Grok shows a hook only a part of it.

## What asks you first

That is up to your permission settings in Grok. The plugin cannot enforce it. What the seat may do on the server holds in any case, and a call that would land code without a lane is always refused.

## When something is refused

| The agent reports | What to do |
| --- | --- |
| No hook said who made the call | Enter `/hooks-trust`, and look in `/hooks` whether the plugin's hooks are switched on |
| A profile is missing or has no seat, or there are no Carbon tools | Do what Grok shows when it starts, then start it again |
| This version of Grok may not be supported | Grok changed what this plugin needs. Please open an issue |
