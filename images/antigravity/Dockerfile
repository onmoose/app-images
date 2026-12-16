# syntax=docker/dockerfile:1@sha256:572cebbc2b15e6f84c077742952674889cb63cd5e9b80abdffcbe587b6f19183
# Antigravity CLI on the moose-terminal base. The build context is this folder:
# upstream.yml says `release:`, so there is no upstream source to fetch.
#
# This image never holds Google's binary. Antigravity's Terms of Service allow
# running the unmodified harness and wrapping it in a third-party interface,
# and they do not allow handing out copies in a public image. So the image holds
# the version and the checksum, and start.d/antigravity.sh downloads that exact
# build on the box (onmoose/os docs/specs/TERMINAL_APPS.md # Images).
#
# The base is pinned by tag and digest like any base image. Renovate moves it
# after a new moose-terminal is published.
FROM ghcr.io/onmoose/moose-terminal:12@sha256:16bc99781ed9cf7da18fed255d74f3bbdfedced158a1c6c7272fe7bc653a80a6

# The version upstream.yml pins (tools/build.py passes it).
ARG VERSION

# --chmod: MOOSE_TERMINAL_COMMAND is run as a path, not through bash, so the
# wrapper must be executable. The start step runs as `bash <path>`, so it works
# either way; both are 0755 to keep them the same.
COPY --from=packaging --chmod=0755 start.d/antigravity.sh /opt/moose-terminal/start.d/antigravity.sh
COPY --from=packaging --chmod=0755 antigravity-session.sh /opt/moose-terminal/antigravity-session.sh
COPY --from=packaging --chmod=0755 pin.py /opt/moose-terminal/pin.py

# The download URL is built from the version, so only the checksum has to be
# recorded. pin.py reads it from the release metadata and fails the build when
# the release or the asset is missing.
RUN python3 /opt/moose-terminal/pin.py "$VERSION" /opt/moose-terminal/antigravity.sha256

# AGY_CLI_DISABLE_AUTO_UPDATE: the switch Google documents for its background
# updater. On 1.5.29 it does not stop it (notes.md), so the start step enforces
# the pin by comparing versions instead. It costs nothing to set.
# MOOSE_TERMINAL_COMMAND: what a new session in a folder starts. It is the
# wrapper, which runs the plain-text sign-in when there is no account yet.
ENV ANTIGRAVITY_VERSION=${VERSION} \
    AGY_CLI_DISABLE_AUTO_UPDATE=1 \
    MOOSE_TERMINAL_COMMAND=/opt/moose-terminal/antigravity-session.sh \
    MOOSE_TERMINAL_NAME="Antigravity CLI"
