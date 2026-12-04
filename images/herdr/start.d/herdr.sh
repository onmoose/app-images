#!/bin/bash
# Seed Herdr's config on first start, so a box never phones herdr.dev and the
# two tmux prefixes do not clash.
#
# Herdr checks https://herdr.dev/latest.json for updates at start. The catalog
# release pins the version, so those checks are off. The base's tmux uses
# ctrl+b as its prefix, and Herdr's own prefix is also ctrl+b. Herdr reads its
# prefix from [keys] prefix, so the seeded config moves Herdr to ctrl+a and
# leaves the base image untouched.
set -euo pipefail

cfg="$HOME/.config/herdr/config.toml"
if [ ! -f "$cfg" ]; then
  mkdir -p "$(dirname "$cfg")"
  cat > "$cfg" <<'EOF'
[update]
version_check = false
manifest_check = false

[keys]
prefix = "ctrl+a"
EOF
fi

# Confirm the baked binary runs in this image. The probe waits for the line this
# prints, so a pass means the CLI itself starts, not just the project page.
herdr --version >/dev/null
echo "herdr is installed"
