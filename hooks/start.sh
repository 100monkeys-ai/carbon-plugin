#!/bin/sh
# What an agent is told when it starts: $1 is `session` or `helper`.
# Without a carbon that can serve this plugin, that is said instead.
texts="${0%/*}/../texts"
if carbon mcp proxy --agents --check >/dev/null 2>&1; then
  cat "$texts/$1.json"
else
  cat "$texts/$1-no-carbon.json"
fi
