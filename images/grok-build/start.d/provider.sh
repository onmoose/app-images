#!/bin/bash
# Give Grok Build the OpenAI-compatible model that moose sets with variables (see
# openai-provider.py). /etc/grok/managed_config.toml is a link to the file made here,
# so every way to start Grok Build reads it: a new session, a resumed one, and a
# `grok` typed in a plain shell.
#
# The file is made again at each start, so a changed or cleared value leaves nothing
# behind. With no file, Grok Build starts as if the link did not exist.
#
# A file that Grok Build refuses could stop every session. So the pinned version first
# lists its models with it, in a home of its own. When ours is not in the list, the
# file goes away and Grok Build starts without it.
set -euo pipefail

file=/tmp/moose-terminal/grok-managed-config.toml
rm -rf "$file"
if [ -z "${GROK_BUILD_CUSTOM_BASE_URL:-}" ] || [ -z "${GROK_BUILD_CUSTOM_MODEL:-}" ]; then
  if [ -n "${GROK_BUILD_CUSTOM_BASE_URL:-}${GROK_BUILD_CUSTOM_MODEL:-}" ]; then
    echo "OpenAI-compatible provider: off, it needs both a base URL and a model"
  fi
  exit 0
fi

mkdir -p "${file%/*}"
home=$(mktemp -d)
trap 'rm -rf "$home"' EXIT
name=$(python3 /opt/moose-terminal/openai-provider.py "$file") || name=
id=$(sed -n 's/^default = "\(.*\)"$/\1/p' "$file" 2>/dev/null) || id=
out=$(env -u XAI_API_KEY -u GROK_CODE_XAI_API_KEY GROK_HOME="$home" timeout 30 grok models 2>&1 </dev/null) || true
if [ -n "$name" ] && [ -n "$id" ] && grep -qF -- "$id" <<<"$out"; then
  echo "OpenAI-compatible provider: on, $name"
else
  rm -f "$file"
  echo "warning: the OpenAI-compatible provider could not be set up, Grok Build starts without it" >&2
  head -c 600 <<<"$out" >&2
fi
