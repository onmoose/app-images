# syntax=docker/dockerfile:1@sha256:572cebbc2b15e6f84c077742952674889cb63cd5e9b80abdffcbe587b6f19183
# Pi on the moose-terminal base. The build context is this folder (upstream.yml
# says `npm:`, so there is no upstream source to fetch).
#
# MIT, so the pinned package lives in the image. A box does not download the CLI
# at start, and the catalog version is the bytes on disk. This is the opposite
# of images/claude-code, whose license allows running but not handing out copies.
#
# The base is pinned by tag and digest like any base image. Renovate moves it
# after a new moose-terminal is published.
FROM ghcr.io/onmoose/moose-terminal:13@sha256:1ab34ec6d8583a68465c195f13c845283fc3708b8fd12740aedfb3adf4f85ce5

# fd: Pi's find tool asks for it, and without it Pi downloads fd from GitHub
# into ~/.pi/agent/bin the first time a session runs one. Baking it keeps first
# use working with no download. Debian installs it as `fdfind`, which Pi also
# accepts. ripgrep, the other tool Pi wants, is already in the base.
RUN apt-get update \
    && apt-get install -y --no-install-recommends fd-find \
    && rm -rf /var/lib/apt/lists/*

# The version upstream.yml pins (tools/build.py passes it).
ARG VERSION
# The base sets NPM_CONFIG_PREFIX to the home, so a plain `npm install -g` would
# land in the data bind and the bind would hide it. Install into /opt/pi: the
# CLI belongs to the image, and the home stays the user's (logins, settings,
# sessions, and the packages the user installs with `pi install`).
# --ignore-scripts is upstream's own instruction for a normal install: it needs
# no dependency lifecycle scripts.
# The last line fails the build when the package is not the pinned version, so
# a missing or wrong ARG cannot ship npm's `latest` under this tag.
RUN set -eux; \
    [ -n "${VERSION}" ] || { echo "VERSION is empty: pass --build-arg VERSION=<x.y.z>" >&2; exit 1; }; \
    mkdir -p /opt/pi; \
    NPM_CONFIG_PREFIX=/opt/pi \
      npm install -g --ignore-scripts "@earendil-works/pi-coding-agent@${VERSION}"; \
    got=$(/opt/pi/bin/pi --version); \
    [ "$got" = "${VERSION}" ] || { echo "installed Pi ${got}, not ${VERSION}" >&2; exit 1; }; \
    echo "Pi ${got}"

# The start step proves the baked CLI runs in the image (see start.d/pi.sh), so
# the probe's log line means Pi itself is present.
COPY --from=packaging start.d/pi.sh /opt/moose-terminal/start.d/pi.sh

# The landing page reads app.yml at start: how to list and resume sessions. The
# script walks Pi's session tree (the base runs it as `python3`).
COPY --from=packaging app.yml /opt/moose-terminal/app.yml
# The logo the landing page shows in place of the app name. It is the same icon
# the moose catalog shows for Pi, so the app looks the same in the catalog and
# on its page. The file is not changed. It is the maker's trademark, and we use it only to
# name the app. moose is not affiliated with the maker.
COPY --from=packaging logo.svg /opt/moose-terminal/logo.svg
COPY --from=packaging pi-sessions.py /opt/moose-terminal/

# An OpenAI-compatible provider that moose sets with variables. openai-provider.js
# is an extension that registers it, and the wrapper is a `pi` in front of the
# real one that loads it. start.d/provider.sh checks it at each start. See the files.
COPY --from=packaging openai-provider.js /opt/moose-terminal/
COPY --from=packaging start.d/provider.sh /opt/moose-terminal/start.d/provider.sh
COPY --from=packaging --chmod=0755 pi-wrapper.sh /opt/moose-terminal/bin/pi

# PI_SKIP_VERSION_CHECK: Pi's startup version check (one call to pi.dev) is off.
# The version moves only with a new image, so a "new version" notice would only
# ever be wrong. The model catalog refresh is left on: it is data the app needs,
# not a notice. MOOSE_TERMINAL_COMMAND: what a new session in a folder starts.
# /opt/pi/bin holds the `pi` link and is root-owned under /opt, so `pi update`
# fails safe (the runtime user has no write access to it).
ENV PATH=/opt/moose-terminal/bin:/opt/pi/bin:$PATH \
    PI_SKIP_VERSION_CHECK=1 \
    MOOSE_TERMINAL_COMMAND=pi \
    MOOSE_TERMINAL_NAME=Pi
