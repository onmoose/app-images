"""Speaks to oh-my-pi for tools/provider_check.py. It runs inside the container.

The names, their order and the default come from oh-my-pi's own screen. `omp models` sorts by name and
has no default, so it does not show what a user sees. The driver opens omp in tmux, as the terminal page
does, leaves the setup wizard of a first start with Ctrl+C, and types /model. The right side of that
list has one `<provider>/<model>` per row. The status line names the model of the new session, which is
the default. A prompt goes through `omp -p`. Both start the `omp` on PATH, the one a session gets.
"""
import json
import re
import subprocess
import sys
import time
import urllib.request

FOLDER = "/moose/projects"
TMUX = ["tmux", "-L", "provider-check"]
ROW = re.compile(r"^[❯\s]*([^\s/]+)/(\S.*?)(?:\s{2,}.*)?$")
STATUS = re.compile(r"π > \S+ (.+?) > ")


def tmux(*args):
    return subprocess.run([*TMUX, *args], capture_output=True, text=True, timeout=10).stdout


def screen(until, seconds=20):
    """The screen, once it holds one of the texts in `until`."""
    end = time.time() + seconds
    while time.time() < end:
        text = tmux("capture-pane", "-p", "-t", "omp")
        if any(t in text for t in until):
            return text
        time.sleep(0.3)
    raise RuntimeError(f"none of {until} on the screen: {' '.join(text.split())[-300:]}")


def list_models():
    # The page answers after the start steps, and only then can a user open a session. Before that this
    # raises, and the check asks again.
    urllib.request.urlopen("http://127.0.0.1:7681/", timeout=5).close()
    tmux("kill-server")
    tmux("new-session", "-d", "-s", "omp", "-x", "180", "-y", "60", "-c", FOLDER, "omp --no-session")
    try:
        text = screen(["Setup step", "π > "])
        if "Setup step" in text:
            tmux("send-keys", "-t", "omp", "C-c")
            text = screen(["π > "])
        time.sleep(1)
        status = STATUS.search(screen(["π > "]))
        tmux("send-keys", "-t", "omp", "-l", "/model")
        time.sleep(0.5)
        tmux("send-keys", "-t", "omp", "Enter")
        text = screen(["All available models"])
        time.sleep(1)
        text = screen(["All available models"])
        models = []
        for line in text.splitlines():
            # │ providers │ models │: the line between the two is what tells a model row.
            cells = line.split("│")
            row = ROW.match(cells[2].rstrip(" █")) if len(cells) > 2 else None
            if row and "Kind:" not in line:
                models.append({"provider": row[1], "model": row[2]})
        if not models:
            raise RuntimeError(f"no model row on the screen: {' '.join(text.split())[-300:]}")
        # The status line has the model's name. Antler's name holds the provider too.
        name = status and status[1]
        default = next((m for m in models if name in (m["model"], f"{m['provider']} {m['model']}")), None)
        return {"models": models, "default": default or (name and {"status line": name})}
    finally:
        tmux("kill-server")


def prompt(text):
    r = subprocess.run(["omp", "-p", text], cwd=FOLDER, capture_output=True, text=True, timeout=40, stdin=subprocess.DEVNULL)
    if r.returncode:
        return {"error": f"omp -p exited {r.returncode}: {r.stderr.strip()[-300:]}"}
    return {"text": r.stdout}


request = json.loads(sys.argv[1])
try:
    answer = list_models() if request["op"] == "list" else prompt(request["text"])
except Exception as e:
    answer = {"error": f"{type(e).__name__}: {e}"}
print(json.dumps(answer))
