#!/usr/bin/env python3
"""Set up what Codex's background service needs in the home, at every start.

The service runs remote control. Codex installs a copy of itself in the home for
it, and takes its settings from the home, not from our command line.

- The service must be the version this image pins. Codex's own updater is off,
  and a copy of another version is removed, so Codex installs the pinned one
  again when the service next starts. Nothing is running yet at this point.
- Its sandbox must be off, as for every session (see the Dockerfile). A user's
  own sandbox_mode stays.
"""
import json
import os
import shutil
import subprocess

codex_home = os.path.join(os.environ.get("HOME", "/tmp"), ".codex")
daemon = os.path.join(codex_home, "app-server-daemon")
packages = os.path.join(codex_home, "packages", "app-server-daemon")


def write(path, text):
    tmp = path + ".tmp"
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


# "codex-cli 0.177.3"
pinned = subprocess.run(["codex", "--version"], capture_output=True, text=True, check=True).stdout.split()[-1]
current = os.path.join(packages, "current")
if os.path.islink(current) and not os.path.basename(os.readlink(current)).startswith(pinned + "-"):
    shutil.rmtree(packages)
    print(f"removed a background service that was not Codex {pinned}")

os.makedirs(daemon, mode=0o700, exist_ok=True)
settings_path = os.path.join(daemon, "settings.json")
try:
    with open(settings_path, encoding="utf-8") as f:
        settings = json.load(f)
except (OSError, ValueError):
    settings = {}
settings.setdefault("updater", {})["autoUpdateEnabled"] = False
write(settings_path, json.dumps(settings))

config = os.path.join(codex_home, "config.toml")
with open(config, encoding="utf-8") as f:
    text = f.read()
# A top level key has to come before the first [table], so it goes at the top.
top = text.split("\n[")[0] if not text.startswith("[") else ""
if not any(line.strip().startswith("sandbox_mode") for line in top.splitlines()):
    write(config, 'sandbox_mode = "danger-full-access"\n' + text)
