#!/usr/bin/env python3
"""Answer Claude Code's first-run questions in ~/.claude.json.

A remote session runs with no terminal open. A question on its screen then goes
unseen, and the session never shows up on the user's other devices.

With no argument this skips the welcome screens (the color style and the note
that Claude can make mistakes). start.d/claude-code.sh runs it at every start.

With `trust` it also records that the current folder is trusted. A trusted
folder's own settings and hooks can run commands without asking, so this runs
only when the user starts a remote session in a project they added
(app.yml, `prepare`).

These keys are not a documented interface. If Claude Code changes them, it asks
its questions again and nothing else breaks.
"""
import json
import os
import sys

path = os.path.join(os.environ.get("HOME", "/tmp"), ".claude.json")
try:
    with open(path, encoding="utf-8") as f:
        config = json.load(f)
except FileNotFoundError:
    config = {}
except (OSError, ValueError) as e:
    # Leave a file we cannot read alone: it also holds the user's login.
    print(json.dumps({"error": f"Could not read {path}: {e}"}))
    sys.exit(1)

before = json.dumps(config, sort_keys=True)
config["hasCompletedOnboarding"] = True
if sys.argv[1:] == ["trust"]:
    config.setdefault("projects", {}).setdefault(os.getcwd(), {})["hasTrustDialogAccepted"] = True

if json.dumps(config, sort_keys=True) != before:
    tmp = f"{path}.{os.getpid()}.tmp"
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
        json.dump(config, f, indent=2)
    os.replace(tmp, path)
print("{}")
