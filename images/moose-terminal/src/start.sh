#!/bin/bash
# The start script of every terminal app image.
set -euo pipefail

# HOME is the app's persisted data dir (logins, mise installs, shell history).
# moose binds it and chowns it to the runtime uid.
mkdir -p "$HOME" "$HOME/.local/bin" 2>/dev/null || true
if [ ! -w "$HOME" ]; then
  echo "error: HOME ($HOME) is not writable by uid $(id -u). The app's data dir must be bound there." >&2
  exit 1
fi

# XDG_RUNTIME_DIR is where a tool keeps a socket that only its user may reach,
# such as Claude Code's cross-session messaging. The standard says it is 0700 and
# belongs to the user. /tmp cannot be it: it is shared, and on a box with the
# userns-remap it shows as uid 1000000, so a tool that checks the owner refuses
# it. The check also walks every parent of the path, so a private directory
# under /tmp is refused for the same reason. HOME is the data bind and belongs
# to the runtime uid, so the runtime dir lives there.
mkdir -p "$HOME/.run"
chmod 0700 "$HOME/.run"
export XDG_RUNTIME_DIR="$HOME/.run"

# moose runs the app as a uid with no line in /etc/passwd. Some tools refuse that
# (ssh: "No user exists for uid"; Node's os.userInfo() throws). nss_wrapper gives
# the uid a name from a file in /tmp, with no root needed.
if ! getent passwd "$(id -u)" >/dev/null; then
  mkdir -p /tmp/moose-terminal
  cp /etc/passwd /tmp/moose-terminal/passwd
  cp /etc/group /tmp/moose-terminal/group
  echo "moose:x:$(id -u):$(id -g):moose:$HOME:/bin/bash" >> /tmp/moose-terminal/passwd
  getent group "$(id -g)" >/dev/null || echo "moose:x:$(id -g):" >> /tmp/moose-terminal/group
  export LD_PRELOAD=libnss_wrapper.so NSS_WRAPPER_PASSWD=/tmp/moose-terminal/passwd NSS_WRAPPER_GROUP=/tmp/moose-terminal/group
fi

# A CLI image adds its own steps here (Claude Code installs its pinned version).
# A failed step is logged and the page still starts, so the container log shows
# the error, and the user can still open a plain shell from the page.
for step in /opt/moose-terminal/start.d/*.sh; do
  [ -e "$step" ] || continue
  echo "start step: $step"
  bash "$step" || echo "warning: start step $step failed (exit $?)" >&2
done

# The app image may ship /opt/moose-terminal/app.yml declaring its auth and
# launch commands. The page server has no YAML parser, so this turns it into
# JSON it can read. No file means no declaration: the page then shows no auth
# or launch sections.
if [ -f /opt/moose-terminal/app.yml ]; then
  mkdir -p /tmp/moose-terminal
  if ! python3 /opt/moose-terminal/load-declaration.py /opt/moose-terminal/app.yml > /tmp/moose-terminal/app.json; then
    echo "warning: app.yml did not parse; the page shows no auth or launch options" >&2
    rm -f /tmp/moose-terminal/app.json
  fi
fi

exec node /opt/moose-terminal/server.js
