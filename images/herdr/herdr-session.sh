#!/bin/bash
# Start Herdr in a named session of its own for this project folder.
#
# Herdr keeps one server per session. A plain `herdr` always joins the one
# session called "default", and that server keeps the working folder it was
# first started in. So the first project a user opens would show up in every
# other project's tab too. Herdr's own answer is a named session: `herdr
# --session <name>` makes a server of its own for that name (its own socket and
# its own saved workspaces) and joins it on the next run. We give each folder
# its own name.
#
# The name is a short hash of the folder the base passes in MOOSE_FOLDER (for
# example "projects/app"). A hash is used because a name must be safe for a
# socket path (a unix socket path is short) and two folders must never share one.
# Two tabs in the same folder get the same name, so they join one Herdr. That is
# what Herdr's sessions are for: the panes and agents keep running after the tab
# closes, and the next tab in that folder shows them again.
#
# `exec`, so the Herdr client is the tmux pane's process. When the user detaches
# (prefix, then q) the client exits, the tmux session ends, and the page shows
# "Session ended". The Herdr server stays up on purpose, with the panes in it.
set -euo pipefail

folder="${MOOSE_FOLDER:-$PWD}"
name="h$(printf '%s' "$folder" | sha256sum | cut -c1-12)"
exec herdr --session "$name" "$@"
