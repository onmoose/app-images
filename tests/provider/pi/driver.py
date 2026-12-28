"""Speaks to Pi for tools/provider_check.py. It runs inside the container.

The names, their order and the default come from Pi's own screen. `pi --list-models` sorts by name and
has no default, so it does not show what a user sees. The driver opens Pi in tmux, as the terminal page
does, and types /model. Each row of that list is a model:

    -> v Medium [Antler]
         acme-1 [acme]

The row with the check mark is the model of the new session, which is the default. A prompt goes through
`pi -p`. Both start the `pi` on PATH, the one a session gets.
"""
import json
import re
import subprocess
import sys
import time
import urllib.request

FOLDER = "/moose/projects"
TMUX = ["tmux", "-L", "provider-check"]
ROW = re.compile(r"^(?:→ )?\s*(✓ )?(\S.*?) \[([^\]]+)\](?: · default)?$")


def tmux(*args):
    return subprocess.run([*TMUX, *args], capture_output=True, text=True, timeout=10).stdout


def screen(until, seconds=20):
    """The screen, once it holds one of the texts in `until`."""
    end = time.time() + seconds
    while time.time() < end:
        text = tmux("capture-pane", "-p", "-t", "pi")
        if any(t in text for t in until):
            return text
        time.sleep(0.3)
    raise RuntimeError(f"none of {until} on the screen: {' '.join(text.split())[-300:]}")


def list_models():
    # The page answers after the start steps, and only then can a user open a session. Before that this
    # raises, and the check asks again.
    urllib.request.urlopen("http://127.0.0.1:7681/", timeout=5).close()
    tmux("kill-server")
    # High enough for every row: the list shows ten at a time.
    tmux("new-session", "-d", "-s", "pi", "-x", "160", "-y", "50", "-c", FOLDER, "pi --no-session")
    try:
        screen(["(auto)"])  # the footer, which is drawn last
        tmux("send-keys", "-t", "pi", "-l", "/model")
        time.sleep(0.5)
        tmux("send-keys", "-t", "pi", "Enter")
        # The rows can move once the catalogs are refreshed, so wait for the end of that.
        text = screen(["Model catalogs refreshed", "showing cached models", "No matching models", "Could not refresh"])
        rows = [ROW.match(line.strip()) for line in text.splitlines()]
        rows = [(bool(m[1]), {"provider": m[3], "model": m[2]}) for m in rows if m]
        if not rows and "No matching models" not in text:
            raise RuntimeError(f"no model row on the screen: {' '.join(text.split())[-300:]}")
        return {"models": [m for _, m in rows], "default": next((m for on, m in rows if on), None)}
    finally:
        tmux("kill-server")


def prompt(text):
    r = subprocess.run(["pi", "-p", text], cwd=FOLDER, capture_output=True, text=True, timeout=40, stdin=subprocess.DEVNULL)
    if r.returncode:
        return {"error": f"pi -p exited {r.returncode}: {r.stderr.strip()[-300:]}"}
    return {"text": r.stdout}


request = json.loads(sys.argv[1])
try:
    answer = list_models() if request["op"] == "list" else prompt(request["text"])
except Exception as e:
    answer = {"error": f"{type(e).__name__}: {e}"}
print(json.dumps(answer))
