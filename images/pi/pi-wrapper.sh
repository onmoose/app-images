#!/bin/bash
# The `pi` command of this image. It starts Pi, and when moose gives an
# OpenAI-compatible provider (PI_CUSTOM_BASE_URL and PI_CUSTOM_MODEL) it adds the
# extension that registers it (openai-provider.js). It is first on PATH, so a new
# session, a resumed one and a `pi` typed in a plain shell all get it.
#
# start.d/provider.sh makes the file below when that extension works.
#
# With no provider set, or for a command such as `pi install`, Pi gets exactly
# what it was given. `-e` in front of a command would turn the command into a
# chat message. The list is every command in the pinned version's `pi --help`:
# check it on a new version.
if [ -e /tmp/moose-terminal/openai-provider ]; then
  case "${1:-}" in
    install | remove | uninstall | update | list | config | auth | mcp) ;;
    *) set -- -e /opt/moose-terminal/openai-provider.js "$@" ;;
  esac
fi
exec /opt/pi/bin/pi "$@"
