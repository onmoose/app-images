#!/bin/bash
# Check the OpenAI-compatible provider that moose sets with variables, before any
# session uses it. It lists the models once with our extension
# (openai-provider.js) and looks for ours. Only then does it make the file that
# tells the `pi` wrapper to load the extension. So when a new version of
# Pi no longer takes our extension, the sessions start without it instead of
# not starting at all.
#
# The check has a config dir of its own, so it does not read or write the user's
# files.
#
# The file is made again at each start, so a cleared value leaves nothing behind.
set -euo pipefail

ready=/tmp/moose-terminal/openai-provider
rm -f "$ready"
if [ -z "${PI_CUSTOM_BASE_URL:-}" ] || [ -z "${PI_CUSTOM_MODEL:-}" ]; then
  if [ -n "${PI_CUSTOM_BASE_URL:-}${PI_CUSTOM_MODEL:-}" ]; then
    echo "OpenAI-compatible provider: off, it needs both a base URL and a model"
  fi
  exit 0
fi

dir=$(mktemp -d)
trap 'rm -rf "$dir"' EXIT
out=$(PI_CODING_AGENT_DIR="$dir" MOOSE_PROVIDER_CHECK=1 timeout 30 \
  /opt/pi/bin/pi --offline --no-extensions -e /opt/moose-terminal/openai-provider.js --list-models 2>&1 </dev/null) || true
name=$(sed -n 's/^moose-provider: //p' <<<"$out" | head -n 1)
list=$(grep -v '^moose-provider: ' <<<"$out" || true)
if [ -n "$name" ] && grep -qF -- "${name%%/*}" <<<"$list" && grep -qF -- "${name#*/}" <<<"$list"; then
  mkdir -p "${ready%/*}"
  touch "$ready"
  echo "OpenAI-compatible provider: on, $name"
else
  echo "warning: the OpenAI-compatible provider could not be set up, Pi starts without it" >&2
  head -c 600 <<<"$out" >&2
fi
