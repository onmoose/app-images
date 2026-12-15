#!/usr/bin/env python3
"""Report Codex's login state for the landing page.

The base reads the authMethod field from the JSON this prints, and exit 0 means
logged in. Codex keeps its login in ~/.codex/auth.json; the image pins
cli_auth_credentials_store to "file", so that file is the store. Its auth_mode
field is "chatgpt" or "api_key", Codex's own names. Only the method is read,
never the tokens.
"""
import json
import os
import sys

path = os.path.join(os.environ.get("HOME", "/tmp"), ".codex", "auth.json")
try:
    with open(path, encoding="utf-8") as f:
        auth = json.load(f)
except (OSError, ValueError):
    sys.exit(1)

mode = auth.get("auth_mode")
if not mode:
    # An older file may not name the mode; infer it from the fields that hold it.
    if auth.get("OPENAI_API_KEY"):
        mode = "api_key"
    elif auth.get("tokens"):
        mode = "chatgpt"
if not mode:
    sys.exit(1)
print(json.dumps({"authMethod": mode}))
