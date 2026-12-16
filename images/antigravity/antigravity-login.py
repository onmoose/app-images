#!/usr/bin/env python3
"""Run `agy login --no-browser` for the moose-terminal login card.

Why this exists: after the user pastes the authorization code, agy asks one more
question ("Select a plan for <account>: ... Enter plan number (1-N, or q to
cancel):"). It has no flag to pick a plan (`agy login --help` lists only
--no-browser and --status). The base's login.py only knows how to send the code,
so with agy alone the page would stay at "Signing in..." forever.

This wrapper runs agy in its own pseudo-terminal and passes the output and the
input through both ways, so login.py sees the same URL and prompts and can send
the code as usual. It adds one thing: when exactly one plan is offered there is
nothing to choose, so it answers "1" itself. When more than one is offered, the
choice is the user's, so it prints a plain line and exits non-zero. login.py
then shows the page's error state with that line.

It exits with agy's exit code.
"""
import os
import pty
import re
import select
import signal
import sys
import termios
import tty

ANSI = re.compile(r"\x1b\[[0-9;?]*[a-zA-Z]")
OSC = re.compile(r"\x1b\][^\x07]*(?:\x07|\x1b\\)")
PLAN = re.compile(r"Enter plan number \(1-(\d+)")


def main():
    pid, fd = pty.fork()
    if pid == 0:
        os.execvp("agy", ["agy", "login", "--no-browser"])

    # Our own terminal is the one login.py made. Raw mode stops it from echoing
    # the pasted code a second time, because agy's terminal echoes it already.
    saved = None
    if os.isatty(0):
        saved = termios.tcgetattr(0)
        tty.setraw(0)

    seen = ""
    answered = False
    stdin_open = True
    code = None
    try:
        while True:
            r, _, _ = select.select([fd] + ([0] if stdin_open else []), [], [])
            if 0 in r:
                data = os.read(0, 4096)
                if data:
                    os.write(fd, data)
                else:
                    stdin_open = False  # no more input: keep reading agy's output
            if fd in r:
                try:
                    chunk = os.read(fd, 4096)
                except OSError:
                    chunk = b""
                if not chunk:
                    break
                os.write(1, chunk)
                if answered:
                    continue
                seen += chunk.decode("utf-8", "replace")
                m = PLAN.search(OSC.sub("", ANSI.sub("", seen)))
                if m:
                    answered = True
                    if m.group(1) == "1":
                        os.write(fd, b"1\n")
                    else:
                        os.write(1, b"\r\nMore than one plan is offered. Sign in from the terminal: agy login\r\n")
                        code = 1
                        os.kill(pid, signal.SIGTERM)
                        break
    finally:
        if saved is not None:
            termios.tcsetattr(0, termios.TCSADRAIN, saved)

    _, status = os.waitpid(pid, 0)
    if code is not None:
        sys.exit(code)
    sys.exit(os.waitstatus_to_exitcode(status))


if __name__ == "__main__":
    main()
