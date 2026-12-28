# syntax=docker/dockerfile:1@sha256:572cebbc2b15e6f84c077742952674889cb63cd5e9b80abdffcbe587b6f19183
# Grok Build on the moose-terminal base. The build context is this folder
# (upstream.yml says `npm:`, so there is no upstream source to fetch).
#
# Apache-2.0, so the pinned binary lives in the image. A box does not download
# the CLI, and the catalog version is the bytes on disk. This is the opposite of
# images/claude-code, whose license allows running but not handing out copies.
#
# The base is pinned by tag and digest like any base image. Renovate moves it
# after a new moose-terminal is published.
FROM ghcr.io/onmoose/moose-terminal:13@sha256:1ab34ec6d8583a68465c195f13c845283fc3708b8fd12740aedfb3adf4f85ce5

# The version upstream.yml pins (tools/build.py passes it).
ARG VERSION
# The package's postinstall extracts the per-platform binary into $GROK_HOME/bin
# and links it as `grok`. GROK_HOME=/opt/grok only at build time, so the binary
# lands in the image, not in a home (the base's home is the persisted data dir,
# and its bind hides anything the image put there). NPM_CONFIG_PREFIX=/opt/grok
# puts the global install there too, so the whole CLI lives under /opt/grok.
# --allow-scripts says we want the postinstall to run: npm warns about install
# scripts it was not told to allow.
RUN mkdir -p /opt/grok \
    && GROK_HOME=/opt/grok NPM_CONFIG_PREFIX=/opt/grok \
       npm install -g --allow-scripts=@xai-official/grok "@xai-official/grok@${VERSION}" \
    && /opt/grok/bin/grok --version

# The start step proves the baked binary runs in the image (see
# start.d/grok.sh), so the probe's log line means the CLI itself is present.
COPY --from=packaging start.d/grok.sh /opt/moose-terminal/start.d/grok.sh

# The landing page reads app.yml at start: the auth, sessions and launch options
# above. The two scripts are small helpers of ours that wrap Grok's own files
# and commands (the base runs them as `python3`).
COPY --from=packaging app.yml /opt/moose-terminal/app.yml
# The logo the landing page shows in place of the app name. It is the same icon
# the moose catalog shows for Grok Build, so the app looks the same in the catalog and
# on its page. The file is not changed. It is xAI's trademark, and we use it only to
# name the app. moose is not affiliated with xAI.
COPY --from=packaging logo.svg /opt/moose-terminal/logo.svg
COPY --from=packaging grok-auth-status.py grok-sessions.py /opt/moose-terminal/

# An OpenAI-compatible model that moose sets with variables. start.d/provider.sh makes
# Grok Build's config for it at each start, and openai-provider.py has the format.
# Grok Build reads /etc/grok, which the runtime user cannot write, so the link points
# into /tmp. A link to nothing counts as no file.
COPY --from=packaging openai-provider.py /opt/moose-terminal/
COPY --from=packaging start.d/provider.sh /opt/moose-terminal/start.d/provider.sh
RUN mkdir -p /etc/grok && ln -s /tmp/moose-terminal/grok-managed-config.toml /etc/grok/managed_config.toml

# GROK_DISABLE_AUTOUPDATER: Grok's own updates are off. The version moves only
# with a new image, so the catalog pins it. GROK_HOME is not set here: at run
# time the CLI uses ~/.grok for its config and logins, which live in the
# persisted home. MOOSE_TERMINAL_COMMAND: what a new session in a folder starts.
ENV GROK_DISABLE_AUTOUPDATER=1 \
    PATH=/opt/grok/bin:$PATH \
    MOOSE_TERMINAL_COMMAND=grok \
    MOOSE_TERMINAL_NAME="Grok Build"
