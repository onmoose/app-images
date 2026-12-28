# syntax=docker/dockerfile:1@sha256:572cebbc2b15e6f84c077742952674889cb63cd5e9b80abdffcbe587b6f19183
# Codex CLI on the moose-terminal base. The build context is this folder
# (upstream.yml says `release:`, so there is no upstream source to fetch).
#
# Apache-2.0, so the pinned package lives in the image. A box does not download
# it at start, and the catalog version is the bytes on disk. This is the
# opposite of images/claude-code, whose license allows running but not handing
# out copies.
#
# The base is pinned by tag and digest like any base image. Renovate moves it
# after a new moose-terminal is published.
FROM ghcr.io/onmoose/moose-terminal:13@sha256:1ab34ec6d8583a68465c195f13c845283fc3708b8fd12740aedfb3adf4f85ce5

# The version upstream.yml pins (tools/build.py passes it).
ARG VERSION
# The package holds the whole CLI: bin/codex, bin/codex-code-mode-host and
# bin/codex-exec-server, plus codex-path/rg and codex-resources/bwrap (and the
# voice libraries). codex finds its helpers next to its own binary, so the whole
# package is extracted under /opt/codex and /opt/codex/bin goes on PATH. The bare
# single-binary asset would warn that the code-mode host is missing. The sha256
# pins the asset; it only moves with a version bump.
RUN set -eux; cd /tmp; \
    curl -fsSLO "https://github.com/openai/codex/releases/download/${VERSION}/codex-package-x86_64-unknown-linux-musl.tar.gz"; \
    echo "385ad23ba6e5c83fecd3dba8e01f03b1aa3f86d183e0828a0e7af8699f0db850  codex-package-x86_64-unknown-linux-musl.tar.gz" | sha256sum -c -; \
    mkdir -p /opt/codex; \
    tar -xzf codex-package-x86_64-unknown-linux-musl.tar.gz -C /opt/codex; \
    rm -f codex-package-x86_64-unknown-linux-musl.tar.gz; \
    /opt/codex/bin/codex --version

# Codex's own instructions for a model it does not know, from the same release.
# A model of another provider needs them in its catalog entry, and no command
# prints them (see codex-provider.py). Upstream changes this file rarely.
RUN set -eux; \
    curl -fsSL "https://raw.githubusercontent.com/openai/codex/${VERSION}/codex-rs/models-manager/prompt.md" -o /opt/codex/instructions.md; \
    echo "ac8ae107a0d72fe3476b430afb161ea4e67da2e446d778aefc44828160559807  /opt/codex/instructions.md" | sha256sum -c -

# Codex's system config is a link to a file that codex-provider.py writes at each
# start. The app does not run as root on a box, so it cannot write in /etc. With
# no provider from moose the link leads nowhere, and Codex reads that as no file.
RUN mkdir -p /etc/codex && ln -s /tmp/moose-terminal/codex/config.toml /etc/codex/config.toml

# The start step seeds Codex's config on first start: it turns the startup update
# check off and pins credential storage to a file (see start.d/codex.sh).
COPY --from=packaging start.d/codex.sh /opt/moose-terminal/start.d/codex.sh
COPY --from=packaging start.d/codex-home.py /opt/moose-terminal/

# The landing page reads app.yml at start: the auth, sessions and launch options
# above. The two scripts are small helpers of ours that wrap Codex's own files
# and commands (the base runs them as `python3`).
COPY --from=packaging app.yml /opt/moose-terminal/app.yml
# The logo the landing page shows in place of the app name. It is the same icon
# the moose catalog shows for Codex, so the app looks the same in the catalog and
# on its page. The file is not changed. It is OpenAI's trademark, and we use it only to
# name the app. moose is not affiliated with OpenAI.
COPY --from=packaging logo.png /opt/moose-terminal/logo.png
COPY --from=packaging codex-auth-status.py codex-provider.py codex-remote.py codex-sessions.py /opt/moose-terminal/
COPY --from=packaging --chmod=0755 codex-session.sh /opt/codex/bin/codex-session

# The sandbox must be off. Codex's Linux sandbox (bwrap plus seccomp) cannot
# create its namespace inside the container, so upstream says to run with
# --sandbox danger-full-access and let the container be the boundary. The flag is
# baked into codex-session.sh, not seeded into the config, so a user editing ~/.codex/config.toml
# cannot turn the sandbox back on. Approval stays at Codex's default, on-request:
# the model decides when to ask, so with the sandbox off it can run commands
# without asking first. MOOSE_TERMINAL_COMMAND: what
# a new session in a folder starts. /opt/codex/bin is on PATH, so `codex`
# resolves to the baked binary.
# codex-session adds --sandbox and the other flags (see codex-session.sh).
ENV PATH=/opt/codex/bin:$PATH \
    MOOSE_TERMINAL_COMMAND=codex-session \
    MOOSE_TERMINAL_NAME="Codex"
