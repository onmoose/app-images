#!/usr/bin/env python3
"""Turn the app's declaration (app.yml) into JSON the page server can read.

The page server (server.js) is dependency-free, so it has no YAML parser. This
one step, run at start, reads the app image's declaration and prints it as JSON
to stdout; start.sh writes that to /tmp/moose-terminal/app.json. No file means
no declaration, and the page then shows no auth or launch sections.
"""
import json
import sys

import yaml


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else "/opt/moose-terminal/app.yml"
    try:
        with open(path, "r", encoding="utf-8") as f:
            decl = yaml.safe_load(f)
    except FileNotFoundError:
        sys.exit(0)
    except yaml.YAMLError as e:
        print(f"app.yml did not parse: {e}", file=sys.stderr)
        sys.exit(1)
    print(json.dumps(decl or {}))


if __name__ == "__main__":
    main()
