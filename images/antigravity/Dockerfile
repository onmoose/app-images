# syntax=docker/dockerfile:1@sha256:572cebbc2b15e6f84c077742952674889cb63cd5e9b80abdffcbe587b6f19183
# Antigravity CLI on the moose-terminal base. The build context is this folder:
# upstream.yml says `release:`, so there is no upstream source to fetch.
#
# This image never holds Google's binary. Antigravity's Terms of Service allow
# running the unmodified harness and wrapping it in a third-party interface,
# and they do not allow handing out copies in a public image. So the image
# holds the pinned tarball URL and its sha512, and start.d/antigravity.sh
# downloads that exact build on the box (onmoose/os docs/specs/TERMINAL_APPS.md
# # Images).
#
# The base is pinned by tag and digest like any base image. Renovate moves it
# after a new moose-terminal is published.
FROM ghcr.io/onmoose/moose-terminal:4@sha256:74633b3d68a165313756c6dc5b73a319d89f21911e2e62b1deb2ed82522044c7

# The version and the download pin upstream.yml holds (tools/build.py passes
# them). TARBALL_URL carries an opaque build id that is not derivable from the
# version, so the URL and its sha512 are pinned next to the version.
ARG VERSION
ARG TARBALL_URL
ARG TARBALL_SHA512

# --chmod: MOOSE_TERMINAL_COMMAND is run as a path, not through bash, so the
# wrapper must be executable. The start step runs as `bash <path>`, so it works
# either way; both are 0755 to keep them the same.
COPY --from=packaging --chmod=0755 start.d/antigravity.sh /opt/moose-terminal/start.d/antigravity.sh
COPY --from=packaging --chmod=0755 antigravity-session.sh /opt/moose-terminal/antigravity-session.sh

# AGY_CLI_DISABLE_AUTO_UPDATE: the switch Google documents for its background
# updater. On 1.5.29 it does not stop it (notes.md), so the start step enforces
# the pin by comparing versions instead. It costs nothing to set.
# MOOSE_TERMINAL_COMMAND: what a new session in a folder starts. It is the
# wrapper, which runs the plain-text sign-in when there is no account yet.
ENV ANTIGRAVITY_VERSION=${VERSION} \
    ANTIGRAVITY_URL=${TARBALL_URL} \
    ANTIGRAVITY_SHA512=${TARBALL_SHA512} \
    AGY_CLI_DISABLE_AUTO_UPDATE=1 \
    MOOSE_TERMINAL_COMMAND=/opt/moose-terminal/antigravity-session.sh \
    MOOSE_TERMINAL_NAME="Antigravity CLI"
