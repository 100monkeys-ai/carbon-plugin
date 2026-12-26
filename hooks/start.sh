#!/bin/sh
# What an agent is told when it starts: $1 is `session` or `helper`, and the
# rest is what the program is started with. Where it can't serve, that is said
# instead: 1 is its answer when a profile is missing or has no seat, and any
# other comes from a carbon that is too old, or from none.
texts="${0%/*}/../texts"
word=$1
shift
carbon mcp proxy --agents --check "$@" >/dev/null 2>&1
case $? in
  0) cat "$texts/$word.json" ;;
  1) cat "$texts/$word-no-seat.json" ;;
  *) cat "$texts/$word-no-carbon.json" ;;
esac
