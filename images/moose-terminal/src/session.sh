#!/bin/bash
# What a new tmux session runs. A CLI image sets MOOSE_TERMINAL_COMMAND (for
# example "claude"), and the session starts it in the folder. When the CLI
# exits (an exit key, /exit, a crash), the session ends too. attach.js then
# tells the page, which shows "Session ended". A shell after the CLI would be a
# surprise, so the user has to ask for it: "Open the terminal" starts a session
# with MOOSE_TERMINAL_SHELL=1, which runs a plain shell in the same folder.
# With no command set (the plain base), the session is a shell, as it always was.
#
# No login shell (bash -l): Debian's /etc/profile resets PATH, and the image's
# PATH holds the home's bin folders. An interactive bash still reads
# /etc/bash.bashrc and ~/.bashrc.
if [ -n "${MOOSE_TERMINAL_COMMAND:-}" ] && [ -z "${MOOSE_TERMINAL_SHELL:-}" ]; then
  exec bash -c "$MOOSE_TERMINAL_COMMAND${MOOSE_RESUME_ARGS:+ $MOOSE_RESUME_ARGS}${MOOSE_LAUNCH_FLAGS:+ $MOOSE_LAUNCH_FLAGS}"
fi
exec bash
