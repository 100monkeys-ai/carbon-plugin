# Contributing

The source of record is the code tree `repos/carbon-plugin` in the `carbon-scm` workspace of Carbon. The GitHub repository is rendered from it each time a cut is pushed. Nobody commits there, and a pull request there cannot be merged: the next push would overwrite it. Issues are welcome on GitHub.

A change arrives as a lane on that tree, as it does for [`carbon` itself](https://github.com/100monkeys-ai/carbon-cli/blob/main/CONTRIBUTING.md).

Check a lane like this:

```sh
carbon materialize -t repos/carbon-plugin --lane fix/<topic> ./check
cd check
python3 tests/files.py
claude plugin validate .
```

- The validator warns that no version is given. That is meant: without one, each published commit is an update.
- The program behind the plugin is `carbon mcp proxy --agents`, in the tree `repos/carbon-cli`.
- Check the form of every file against [Claude Code's documentation](https://code.claude.com/docs/en/plugins/overview), not from memory.

By contributing you agree that your contribution is licensed under the Apache License 2.0.
