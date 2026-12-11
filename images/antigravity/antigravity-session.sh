#!/bin/bash
# What a new terminal session in a project folder starts (moose-terminal
# MOOSE_TERMINAL_COMMAND).
#
# With no account the TUI shows the sign-in URL inside a scroll pane, wrapped
# over many lines, which is painful to copy and near impossible on a phone.
# `agy login` prints the same URL on one line and then reads the code from the
# terminal. So run that first, but only when the CLI itself says it is not
# signed in: the check costs a model listing, and a signed-in box skips it.
#
# This calls Google's own commands and does not modify the binary. Wrapping the
# unmodified harness is what Antigravity's terms allow.
set -uo pipefail

bin="$HOME/.local/bin/agy"
[ -x "$bin" ] || { echo "error: $bin is missing; the start step did not finish" >&2; exec bash; }

out=$(timeout 25 "$bin" models 2>&1 || true)
case "$out" in
  *"Please sign in"*) "$bin" login || true ;;
esac

exec "$bin"
