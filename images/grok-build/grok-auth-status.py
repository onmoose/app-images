#!/usr/bin/env python3
"""Report Grok Build's login state for the landing page.

The base reads the authMethod field from the JSON this prints, and exit 0 means
logged in. Grok's OAuth login (a grok.com or x.com account) lands in
~/.grok/auth.json. An API key is the XAI_API_KEY environment variable; the
config-file fallback (model.api_key) is not checked, since the environment
variable is the documented headless path. Only the method is read, never the
tokens.
"""
import json
import os
import sys

path = os.path.join(os.environ.get("HOME", "/tmp"), ".grok", "auth.json")
try:
    with open(path, encoding="utf-8") as f:
        auth = json.load(f)
    logged_in = bool(auth)
except (OSError, ValueError):
    logged_in = False

if logged_in:
    print(json.dumps({"authMethod": "grok"}))
elif os.environ.get("XAI_API_KEY"):
    print(json.dumps({"authMethod": "api_key"}))
else:
    sys.exit(1)
