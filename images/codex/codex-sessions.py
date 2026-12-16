#!/usr/bin/env python3
"""List Codex's saved threads for the landing page, as JSON the base reads.

Codex stores each thread (it calls it a rollout) as a JSONL file under
~/.codex/sessions/YYYY/MM/DD/rollout-<time>-<thread-id>.jsonl. This walks that
tree, keeps the files whose first line records the project folder (from
MOOSE_PROJECT_DIR) as their cwd, and prints [{id, name, started, file}]. `id` is the
thread id that `codex resume <id>` takes, `name` the first user message, and
`started` the start time in epoch milliseconds.
"""
import datetime
import json
import os
import sys

home = os.environ.get("HOME", "/tmp")
root = os.path.join(home, ".codex", "sessions")
project = os.environ.get("MOOSE_PROJECT_DIR", "")


def realpath(p):
    try:
        return os.path.realpath(p)
    except OSError:
        return p


want = realpath(project) if project else ""


def first_user_message(lines):
    """The first user message in the transcript, as the conversation's name."""
    for line in lines:
        if not line:
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if obj.get("type") == "event_msg":
            payload = obj.get("payload") or {}
            msg = None
            if payload.get("type") == "user_message":
                msg = payload.get("message")
            # Newer Codex writes the message as a completed "UserMessage" item.
            item = payload.get("item") or {}
            if payload.get("type") == "item_completed" and item.get("type") == "UserMessage":
                msg = " ".join(p.get("text", "") for p in item.get("content") or [] if p.get("type") == "text")
            if isinstance(msg, str) and msg.strip():
                return " ".join(msg.split())[:80]
    return ""


def epoch_ms(ts):
    """Codex writes an ISO 8601 time, like 2025-05-07T17:24:21.000Z."""
    try:
        if ts.endswith("Z"):
            ts = ts[:-1] + "+00:00"
        return int(datetime.datetime.fromisoformat(ts).timestamp() * 1000)
    except (ValueError, AttributeError):
        return 0


def is_date_dir(name, width):
    return len(name) == width and name.isdigit()


sessions = []
if os.path.isdir(root):
    for year in os.listdir(root):
        if not is_date_dir(year, 4):
            continue
        ydir = os.path.join(root, year)
        for month in os.listdir(ydir):
            if not is_date_dir(month, 2):
                continue
            mdir = os.path.join(ydir, month)
            for day in os.listdir(mdir):
                if not is_date_dir(day, 2):
                    continue
                ddir = os.path.join(mdir, day)
                for name in os.listdir(ddir):
                    if not (name.startswith("rollout-") and name.endswith(".jsonl")):
                        continue
                    path = os.path.join(ddir, name)
                    # The session_meta is the first line. The first user message
                    # comes after Codex's instructions and tool list, which run
                    # past 64 KB, so the head read here is 1 MB.
                    try:
                        with open(path, encoding="utf-8") as f:
                            header = f.readline()
                            try:
                                first = json.loads(header)
                            except ValueError:
                                continue
                            if first.get("type") != "session_meta":
                                continue
                            payload = first.get("payload") or {}
                            if want and realpath(payload.get("cwd") or "") != want:
                                continue
                            head = f.read(1048576)
                    except OSError:
                        continue
                    lines = [l for l in head.splitlines() if l.strip()]
                    thread_id = payload.get("id") or payload.get("session_id")
                    if not isinstance(thread_id, str) or not thread_id:
                        continue
                    sessions.append({
                        "id": thread_id,
                        # The base matches this to the files a running session holds open.
                        "file": os.path.realpath(path),
                        "name": first_user_message(lines) or "Session",
                        # When the thread began. The line's own time is when it was
                        # written, at the first message, which can be much later.
                        "started": epoch_ms(payload.get("timestamp") or first.get("timestamp") or ""),
                    })

sessions.sort(key=lambda s: s["started"], reverse=True)
print(json.dumps(sessions))
