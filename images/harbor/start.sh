#!/bin/sh
# Starts the two processes of the app: Harbor's web UI in folder mode on loopback, and
# proxy.py on port 8080. If one of them exits, the script ends and moose starts the whole
# container again.
#
# Folder mode, not server mode (`harbor view --server`). In folder mode the page has a real
# launcher: New Job starts `harbor run` as a subprocess of the viewer and writes the job to
# the jobs folder, so no job server (`harbor serve`), no API and no MCP endpoint are
# needed. In server mode the page only shows a prompt for a coding agent that talks to that
# server, and nobody on a moose box can reach it.
set -eu

JOBS=/data/jobs
mkdir -p "$HOME/.cache" "$JOBS"

# --jobs: an empty folder cannot be told apart from a folder of tasks, so say which.
# --no-build: the UI is already built into the image. --port is one port, not upstream's
# range, so the proxy always knows where the viewer is.
harbor view "$JOBS" --jobs --host 127.0.0.1 --port 8391 --no-build &
VIEWER=$!

python /opt/harbor/proxy.py &
PROXY=$!

# A run the launcher started is a child of the viewer, not of this script. When the container
# stops, ask each `harbor run` to stop first: on SIGTERM it deletes its cloud sandboxes (see
# the PR that added this). Then stop the rest. Docker gives the container a few seconds, so
# the wait is short.
stop_runs() {
  for p in /proc/[0-9]*; do
    if grep -qa 'harbor.cli.main' "$p/cmdline" 2>/dev/null; then
      kill -TERM "${p#/proc/}" 2>/dev/null || true
    fi
  done
  i=0
  while [ $i -lt 8 ]; do
    left=0
    for p in /proc/[0-9]*; do
      if grep -qa 'harbor.cli.main' "$p/cmdline" 2>/dev/null; then left=1; fi
    done
    [ $left -eq 0 ] && break
    i=$((i + 1))
    sleep 1
  done
}
trap 'stop_runs; kill -TERM $VIEWER $PROXY 2>/dev/null || true; wait' TERM INT

# Print one line when the chain works: proxy, then viewer in folder mode, with the launcher's
# option list. The build probe and the logs both read it.
python - <<'PY' &
import json, time, urllib.request
def get(path):
    with urllib.request.urlopen("http://127.0.0.1:8080" + path, timeout=5) as r:
        return r.status, r.read()
for _ in range(120):
    try:
        status, body = get("/api/config")
        cfg = json.loads(body)
        if status == 200 and cfg.get("source") == "folder" and get("/api/run/options")[0] == 200:
            print("the viewer serves the launcher", flush=True)
            break
    except Exception:
        time.sleep(1)
PY

# `wait -n` is not in plain sh, so poll the two process ids. The sleep runs in the background and
# the script waits for it, because dash runs a trap only after the foreground command ends: a
# plain `sleep 2` would hold up the SIGTERM trap by up to 2 seconds.
while kill -0 $VIEWER 2>/dev/null && kill -0 $PROXY 2>/dev/null; do
  sleep 2 &
  wait $! || true
done
echo "harbor: a process exited, stopping the container" >&2
stop_runs
kill -TERM $VIEWER $PROXY 2>/dev/null || true
wait
exit 1
