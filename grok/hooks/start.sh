#!/bin/sh
# Tells the person what is missing when a session starts. Grok gives an agent
# nothing of what this says; an agent learns it from the answer to its first
# call. 1 is the program's answer when a profile is missing or has no seat, and
# any other comes from a carbon that is too old, or from none.
carbon mcp proxy --agents --check --harness grok --tickets "$GROK_PLUGIN_DATA/calls" \
  --main "${CARBON_PROFILE:-}" --helpers "${CARBON_HELPERS:-}" >/dev/null 2>&1
case $? in
  0) ;;
  1) echo '{"systemMessage": "Carbon: the profile of carbon is missing or has no seat, so agents cannot use Carbon yet. Make one with: carbon -w <workspace-uuid> config profiles create main --grant <grant-uuid> --activate. Then start Grok again."}' ;;
  *) echo '{"systemMessage": "Carbon: the carbon command line is missing or too old for this plugin, so agents have no Carbon tools. Install or upgrade it (https://carbon-scm.com/docs/cli/install), then start Grok again."}' ;;
esac
