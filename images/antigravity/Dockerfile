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
FROM ghcr.io/onmoose/moose-terminal:13@sha256:1ab34ec6d8583a68465c195f13c845283fc3708b8fd12740aedfb3adf4f85ce5

# The version upstream.yml pins (tools/build.py passes it).
ARG VERSION

# --chmod: the start step is run as `bash <path>`, so it works either way. pin.py
# is run as `python3 <path>`. Both are 0755 to keep them the same.
COPY --from=packaging --chmod=0755 start.d/antigravity.sh /opt/moose-terminal/start.d/antigravity.sh
COPY --from=packaging --chmod=0755 pin.py /opt/moose-terminal/pin.py

# The landing page reads app.yml at start: the login card and the launch option.
# The status helper is a small script of ours that wraps `agy login --status`
# (the base runs it as `python3`). The login helper wraps `agy login
# --no-browser`: agy asks for a plan after the code and has no flag for it, so
# the helper answers when there is one plan (see its header).
COPY --from=packaging app.yml /opt/moose-terminal/app.yml
# The logo the landing page shows in place of the app name. It is the same icon
# the moose catalog shows for Antigravity, so the app looks the same in the catalog and
# on its page. The file is not changed. It is Google's trademark, and we use it only to
# name the app. moose is not affiliated with Google.
COPY --from=packaging logo.svg /opt/moose-terminal/logo.svg
COPY --from=packaging antigravity-auth-status.py /opt/moose-terminal/antigravity-auth-status.py
COPY --from=packaging antigravity-login.py /opt/moose-terminal/antigravity-login.py

# The download URL is built from the version, so only the checksum has to be
# recorded. pin.py reads it from the release metadata and fails the build when
# the release or the asset is missing.
RUN python3 /opt/moose-terminal/pin.py "$VERSION" /opt/moose-terminal/antigravity.sha256

# AGY_CLI_DISABLE_AUTO_UPDATE: the switch Google documents for its background
# updater. On 1.5.32 the updater still starts with it set (checked: the log
# shows "Spawned background update process" with and without it), so the start
# step enforces the pin by comparing versions instead. It costs nothing to set.
# MOOSE_TERMINAL_COMMAND: what a new session in a folder starts. It is plain
# `agy`: the landing page has its own login card (app.yml), so no wrapper has to
# run the sign-in first. `agy` is in the home's bin folder, which is on PATH.
ENV ANTIGRAVITY_VERSION=${VERSION} \
    AGY_CLI_DISABLE_AUTO_UPDATE=1 \
    MOOSE_TERMINAL_COMMAND=agy \
    MOOSE_TERMINAL_NAME="Antigravity CLI"
