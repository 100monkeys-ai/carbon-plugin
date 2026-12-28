# Contributing

The source of record is the code tree `repos/carbon-plugin` in the `carbon-scm` workspace of Carbon. The GitHub repository is rendered from it each time a cut is pushed. Nobody commits there, and a pull request there cannot be merged: the next push would overwrite it. Issues are welcome on GitHub.

A change arrives as a lane on that tree, as it does for [`carbon` itself](https://github.com/100monkeys-ai/carbon-cli/blob/main/CONTRIBUTING.md).

Check a lane like this:

```sh
carbon materialize -t repos/carbon-plugin --lane fix/<topic> ./check
cd check
python3 tests/files.py
python3 tests/codex.py
python3 tests/grok.py
claude plugin validate .
```

Before a release, start Claude Code with the plugin against a stand-in server too:

```sh
python3 tests/release.py
```

It needs Claude Code, signed in, and the `carbon` that is to be released, on the `PATH` or named with `--carbon`. It asks a real model a few short questions, so it costs a little. It exits with 1 if a check failed.

- The validator warns that no version is given. That is meant: without one, each published commit is an update.
- The program behind the plugin is `carbon mcp proxy --agents`, in the tree `repos/carbon-cli`.
- Check the form of every file against [Claude Code's documentation](https://code.claude.com/docs/en/plugins/overview), not from memory. For those of Codex (`.codex-plugin/`, `codex/`, `settings/codex.toml`), check the source of the version the README names: what the plugin needs of it is mostly undocumented. For those of Grok (`grok/`), check the guide that Grok itself brings, in `~/.grok/docs/user-guide/`.
- `tests/release.py` starts neither Codex nor Grok.

By contributing you agree that your contribution is licensed under the Apache License 2.0.
