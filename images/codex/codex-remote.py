#!/usr/bin/env python3
"""Get Codex ready for remote control and print the pairing code as JSON.

The page runs this before it starts a remote session (app.yml, `prepare`). It
starts Codex's background service with remote control on, then asks for a
pairing code. It prints {"code": ..., "message": ...} and exits 0, or
{"error": ...} and exits 1.
"""
import json
import re
import subprocess
import sys


def run(*args):
    try:
        r = subprocess.run(["codex", "remote-control", *args], capture_output=True, text=True, timeout=150)
    except subprocess.TimeoutExpired:
        fail("Codex took too long to start remote control.")
    if r.returncode != 0:
        errors = [line for line in (r.stderr + r.stdout).splitlines() if line.startswith("Error")]
        fail(errors[-1] if errors else "Codex could not start remote control.")
    return r.stdout + r.stderr


def fail(message):
    print(json.dumps({"error": message}))
    sys.exit(1)


run("start")
out = run("pair")
code = re.search(r"Pairing code:\s*([A-Z0-9-]+)", out)
if not code:
    fail("Codex printed no pairing code.")
print(json.dumps({"code": code.group(1), "message": "Enter this code on your other device. If it is already paired, you can ignore it."}))
