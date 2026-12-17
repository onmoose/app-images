# syntax=docker/dockerfile:1@sha256:572cebbc2b15e6f84c077742952674889cb63cd5e9b80abdffcbe587b6f19183
# Herdr on the moose-terminal base. The build context is this folder
# (upstream.yml says `release:`, so there is no upstream source to fetch).
#
# Apache-2.0, so the pinned binary lives in the image. A box does not download
# it at start, and the catalog version is the bytes on disk.
#
# The base is pinned by tag and digest like any base image. Renovate moves it
# after a new moose-terminal is published.
FROM ghcr.io/onmoose/moose-terminal:13@sha256:1ab34ec6d8583a68465c195f13c845283fc3708b8fd12740aedfb3adf4f85ce5

# The version upstream.yml pins (tools/build.py passes it).
ARG VERSION
# The release publishes no checksum file. The asset is immutable at the pinned
# tag, so the version holds; the size is checked as a weak guard, and a broken
# download or a wrong asset fails here. The size only moves with a version bump.
RUN set -eux; cd /tmp; \
    curl -fsSLO "https://github.com/herdrdev/herdr/releases/download/${VERSION}/herdr-linux-x86_64"; \
    test "$(stat -c %s herdr-linux-x86_64)" = 30285672; \
    install -D -m 0755 herdr-linux-x86_64 /opt/herdr/bin/herdr; \
    rm -f herdr-linux-x86_64; \
    /opt/herdr/bin/herdr --version

# The start step writes Herdr's config on first start: it turns Herdr's own
# update checks off, and moves Herdr's prefix to ctrl+a so it does not clash
# with the base's tmux (see start.d/herdr.sh).
COPY --from=packaging start.d/herdr.sh /opt/moose-terminal/start.d/herdr.sh

# herdr-session starts Herdr in a named session per project folder (see
# herdr-session.sh for why: a plain `herdr` would show the first project's
# folder in every project's tab).
COPY --from=packaging --chmod=0755 herdr-session.sh /opt/herdr/bin/herdr-session

# The logo the landing page shows in place of the app name. It is the same icon
# the moose catalog shows for Herdr, so the app looks the same in the catalog
# and on its page. The file is not changed. It is the maker's trademark, and we
# use it only to name the app. moose is not affiliated with the maker.
COPY --from=packaging logo.svg /opt/moose-terminal/logo.svg

# MOOSE_TERMINAL_COMMAND: what a new session in a folder starts. /opt/herdr/bin
# is on PATH, so `herdr-session` runs the baked binary. There is no app.yml on
# purpose: Herdr has no login, no launch option (it has no remote control; its
# `--remote` attaches to Herdr on another machine over SSH) and no list of
# conversations to resume. Its saved sessions are whole workspaces, and
# herdr-session already joins the right one for each folder.
ENV PATH=/opt/herdr/bin:$PATH \
    MOOSE_TERMINAL_COMMAND=herdr-session \
    MOOSE_TERMINAL_NAME=herdr
