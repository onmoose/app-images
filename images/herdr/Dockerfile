# syntax=docker/dockerfile:1@sha256:4edf897a3ffa55b89f906fc8cc78afdb3f1834cc9c7083565e611a8a7d5fe99e
# Herdr on the moose-terminal base. The build context is this folder
# (upstream.yml says `release:`, so there is no upstream source to fetch).
#
# Apache-2.0, so the pinned binary lives in the image. A box does not download
# it at start, and the catalog version is the bytes on disk.
#
# The base is pinned by tag and digest like any base image. Renovate moves it
# after a new moose-terminal is published.
FROM ghcr.io/onmoose/moose-terminal:1@sha256:92fed97db7f2e5be6f41722d08f8d385cc266d116a1be9c4a300df801576de3e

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

# MOOSE_TERMINAL_COMMAND: what a new session in a folder starts. /opt/herdr/bin
# is on PATH, so `herdr` resolves to the baked binary.
ENV PATH=/opt/herdr/bin:$PATH \
    MOOSE_TERMINAL_COMMAND=herdr \
    MOOSE_TERMINAL_NAME=herdr
