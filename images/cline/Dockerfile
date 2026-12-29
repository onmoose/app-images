# syntax=docker/dockerfile:1@sha256:4edf897a3ffa55b89f906fc8cc78afdb3f1834cc9c7083565e611a8a7d5fe99e
# Cline on the moose-terminal base. The build context is this folder
# (upstream.yml says `npm:`, so there is no upstream source to fetch).
#
# Apache-2.0, so the pinned package lives in the image. A box does not download
# the CLI at start, and the catalog version is the bytes on disk. This is the
# opposite of images/claude-code, whose license allows running but not handing
# out copies.
FROM ghcr.io/onmoose/moose-terminal:14@sha256:4f995ec0151ccd7d16b4cc49aadc5ec02b670b7bd66a0be8f33809c5b1c5e9f3

ARG VERSION
# The base sets NPM_CONFIG_PREFIX to the home, so a plain `npm install -g` would
# land in the data bind. Install into /opt/cline: the CLI belongs to the image,
# and the home stays the user's (logins, settings, mise installs). The package
# holds a small Node launcher and a native binary for the platform
# (@cline/cli-linux-x64, about 160 MB). Its postinstall links that binary as
# bin/.cline. If the script does not run, the launcher finds the binary in
# node_modules at each start, so the CLI works either way.
RUN NPM_CONFIG_PREFIX=/opt/cline npm install -g "cline@${VERSION}" \
    && test "$(/opt/cline/bin/cline --version)" = "${VERSION}"

# The start step proves the baked CLI runs in this image (see start.d/cline.sh),
# so the probe's log line means Cline itself is present.
COPY --from=packaging start.d/cline.sh /opt/moose-terminal/start.d/cline.sh

# cline-session is what a new session runs. It lets ANTHROPIC_API_KEY from moose
# reach the first start (see cline-session.sh).
COPY --from=packaging --chmod=0755 cline-session.sh /opt/cline/bin/cline-session

# CLINE_NO_AUTO_UPDATE: Cline's own updates are off. The version only moves with
# a new image, so the catalog pins it.
# CLINE_TELEMETRY_DISABLED: Cline sends usage events to otel.cline.bot by default.
# This is the switch the CLI itself reads. DO_NOT_TRACK=1 does the same.
# MOOSE_TERMINAL_COMMAND: what a new session in a folder starts.
ENV PATH=/opt/cline/bin:$PATH \
    CLINE_NO_AUTO_UPDATE=1 \
    CLINE_TELEMETRY_DISABLED=1 \
    MOOSE_TERMINAL_COMMAND=cline-session \
    MOOSE_TERMINAL_NAME=Cline
