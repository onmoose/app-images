#!/usr/bin/env python3
"""Tell the landing page which conversation a Claude Code session is on.

Claude Code runs this when a conversation starts, also after /clear and /resume
(managed-settings.json). Claude Code holds no transcript open, so without this
the page would keep the conversation the session started with.

It prints nothing: Claude Code adds a SessionStart hook's output to the
conversation.
"""
import json
import os
import re
import subprocess
import sys

pane = os.environ.get("TMUX_PANE")
try:
    session_id = str(json.load(sys.stdin).get("session_id", ""))
except (ValueError, AttributeError):
    sys.exit(0)
if pane and re.fullmatch(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", session_id):
    subprocess.run(["tmux", "set-option", "-t", pane, "@moose_conversation", session_id], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
