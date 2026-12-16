#!/usr/bin/env python3
"""Report Antigravity's login state for the landing page.

The base reads the authMethod field from the JSON this prints, and exit 0 means
logged in. `agy login --status` already exits 0 when signed in and 1 when not,
but it prints plain text, so this only turns its exit code into the JSON the
base expects. It does not read Antigravity's credential files (where they live
is Google's call and can change); it asks the CLI itself.

The method is always "google": the CLI does not say how the user signed in
(Google account or enterprise SSO), and the page only needs to know that there
is a login.
"""
import json
import subprocess
import sys

try:
    r = subprocess.run(["agy", "login", "--status"], capture_output=True, timeout=8)
except (OSError, subprocess.TimeoutExpired):
    # No binary yet (the start step is still installing it), or no answer in
    # time. The page then shows "Not logged in", which is the safe state.
    sys.exit(1)

if r.returncode != 0:
    sys.exit(1)
print(json.dumps({"authMethod": "google"}))
