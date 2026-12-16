#!/bin/bash
# What a terminal session starts for Codex (MOOSE_TERMINAL_COMMAND).
#
# The page's remote toggle passes --moose-remote, which is ours and not a Codex
# flag. Before that, codex-remote.py has started the background service.
#
# Until remote control is used, Codex runs with --no-daemon, so each session
# holds its own transcript open and the page can tell which conversation it is.
# A remote session has to use the background service, or another device cannot
# see it. Once that service runs, every session goes through it: Codex locks a
# conversation the service has open against any Codex outside it.
#
# The sandbox is off for both (see the Dockerfile). The service takes no flag:
# start.d/codex-home.py puts the same setting in the config.
daemon=--no-daemon
args=()
for a in "$@"; do
  if [ "$a" = --moose-remote ]; then daemon=; else args+=("$a"); fi
done
if pgrep -f 'app-server .*--listen unix://' >/dev/null; then daemon=; fi
exec codex $daemon --sandbox danger-full-access "${args[@]}"
