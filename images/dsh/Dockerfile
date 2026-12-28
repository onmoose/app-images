# syntax=docker/dockerfile:1@sha256:572cebbc2b15e6f84c077742952674889cb63cd5e9b80abdffcbe587b6f19183
# DeepSeek Harness on Debian bookworm slim. Upstream publishes no image, only
# the npm package @deepseek-ai/dsh, so the image installs the pinned version
# under /opt/dsh and runs it as a web app.
#
# The app is two processes on two ports. `dsh web` mints a random token at
# every start and prints one URL carrying it; every page and every /api call
# needs that token or the signed cookie it buys, and the process has no switch
# to turn that off. Nobody on a moose box has a shell to read the printed line
# from, so /opt/moose/server.mjs mints the cookie itself and puts it on every
# request. It listens on 3080 (the app port) and keeps `dsh web` on loopback
# at 3081. Upstream's own `--host` flag refuses a wildcard address, so a
# loopback bind is also the only shape that needs no concrete container
# address.
#
# The app confines its shell commands with bubblewrap, then with Landlock. A
# moose container drops all capabilities and Docker's default seccomp profile
# refuses the namespace calls bubblewrap needs, so bubblewrap is not in the
# image on purpose and the Landlock launcher (a prebuilt addon inside the
# package) is the backend that runs. Landlock needs no capability. Docker itself
# has to allow the three Landlock calls, which recent versions do: a boot on a
# Docker that refuses them loses the agent's shell, and notes.md records the
# Docker version the boot ran on.
FROM node:24.24.0-bookworm-slim@sha256:115c0283a4266dd3efe6c0cd3841738842d8fd66fb8b4fd2eebbaee2ff7d27b8

# git, a shell and a search tool for the agent to use in the user's folders;
# curl and CA certificates for its own network tools; tini as PID 1 so the
# shells and terminals the app starts are reaped. The two font packages are for
# the Office kit: its converter refuses to run with no fonts at all, and these
# two cover the common document fonts (their PDF output also names any font it
# still had to substitute).
RUN set -eux; \
    apt-get update; \
    apt-get install -y --no-install-recommends \
      ca-certificates curl fonts-dejavu-core fonts-liberation git ripgrep tini; \
    rm -rf /var/lib/apt/lists/*

# The version upstream.yml pins (tools/build.py passes it).
ARG VERSION

# The package lives in the image, never in the home: HOME is the data bind,
# and a bind would hide anything the image put there. npm 11 runs no dependency
# lifecycle script unless it is named, and these four install native pieces:
# node-pty is the terminal, koffi and dsh-subprocess-local carry prebuilt
# bindings, and protobufjs registers its command. The last line fails the build
# when the installed package is not the pinned version.
ENV NPM_CONFIG_PREFIX=/opt/dsh \
    PATH=/opt/dsh/bin:$PATH
RUN set -eux; \
    [ -n "${VERSION}" ] || { echo "VERSION is empty: pass --build-arg VERSION=<x.y.z>" >&2; exit 1; }; \
    npm install -g \
      --allow-scripts=@deepseek-ai/dsh-subprocess-local,koffi,node-pty,protobufjs \
      "@deepseek-ai/dsh@${VERSION}"; \
    got=$(dsh --version); \
    [ "$got" = "${VERSION}" ] || { echo "installed dsh ${got}, not ${VERSION}" >&2; exit 1; }; \
    npm cache clean --force; \
    echo "dsh ${got}"

# custom-provider.mjs adds an OpenAI-compatible provider when moose sets one.
COPY server.mjs start.sh custom-provider.mjs /opt/moose/
RUN chmod 0755 /opt/moose/start.sh

# HOME is the data bind: $DSH_HOME defaults to /moose/.dsh, and the profile,
# the sessions, the credentials file and the Office kit outputs all live under
# it. The npm prefix under HOME lets the agent install a global tool the way a
# developer would, and it is writable because the bind is owned by the app's
# runtime user.
#
# NARB_DISABLE_NATIVE_CACHE: the native loader otherwise copies each prebuilt
# .node into a cache under /tmp and loads it from there. Docker mounts a
# tmpfs noexec by default, so that copy cannot be loaded on a box that mounts
# one, and the app then dies with "No usable native binding". Loading the file
# straight from /opt/dsh needs no copy and no writable /tmp.
#
# DSH_TELEMETRY_DISABLED: the only sender left on the web surface is the
# feedback-only session log, and it must not leave the box. The desktop
# analytics rows are already off in the web profile.
ENV HOME=/moose \
    NPM_CONFIG_PREFIX=/moose/.npm-global \
    PATH=/opt/dsh/bin:/moose/.npm-global/bin:$PATH \
    NARB_DISABLE_NATIVE_CACHE=1 \
    DSH_TELEMETRY_DISABLED=1

# The compose sets the real working directory to /moose/projects, the folder
# grant. This one keeps a bare run (a probe with no folder) inside the data
# bind rather than in the image root, where nothing is writable.
WORKDIR /moose
EXPOSE 3080
ENTRYPOINT ["/usr/bin/tini", "--"]
CMD ["/opt/moose/start.sh"]
