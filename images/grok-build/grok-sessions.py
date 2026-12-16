#!/usr/bin/env python3
"""List Grok Build's saved sessions for the landing page, as JSON the base reads.

Grok stores each session as a directory under
~/.grok/sessions/<encoded-cwd>/<session-id>/, with a summary.json inside that
holds the session id, working directory, title and timestamps. This walks that
tree, keeps the sessions whose summary names the project folder (from
MOOSE_PROJECT_DIR) as their cwd, and prints [{id, name, started}]. `id` is the
session id that `grok --resume <id>` takes, `name` the generated title, and
`started` the creation time in epoch milliseconds.

A session that never got a title is skipped. Grok writes a session directory as
soon as it starts (we start it with --session-id), before any message is sent,
and it only titles a session once it has answered. Grok's own /resume picker
hides the untitled ones, so this does too. The message counts in summary.json
do not tell them apart: a session with no message still has num_chat_messages
2 (the system prompt), and a session whose message got no answer has
num_messages above 0 but no title. A session that is running still shows on
the page, because the base lists it from tmux.
"""
import datetime
import json
import os
import sys

home = os.environ.get("HOME", "/tmp")
root = os.path.join(home, ".grok", "sessions")
project = os.environ.get("MOOSE_PROJECT_DIR", "")


def realpath(p):
    try:
        return os.path.realpath(p)
    except OSError:
        return p


want = realpath(project) if project else ""


def to_epoch(ts):
    """Grok's timestamps can be an ISO string or a number of seconds."""
    if isinstance(ts, (int, float)):
        if ts > 1e12:  # already milliseconds
            return int(ts)
        return int(ts * 1000)
    if isinstance(ts, str):
        try:
            if ts.endswith("Z"):
                ts = ts[:-1] + "+00:00"
            return int(datetime.datetime.fromisoformat(ts).timestamp() * 1000)
        except ValueError:
            return 0
    return 0


def pick(d, *keys):
    for k in keys:
        v = d.get(k)
        if v:
            return v
    return None


sessions = []
if os.path.isdir(root):
    for group in os.listdir(root):
        gdir = os.path.join(root, group)
        if not os.path.isdir(gdir):
            continue
        for sid in os.listdir(gdir):
            summary = os.path.join(gdir, sid, "summary.json")
            if not os.path.isfile(summary):
                continue
            try:
                with open(summary, encoding="utf-8") as f:
                    data = json.load(f)
            except (OSError, ValueError):
                continue
            info = data.get("info") or {}
            cwd = pick(info, "cwd", "working_directory", "directory", "path")
            if want and realpath(str(cwd or "")) != want:
                continue
            session_id = pick(info, "id", "session_id", "sessionId") or sid
            title = pick(data, "generated_title", "title", "session_summary")
            if not title:
                continue
            started = to_epoch(pick(data, "created_at", "updated_at"))
            if not started:
                try:
                    started = int(os.path.getmtime(summary) * 1000)
                except OSError:
                    started = 0
            sessions.append({
                "id": str(session_id),
                "name": " ".join(str(title).split())[:80],
                "started": started,
            })

sessions.sort(key=lambda s: s["started"], reverse=True)
print(json.dumps(sessions))
