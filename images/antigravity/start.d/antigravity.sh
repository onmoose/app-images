#!/bin/bash
# Install the Antigravity CLI build this image pins (ANTIGRAVITY_VERSION) into
# the persisted home, when the home holds another build or none. So a new image
# with a new pin updates the CLI, and an older image puts the older one back.
# The image itself never holds Google's binary: the box downloads the exact
# build from Google and checks the sha256 the release publishes, which pin.py
# recorded at build time.
#
# Asking the binary its own version, rather than reading a marker file, is what
# keeps the pin across Antigravity's self-update. On 1.5.29 the background
# updater runs and AGY_CLI_DISABLE_AUTO_UPDATE does not stop it, so a build can
# move during a session. The next start sees the wrong version and puts the
# pinned one back.
set -euo pipefail

want="$ANTIGRAVITY_VERSION"
bin="$HOME/.local/bin/agy"
sum=/opt/moose-terminal/antigravity.sha256
url="https://github.com/google-antigravity/antigravity-cli/releases/download/${want}/agy_cli_linux_x64.tar.gz"

installed() { [ -x "$bin" ] && "$bin" --version 2>/dev/null | head -1 | awk '{print $1}' || true; }

if [ "$(installed)" = "$want" ]; then
  echo "Antigravity CLI $want is installed, as pinned"
  exit 0
fi

echo "Installing Antigravity CLI $want"
# Stage inside HOME, not /tmp. moose mounts /tmp as a tmpfs, so a 118 MB
# download next to its 324 MB binary would sit in RAM, on a box that may hold 1 GB.
cache="$HOME/.cache/antigravity"
mkdir -p "$cache"
staging=$(mktemp -d "$cache/install.XXXXXX")
trap 'rm -rf "$staging"' EXIT

curl -fsSL --retry 3 "$url" -o "$staging/cli.tar.gz"
got=$(sha256sum "$staging/cli.tar.gz" | cut -d' ' -f1)
want_sum=$(head -1 "$sum")
if [ -z "$want_sum" ]; then
  echo "error: $sum is empty; the image was built without a checksum" >&2
  exit 1
fi
if [ "$got" != "$want_sum" ]; then
  echo "error: the download checksum is $got, not $want_sum" >&2
  exit 1
fi

tar -xzf "$staging/cli.tar.gz" -C "$staging" antigravity
chmod 0755 "$staging/antigravity"
# Same filesystem as the cache, so this is a rename and not a second copy.
mv -f "$staging/antigravity" "$bin"

got=$(installed)
if [ "$got" != "$want" ]; then
  echo "error: the install left Antigravity ${got:-missing}, not $want" >&2
  exit 1
fi
echo "Antigravity CLI $want is installed, as pinned"
