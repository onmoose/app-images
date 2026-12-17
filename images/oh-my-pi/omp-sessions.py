#!/usr/bin/env python3
"""List oh-my-pi's saved sessions for the landing page, as JSON the base reads.

oh-my-pi stores each session as a JSONL file under
~/.omp/agent/sessions/<folder>/<timestamp>_<session-id>.jsonl, with one folder
per working directory (its name comes from the path, in more than one form, so
this script never reads it and matches the header's cwd instead). Line 1 is a title record
({"type": "title", "title": "..."}: the title is empty until oh-my-pi names the
session). Line 2 is the session header with the id, cwd and timestamp. This walks
that tree, keeps the sessions whose header names the project folder
(MOOSE_PROJECT_DIR) as their cwd, and prints [{id, name, started}]. `id` is the
UUID that `omp --resume <id>` resumes. `name` is the title when there is one,
else the first user message (stored as a list of text blocks). A session with no
user message is skipped.

The shape is the one images/pi/pi-sessions.py reads (oh-my-pi forked from Pi),
plus the title record. It is a copy on purpose: the two images ship separately.
"""
import datetime
import json
import os
import sys

home = os.environ.get("HOME", "/tmp")
root = os.path.join(home, ".omp", "agent", "sessions")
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


def text_of(content):
    """The text of a message. oh-my-pi stores a user message as a list of
    blocks ([{"type": "text", "text": ...}]); older files hold a plain string."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text" and isinstance(block.get("text"), str):
                parts.append(block["text"])
        return " ".join(parts)
    return ""


def read_messages(f):
    """Read the lines after the header until the first user message with text.
    Returns (has_user_message, name). Lines can be very large, so the file is read
    line by line and not as a fixed-size head."""
    has_message = False
    for line in f:
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if not isinstance(obj, dict) or obj.get("type") != "message":
            continue
        msg = obj.get("message")
        if not isinstance(msg, dict):
            continue
        # Only a message the person typed counts. A user message that oh-my-pi
        # added itself (attribution is not "user") and an assistant message do
        # not name the session, and alone they do not make it worth listing.
        if msg.get("role") != "user" or msg.get("attribution", "user") != "user":
            continue
        has_message = True
        text = " ".join(text_of(msg.get("content")).split())
        if text:
            return True, text[:80]
    return has_message, ""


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
            try:
                # errors="replace": one file with bad bytes must not stop the
                # whole list. The base shows no saved session at all when this
                # script fails.
                with open(path, encoding="utf-8", errors="replace") as f:
                    # Line 1 is the title record. A file that starts at the
                    # header (no title record) is read the same way.
                    saved_title = ""
                    first = None
                    for _ in range(2):
                        try:
                            rec = json.loads(f.readline())
                        except ValueError:
                            rec = None
                        if isinstance(rec, dict) and rec.get("type") == "title":
                            t = rec.get("title")
                            saved_title = " ".join(t.split())[:80] if isinstance(t, str) else ""
                        elif isinstance(rec, dict) and rec.get("type") == "session":
                            first = rec
                            break
                    if first is None:
                        continue
                    has_message, title = read_messages(f)
                    title = saved_title or title
            except OSError:
                continue
            # A file with no user message is hidden, as Grok's untitled sessions
            # are. A session that is running still shows, because the base
            # lists it from tmux.
            if not has_message:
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
                "name": title or "Session",
                "started": started,
            })

sessions.sort(key=lambda s: s["started"], reverse=True)
print(json.dumps(sessions))
