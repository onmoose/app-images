# syntax=docker/dockerfile:1@sha256:4edf897a3ffa55b89f906fc8cc78afdb3f1834cc9c7083565e611a8a7d5fe99e
# oh-my-pi on the moose-terminal base. The build context is this folder
# (upstream.yml says `release:`, so there is no upstream source to fetch).
#
# MIT, so the pinned binary lives in the image. A box does not download it at
# start, and the catalog version is the bytes on disk.
#
# The base is pinned by tag and digest like any base image. Renovate moves it
# after a new moose-terminal is published.
FROM ghcr.io/onmoose/moose-terminal:13@sha256:1ab34ec6d8583a68465c195f13c845283fc3708b8fd12740aedfb3adf4f85ce5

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

# The start step proves the baked binary runs in the image (see start.d/omp.sh),
# so the probe's log line means oh-my-pi itself is present.
COPY --from=packaging start.d/omp.sh /opt/moose-terminal/start.d/omp.sh

# The landing page reads app.yml at start: how to list and resume sessions. The
# script walks oh-my-pi's session tree (the base runs it as `python3`).
COPY --from=packaging app.yml /opt/moose-terminal/app.yml
# The logo the landing page shows in place of the app name. It is the same icon
# the moose catalog shows for oh-my-pi, so the app looks the same in the catalog and
# on its page. The file is not changed. It is the maker's trademark, and we use it only to
# name the app. moose is not affiliated with the maker.
COPY --from=packaging logo.svg /opt/moose-terminal/logo.svg
COPY --from=packaging omp-sessions.py /opt/moose-terminal/

# An OpenAI-compatible provider that moose sets with variables. openai-provider.js
# is an extension that registers it, and the wrapper is an `omp` in front of the
# real one that loads it. start.d/provider.sh checks it at each start. See the files.
COPY --from=packaging openai-provider.js /opt/moose-terminal/
COPY --from=packaging start.d/provider.sh /opt/moose-terminal/start.d/provider.sh
COPY --from=packaging --chmod=0755 omp-wrapper.sh /opt/moose-terminal/bin/omp

# No fd or ripgrep is baked in: oh-my-pi searches with the code inside its own
# binary and its native addon, and a session that only reads and edits files
# downloads nothing on first use.
#
# PI_BUILD_URL points omp's update and build-service checks at a dead host, so
# the TUI boots with no version notice and no outbound call. MOOSE_TERMINAL_COMMAND:
# what a new session in a folder starts. /opt/omp/bin is on PATH. The binary
# stays root-owned under /opt, so `omp update` fails safe (the runtime user has
# no write access to it).
ENV PATH=/opt/moose-terminal/bin:/opt/omp/bin:$PATH \
    PI_BUILD_URL=http://127.0.0.1:1 \
    MOOSE_TERMINAL_COMMAND=omp \
    MOOSE_TERMINAL_NAME=oh-my-pi
