#!/bin/bash
# Seed Codex's config on first start, so a box never phones the update check and
# a login never depends on a keyring the headless box does not have.
#
# check_for_update_on_startup: Codex checks for updates at start and shows an
# "Update available!" prompt. The catalog release pins the version, so the check
# is off. `codex update` is a user command and must never run.
# cli_auth_credentials_store: "file" keeps logins in ~/.codex, the persisted
# home. The keyring option needs an OS keyring the box does not have.
#
# The seed runs only when the file is absent, so a user's later edits (a model,
# an approval policy, an MCP server) survive a restart. The sandbox is not here:
# every session gets the --sandbox flag from codex-session.sh, which a config edit
# cannot reach. The background service takes no flag, so codex-home.py adds the
# setting for it.
set -euo pipefail

cfg="$HOME/.codex/config.toml"
if [ ! -f "$cfg" ]; then
  mkdir -p "$(dirname "$cfg")"
  cat > "$cfg" <<'EOF'
check_for_update_on_startup = false
cli_auth_credentials_store = "file"
EOF
fi

# An OpenAI-compatible provider from CODEX_CUSTOM_BASE_URL, _MODEL and _API_KEY
# (see codex-provider.py). A failure here must not stop the steps below, or Codex.
python3 /opt/moose-terminal/codex-provider.py start || echo "warning: the OpenAI-compatible provider could not be set up, Codex starts without it" >&2

python3 /opt/moose-terminal/codex-home.py

# Confirm the baked binary runs in this image. The probe waits for the line this
# prints, so a pass means the CLI itself starts, not just the project page.
codex --version >/dev/null
echo "codex is installed"
