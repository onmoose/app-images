#!/bin/sh
# Starts the three processes of the app: Harbor's job server and its web UI, both on
# loopback, and proxy.py on port 8080. If one of them exits, the script ends and
# moose starts the whole container again.
set -eu

# The server and the viewer both need the key. The server will not start without
# one on a non-local bind, and the viewer sends it as its bearer token.
: "${HARBOR_API_KEY:?HARBOR_API_KEY is not set}"
mkdir -p "$HOME/.cache" "$HARBOR_DATA_DIR"

harbor serve --host 127.0.0.1 --port 8390 --data-dir "$HARBOR_DATA_DIR" &
SERVER=$!

python - <<'PY'
import socket, time
for _ in range(120):
    try:
        socket.create_connection(("127.0.0.1", 8390), 1).close()
        raise SystemExit(0)
    except OSError:
        time.sleep(1)
raise SystemExit("the job server did not start")
PY

# --no-build: the UI is already built into the image. --port is one port, not
# upstream's range, so the proxy always knows where the viewer is.
harbor view --server http://127.0.0.1:8390 --host 127.0.0.1 --port 8391 --no-build &
VIEWER=$!

python /opt/harbor/proxy.py &
PROXY=$!

trap 'kill -TERM $SERVER $VIEWER $PROXY 2>/dev/null; wait' TERM INT

# Print one line when the whole chain works: proxy, then viewer, then server. The build probe and the
# logs both read it.
python - <<'PY' &
import time, urllib.request
for _ in range(120):
    try:
        with urllib.request.urlopen("http://127.0.0.1:8080/api/jobs", timeout=5) as r:
            if r.status == 200:
                print("the viewer reaches the job server", flush=True)
                break
    except Exception:
        time.sleep(1)
PY

# `wait -n` is not in plain sh, so poll the three process ids.
while kill -0 $SERVER 2>/dev/null && kill -0 $VIEWER 2>/dev/null && kill -0 $PROXY 2>/dev/null; do
  sleep 2
done
echo "harbor: a process exited, stopping the container" >&2
kill -TERM $SERVER $VIEWER $PROXY 2>/dev/null || true
wait
exit 1
