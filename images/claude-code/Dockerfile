# syntax=docker/dockerfile:1@sha256:572cebbc2b15e6f84c077742952674889cb63cd5e9b80abdffcbe587b6f19183
# Claude Code on the moose-terminal base. The build context is this folder
# (upstream.yml says `npm:`, so there is no upstream source to fetch).
#
# This image never holds Anthropic's binary. Claude Code's license is "All
# rights reserved", and Anthropic allows running it in a hosted service, not
# handing out copies in a public image. So the image holds only the version
# number, and start.d/claude-code.sh installs that version on the box at start,
# with Anthropic's own installer (onmoose/os docs/specs/TERMINAL_APPS.md # Images).
#
# The base is pinned by tag and digest like any base image. Renovate moves it
# after a new moose-terminal is published.
FROM ghcr.io/onmoose/moose-terminal:13@sha256:1ab34ec6d8583a68465c195f13c845283fc3708b8fd12740aedfb3adf4f85ce5

# The version upstream.yml pins (tools/build.py passes it).
ARG VERSION
COPY --from=packaging start.d/claude-code.sh /opt/moose-terminal/start.d/claude-code.sh
# The landing page reads this at start: the auth and launch options above.
COPY --from=packaging app.yml /opt/moose-terminal/app.yml
# The logo the landing page shows in place of the app name. It is the same icon
# the moose catalog shows for Claude Code, so the app looks the same in the catalog and
# on its page. The file is not changed. It is Anthropic's trademark, and we use it only to
# name the app. moose is not affiliated with Anthropic.
COPY --from=packaging logo.svg /opt/moose-terminal/logo.svg
COPY --from=packaging claude-setup.py claude-session-hook.py /opt/moose-terminal/
# Claude Code's machine-wide settings. They add one hook, next to the user's own:
# it tells the landing page which conversation a session is on.
COPY --from=packaging managed-settings.json /etc/claude-code/managed-settings.json

# DISABLE_UPDATES: Claude Code's own updates (the background one and `claude
# update`) are off. The version moves only with a new image, so the catalog
# pins it. MOOSE_TERMINAL_COMMAND: what a new session in a folder starts.
ENV CLAUDE_CODE_VERSION=${VERSION} \
    DISABLE_UPDATES=1 \
    MOOSE_TERMINAL_COMMAND=claude \
    MOOSE_TERMINAL_NAME="Claude Code"
