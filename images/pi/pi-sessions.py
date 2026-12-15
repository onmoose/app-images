#!/usr/bin/env python3
"""List Pi's saved sessions for the landing page, as JSON the base reads.

Pi stores each session as a JSONL file under
~/.pi/agent/sessions/--<path>--/<timestamp>_<session-id>.jsonl, where <path> is
the working directory with slashes and colons replaced by dashes. The first line
is a session header with the id, cwd and timestamp. This walks that tree, keeps
the sessions whose header names the project folder (MOOSE_PROJECT_DIR) as their
cwd, and prints [{id, name, started}]. `id` is the UUID that `pi --session <id>`
resumes.
"""
import datetime
import json
import os
import sys

home = os.environ.get("HOME", "/tmp")
root = os.path.join(home, ".pi", "agent", "sessions")
project = os.environ.get("MOOSE_PROJECT_DIR", "")


def realpath(p):
    try:
        return os.path.realpath(p)
    except OSError:
        return p


want = realpath(project) if project else ""


def to_epoch(ts):
    if isinstance(ts, str):
        try:
            if ts.endswith("Z"):
                ts = ts[:-1] + "+00:00"
            return int(datetime.datetime.fromisoformat(ts).timestamp() * 1000)
        except ValueError:
            return 0
    if isinstance(ts, (int, float)):
        if ts > 1e12:  # already milliseconds
            return int(ts)
        return int(ts * 1000)
    return 0


def first_user_message(lines):
    """The first user message in the transcript, as the conversation's name."""
    for line in lines:
        if not line:
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if obj.get("type") == "message":
            msg = obj.get("message") or {}
            if msg.get("role") == "user":
                content = msg.get("content")
                if isinstance(content, str) and content.strip():
                    return " ".join(content.split())[:80]
    return ""


sessions = []
if os.path.isdir(root):
    for group in os.listdir(root):
        gdir = os.path.join(root, group)
        if not os.path.isdir(gdir):
            continue
        for name in os.listdir(gdir):
            if not name.endswith(".jsonl"):
                continue
            path = os.path.join(gdir, name)
            # The header is the first line; the first user message is near the
            # top, so the head of the file is enough.
            try:
                with open(path, encoding="utf-8") as f:
                    head = f.read(65536)
            except OSError:
                continue
            lines = [l for l in head.splitlines() if l.strip()]
            if not lines:
                continue
            try:
                first = json.loads(lines[0])
            except ValueError:
                continue
            if first.get("type") != "session":
                continue
            cwd = first.get("cwd") or ""
            if want and realpath(str(cwd)) != want:
                continue
            session_id = first.get("id")
            if not isinstance(session_id, str) or not session_id:
                continue
            started = to_epoch(first.get("timestamp"))
            if not started:
                try:
                    started = int(os.path.getmtime(path) * 1000)
                except OSError:
                    started = 0
            sessions.append({
                "id": session_id,
                "name": first_user_message(lines[1:]) or "Session",
                "started": started,
            })

sessions.sort(key=lambda s: s["started"], reverse=True)
print(json.dumps(sessions))
