#!/usr/bin/env python3
"""Run an app's login command in a pseudo-terminal and report the login URL and
code it prints, so the landing page can show them.

The page server (Node) cannot allocate a terminal, and a login command only
prints "use this URL instead of opening a browser" when it is attached to one.
So the page server starts this script detached; it runs the command under a pty,
keeps its output, and writes the state to a JSON file the server polls.

Args: the login command as a JSON argv array, then the state file path, then a
code file path. The state file is rewritten on every change:
    {"state": "running"|"waiting"|"verifying"|"done"|"error", "url": str|None,
     "code": str|None, "output": str}
"running" means no URL seen yet; "waiting" means the URL is shown and the user
is finishing the login in the browser; "verifying" means the page handed back an
authorization code and the command is exchanging it.

The code file is how the page hands back an authorization code. When a login
cannot complete through the browser alone (Claude Code's headless flow shows a
code after the user authorizes), the page writes the pasted code to this file,
and this script types it at the login command's prompt.

Some commands print the URL only after a keystroke (Claude Code's headless login
offers "press c to copy"). MOOSE_LOGIN_PROMPT (a regex) and MOOSE_LOGIN_REPLY
(what to type) make this script send the reply once, when the output matches.
That is the escape hatch; the default sends nothing.
"""
import json
import os
import pty
import re
import select
import sys
import time

URL = re.compile(r"https://[^\s\"'<>]+")
CODE = re.compile(r"\b[A-Z0-9]{4,8}(?:-[A-Z0-9]{4,8})+\b")

# A terminal command writes its URL inside escape sequences: OSC 8 wraps it as a
# hyperlink (ESC ] 8 ;; url BEL ... ESC ] 8 ;; BEL) and ANSI CSI colors it. Strip
# both before looking for the URL, so the page shows a clean address.
ANSI = re.compile(r"\x1b\[[0-9;]*[a-zA-Z]")
OSC = re.compile(r"\x1b\][^\x07]*(?:\x07|\x1b\\)")


def clean(text):
    return OSC.sub("", ANSI.sub("", text))


def write(path, state):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f)
    os.replace(tmp, path)


def main():
    argv = json.loads(sys.argv[1])
    path = sys.argv[2]
    code_path = sys.argv[3] if len(sys.argv) > 3 else path + ".code"
    prompt = os.environ.get("MOOSE_LOGIN_PROMPT")
    reply = os.environ.get("MOOSE_LOGIN_REPLY")
    replied = False
    write(path, {"state": "running", "url": None, "code": None, "output": ""})

    pid, fd = pty.fork()
    if pid == 0:
        os.environ["TERM"] = "xterm-256color"
        os.execvp(argv[0], argv)

    buf = ""
    url = code = None
    verifying = False
    deadline = time.time() + 600  # the user needs time to finish in the browser
    while time.time() < deadline:
        # The page writes a pasted authorization code here; hand it to the login
        # command's prompt. Each paste is consumed once, so a rejected code can be
        # followed by another.
        try:
            if os.path.exists(code_path):
                with open(code_path, "r", encoding="utf-8") as f:
                    pasted = f.read().strip()
                if pasted:
                    os.write(fd, (pasted + "\n").encode("utf-8"))
                    verifying = True
                    write(path, {"state": "verifying", "url": url, "code": code, "output": clean(buf)[-2000:]})
                os.remove(code_path)
        except OSError:
            pass

        r, _, _ = select.select([fd], [], [], 1.0)
        if r:
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                chunk = b""
            if not chunk:
                # The login command closed its terminal: it finished. Reap it and
                # report how it ended, so the page stops waiting.
                _, status = os.waitpid(pid, 0)
                state = "done" if (os.WIFEXITED(status) and os.WEXITSTATUS(status) == 0) else "error"
                write(path, {"state": state, "url": url, "code": code, "output": clean(buf)[-2000:]})
                return
            buf += chunk.decode("utf-8", "replace")
            text = clean(buf)
            if url is None:
                m = URL.search(text)
                if m:
                    url = m.group(0).rstrip(".,;)]")
            if code is None:
                m = CODE.search(text)
                if m:
                    code = m.group(0)
            if not replied and prompt and reply and re.search(prompt, text):
                os.write(fd, (reply + "\n").encode("utf-8"))
                replied = True
            state = "verifying" if verifying else ("waiting" if (url or code) else "running")
            write(path, {"state": state, "url": url, "code": code, "output": text[-2000:]})

        wpid, status = os.waitpid(pid, os.WNOHANG)
        if wpid == pid:
            state = "done" if (os.WIFEXITED(status) and os.WEXITSTATUS(status) == 0) else "error"
            write(path, {"state": state, "url": url, "code": code, "output": clean(buf)[-2000:]})
            return

    # Out of time. The state must say the login is over, so the page offers a new one.
    write(path, {"state": "error",
                 "url": url, "code": code, "output": clean(buf)[-2000:]})


if __name__ == "__main__":
    main()
