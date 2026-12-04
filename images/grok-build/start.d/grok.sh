#!/bin/bash
# Confirm the baked Grok binary runs in this image. The probe waits for the line
# this prints, so a pass means the CLI itself starts, not just the project page.
# A missing or broken binary makes `grok --version` fail, and the line never
# prints, so the probe fails.
set -euo pipefail

grok --version >/dev/null
echo "grok is installed"
