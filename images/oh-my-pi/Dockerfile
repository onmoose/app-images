# syntax=docker/dockerfile:1@sha256:4edf897a3ffa55b89f906fc8cc78afdb3f1834cc9c7083565e611a8a7d5fe99e
# oh-my-pi on the moose-terminal base. The build context is this folder
# (upstream.yml says `release:`, so there is no upstream source to fetch).
#
# MIT, so the pinned binary lives in the image. A box does not download it at
# start, and the catalog version is the bytes on disk.
#
# The base is pinned by tag and digest like any base image. Renovate moves it
# after a new moose-terminal is published.
FROM ghcr.io/onmoose/moose-terminal:3@sha256:c56f89f0617a60cdc37f17fadc29c2df038f871540d9137761fbec1f11926b81

# The version upstream.yml pins (tools/build.py passes it).
ARG VERSION
# The release ships a SHA256SUMS.txt, so the download is checked against it.
RUN set -eux; cd /tmp; \
    curl -fsSLO "https://github.com/can1357/oh-my-pi/releases/download/${VERSION}/omp-linux-x64"; \
    curl -fsSLO "https://github.com/can1357/oh-my-pi/releases/download/${VERSION}/SHA256SUMS.txt"; \
    grep ' omp-linux-x64$' SHA256SUMS.txt | sha256sum -c -; \
    install -D -m 0755 omp-linux-x64 /opt/omp/bin/omp; \
    rm -f omp-linux-x64 SHA256SUMS.txt; \
    /opt/omp/bin/omp --version

# PI_BUILD_URL points omp's update and build-service checks at a dead host, so
# the TUI boots with no version notice and no outbound call. MOOSE_TERMINAL_COMMAND:
# what a new session in a folder starts. /opt/omp/bin is on PATH. The binary
# stays root-owned under /opt, so `omp update` fails safe (the runtime user has
# no write access to it).
ENV PATH=/opt/omp/bin:$PATH \
    PI_BUILD_URL=http://127.0.0.1:1 \
    MOOSE_TERMINAL_COMMAND=omp \
    MOOSE_TERMINAL_NAME=oh-my-pi
