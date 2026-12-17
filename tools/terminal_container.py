"""The part of the terminal-app checks that runs INSIDE the probe container.

tools/terminal_checks.py sends this file to `python3 -c` with `docker exec`, and passes one
JSON request as the only argument. The answer is one JSON object on stdout. Nothing here is
copied into an image: the image under test stays exactly as it is built.

Every command runs with the environment of the page server (node server.js), not the
environment of `docker exec`. The server's environment is what the app's own commands see:
the PATH of the image, the nss_wrapper variables of start.sh for a uid with no passwd line,
XDG_RUNTIME_DIR. A check that used the bare exec environment could pass where the page fails.

Requests:
  {"op": "env"}                          the server's MOOSE_TERMINAL_COMMAND, and whether it runs
  {"op": "which", "names": [...]}        {name: path or null}, found with the server's PATH
  {"op": "exists", "paths": [...]}       {path: true or false}
  {"op": "cli"}                          the CLI behind MOOSE_TERMINAL_COMMAND (see below)
  {"op": "run", "argv": [...], "timeout": 10}   run a command, answer rc, out, err, seconds
  {"op": "tree", "pid": 123}             that process and its children: pid, ppid, comm, cmd
  {"op": "attach", "session": "m...", "folder": "projects/x", "words": [...], "mode": "exit"|"detach", "shells": [...]}
                                         attach.js in a pty, like a ttyd tab. "exit" kills the CLI (words) and answers
                                         what attach.js wrote and whether the session is gone. "detach" presses Ctrl+B d.
"""
import fcntl
import json
import os
import pty
import re
import select
import shutil
import signal
import struct
import subprocess
import sys
import termios
import time

SERVER = "/opt/moose-terminal/server.js"


def server_env():
    """The environment of the running page server, or None when it is not running."""
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        try:
            with open(f"/proc/{entry}/cmdline", "rb") as f:
                argv = f.read().split(b"\0")
            if SERVER.encode() in argv:
                with open(f"/proc/{entry}/environ", "rb") as f:
                    pairs = [p.split(b"=", 1) for p in f.read().split(b"\0") if b"=" in p]
                return {k.decode(): v.decode() for k, v in pairs}
        except OSError:
            continue
    return None


def which(name, env):
    return shutil.which(name, path=env.get("PATH", "/usr/bin:/bin"))


def cli(env):
    """The app's own CLI. MOOSE_TERMINAL_COMMAND can name one of our wrapper scripts
    (codex-session). A wrapper hands over with `exec <cli> ...`, and that word is the CLI.
    """
    command = env.get("MOOSE_TERMINAL_COMMAND", "").split()
    if not command:
        return {"command": None}
    path = which(command[0], env)
    out = {"command": command[0], "command_path": path, "cli": command[0], "cli_path": path, "wrapper": False}
    if not path:
        return out
    try:
        with open(path, "rb") as f:
            head = f.read(4096)
    except OSError:
        return out
    # A shell script starts with #!. A real binary or a node script is the CLI itself.
    if head.startswith(b"#!") and re.match(rb"#!.*\b(ba)?sh\b", head.split(b"\n", 1)[0]):
        out["wrapper"] = True
        text = head.decode("utf-8", "replace")
        found = re.findall(r"^\s*exec\s+([A-Za-z0-9_./-]+)", text, re.M)
        out["cli"] = found[-1] if found else None
        out["cli_path"] = which(found[-1], env) if found else None
    return out


def run(argv, timeout, env):
    start = time.time()
    try:
        r = subprocess.run(argv, env=env, capture_output=True, text=True, timeout=timeout,
                           stdin=subprocess.DEVNULL, errors="replace")
        return {"rc": r.returncode, "out": r.stdout, "err": r.stderr, "seconds": round(time.time() - start, 1)}
    except subprocess.TimeoutExpired:
        return {"rc": None, "timeout": True, "seconds": round(time.time() - start, 1)}
    except OSError as e:
        return {"rc": None, "missing": True, "error": str(e), "seconds": 0}


