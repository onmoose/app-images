#!/bin/bash
# The command of a new session. It starts Cline, and makes the Anthropic key from
# moose count as a provider on the first start.
#
# Why: with only ANTHROPIC_API_KEY set, a plain `cline` still shows "Connect a
# model provider". Cline reads that key only when the provider is named:
# `cline -P anthropic`. That run saves the provider and the model in
# ~/.cline/data/settings/providers.json and never the key. The key stays in the
# environment, so a key that moose changes reaches the next session.
#
# When to do it: a plain start writes a default entry for Cline's own provider,
# with no sign-in in it. So "not set up yet" means providers.json is missing, or
# its last used provider is "cline" and that entry holds only its default
# settings. Once the user picks another provider, or signs in to Cline, we leave
# their choice alone.
set -u

key_is_used() {
  [ -n "${ANTHROPIC_API_KEY:-}" ] || return 1
  local file="$HOME/.cline/data/settings/providers.json"
  [ -f "$file" ] || return 0
  python3 - "$file" <<'PY'
import json, sys
try:
    data = json.load(open(sys.argv[1]))
except Exception:
    sys.exit(1)  # a file we cannot read counts as the user's choice
last = data.get("lastUsedProvider")
if last in (None, "anthropic"):
    sys.exit(0)
if last == "cline":
    entry = (data.get("providers") or {}).get("cline") or {}
    if set(entry) <= {"settings", "updatedAt", "tokenSource"}:
        sys.exit(0)
sys.exit(1)
PY
}

if key_is_used; then
  exec cline -P anthropic "$@"
fi
exec cline "$@"
