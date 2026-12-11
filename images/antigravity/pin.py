#!/usr/bin/env python3
"""Record the sha256 Google publishes for the linux x64 tarball this build pins.

Reads the GitHub release whose tag is the version, finds the linux x64 asset,
and writes its digest to the path given on the command line. The build fails if
the release or the asset is missing, so a bad pin is caught in CI and never
reaches a box.

Why a build step and not a hand-written hash: the digest belongs to the release,
so the image does not have to maintain it. Why not fetch it at start: a box that
cannot reach the API would skip its own check. Here the value is baked in and
the start step always verifies.
"""
import json
import sys
import urllib.error
import urllib.request

ASSET = "agy_cli_linux_x64.tar.gz"
API = "https://api.github.com/repos/google-antigravity/antigravity-cli/releases/tags/"


def main() -> int:
    if len(sys.argv) != 3:
        print("usage: pin.py <version> <output file>", file=sys.stderr)
        return 2
    version, out = sys.argv[1], sys.argv[2]

    url = API + version
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            release = json.load(r)
    except urllib.error.HTTPError as e:
        print(f"error: {url} answered {e.code}", file=sys.stderr)
        return 1
    except urllib.error.URLError as e:
        print(f"error: cannot reach {url}: {e.reason}", file=sys.stderr)
        return 1

    for asset in release.get("assets", []):
        if asset.get("name") != ASSET:
            continue
        digest = asset.get("digest") or ""
        if not digest.startswith("sha256:"):
            print(f"error: {ASSET} has no sha256 digest in the release metadata", file=sys.stderr)
            return 1
        sha = digest.split(":", 1)[1]
        if len(sha) != 64 or any(c not in "0123456789abcdef" for c in sha):
            print(f"error: digest {digest!r} is not a sha256", file=sys.stderr)
            return 1
        with open(out, "w") as f:
            f.write(sha + "\n")
        print(f"{ASSET} {version} sha256 {sha}")
        return 0

    print(f"error: release {version} carries no {ASSET}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