def tree(pid):
    kids = {}
    info = {}
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        try:
            with open(f"/proc/{entry}/stat") as f:
                stat = f.read()
            # The name sits in brackets and can hold spaces: the fields start after the last ")".
            comm = stat[stat.index("(") + 1:stat.rindex(")")]
            ppid = int(stat[stat.rindex(")") + 2:].split()[1])
            with open(f"/proc/{entry}/cmdline", "rb") as f:
                cmd = f.read().replace(b"\0", b" ").decode("utf-8", "replace").strip()
        except (OSError, ValueError):
            continue
        info[int(entry)] = {"pid": int(entry), "ppid": ppid, "comm": comm, "cmd": cmd}
        kids.setdefault(ppid, []).append(int(entry))
    out, queue = [], [pid]
    while queue:
        p = queue.pop(0)
        if p in info:
            out.append(info[p])
        queue.extend(kids.get(p, []))
    return out


def pane_pid(session, env):
    r = run(["tmux", "-f", "/opt/moose-terminal/tmux.conf", "list-sessions", "-F", "#{session_name} #{pane_pid}"], 10, env)
    for line in (r.get("out") or "").splitlines():
        name, _, pid = line.partition(" ")
        if name == session:
            return int(pid)
    return None


def attach(req, env):
    """Run attach.js in a pty, the way ttyd does for a tab, and see how it ends.

    mode "exit": wait for the CLI to run in the session, kill it (a crash), and read what
    attach.js writes until it exits. mode "detach": press Ctrl+B d and read the same.
    """
    session, words, shells = req["session"], req["words"], set(req["shells"])
    argv = ["node", "/opt/moose-terminal/attach.js", req["folder"], session]
    pid, fd = pty.fork()
    if pid == 0:
        fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 80, 0, 0))
        os.execvpe(argv[0], argv, dict(env, TERM="xterm-256color"))
    out = b""

    def pump(seconds):
        nonlocal out
        end = time.time() + seconds
        while time.time() < end:
            if select.select([fd], [], [], 0.1)[0]:
                try:
                    chunk = os.read(fd, 65536)
                except OSError:
                    return
                if not chunk:
                    return
                out += chunk

    def alive():
        p = pane_pid(session, env)
        procs = tree(p) if p else []
        return [q for q in procs if q["comm"] not in shells and any(w in q["cmd"] for w in words)]

    killed = []
    start = time.time()
    # The CLI needs time to start (and attach.js to attach) before it is ended or detached.
    while time.time() - start < 15 and not (alive() if req["mode"] == "exit" else pane_pid(session, env)):
        pump(0.3)
    pump(1)
    if req["mode"] == "exit":
        for q in alive():
            killed.append(q["cmd"][:60])
            os.kill(q["pid"], signal.SIGKILL)
    else:
        os.write(fd, b"\x02d")
    # attach.js exits when tmux does.
    exited = None
    end = time.time() + 10
    while time.time() < end and exited is None:
        pump(0.3)
        done, status = os.waitpid(pid, os.WNOHANG)
        if done:
            exited = status
    if exited is None:
        os.kill(pid, signal.SIGKILL)
        os.waitpid(pid, 0)
    pump(0.2)
    gone = pane_pid(session, env) is None
    return {"killed": killed, "exited": exited is not None, "gone": gone, "out": out.decode("utf-8", "replace")}


def main():
    req = json.loads(sys.argv[1])
    env = server_env()
    if env is None:
        print(json.dumps({"error": "the page server is not running"}))
        return
    op = req["op"]
    if op == "env":
        out = {"command": env.get("MOOSE_TERMINAL_COMMAND", ""), "home": env.get("HOME", "")}
    elif op == "which":
        out = {n: which(n, env) for n in req["names"]}
    elif op == "exists":
        out = {p: os.path.exists(p) for p in req["paths"]}
    elif op == "cli":
        out = cli(env)
    elif op == "run":
        out = run(req["argv"], req.get("timeout", 10), env)
    elif op == "tree":
        out = tree(req["pid"])
    elif op == "attach":
        out = attach(req, env)
    else:
        out = {"error": f"unknown op {op}"}
    print(json.dumps(out))


main()
