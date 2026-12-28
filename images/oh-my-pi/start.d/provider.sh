#!/bin/bash
# Check the OpenAI-compatible provider that moose sets with variables, before any
# session uses it. It lists the models once with our extension
# (openai-provider.js) and looks for ours. Only then does it make the file that
# tells the `omp` wrapper to load the extension. So when a new version of
# oh-my-pi no longer takes our extension, the sessions start without it instead of
# not starting at all.
#
# The check has a config dir of its own, so it does not read or write the user's
# files. It only unpacks oh-my-pi's native addon into ~/.omp/natives, which the
# first session does otherwise.
#
# The file is made again at each start, so a cleared value leaves nothing behind.
set -euo pipefail

ready=/tmp/moose-terminal/openai-provider
rm -f "$ready"
if [ -z "${OMP_CUSTOM_BASE_URL:-}" ] || [ -z "${OMP_CUSTOM_MODEL:-}" ]; then
  if [ -n "${OMP_CUSTOM_BASE_URL:-}${OMP_CUSTOM_MODEL:-}" ]; then
    echo "OpenAI-compatible provider: off, it needs both a base URL and a model"
  fi
  exit 0
fi

dir=$(mktemp -d)
trap 'rm -rf "$dir"' EXIT
out=$(PI_CODING_AGENT_DIR="$dir" MOOSE_PROVIDER_CHECK=1 timeout 30 \
  /opt/omp/bin/omp models --json --no-extensions -e /opt/moose-terminal/openai-provider.js 2>&1 </dev/null) || true
name=$(sed -n 's/^moose-provider: //p' <<<"$out" | head -n 1)
list=$(grep -v '^moose-provider: ' <<<"$out" || true)
if [ -n "$name" ] && grep -qF -- "${name%%/*}" <<<"$list" && grep -qF -- "${name#*/}" <<<"$list"; then
  mkdir -p "${ready%/*}"
  touch "$ready"
  echo "OpenAI-compatible provider: on, $name"
else
  echo "warning: the OpenAI-compatible provider could not be set up, oh-my-pi starts without it" >&2
  head -c 600 <<<"$out" >&2
fi
