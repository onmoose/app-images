# syntax=docker/dockerfile:1@sha256:572cebbc2b15e6f84c077742952674889cb63cd5e9b80abdffcbe587b6f19183
# T3 Code on Debian bookworm slim. Upstream publishes no image, so the build
# wraps its release tarball, which carries the `t3` binary, `client/`, `lib/`
# and the native node_modules. The base is Node because T3 Code installs and
# runs agent CLIs (Claude Code, Codex, and so on) in its own terminal, and
# those need Node and npm.
#
# The tarball is checked against the release's SHA256SUMS. Builds are amd64
# only (tools/build.py pins one platform), so the x64 asset is the one taken.
FROM node:22.23.5-bookworm-slim@sha256:be979e5523c76fa4d5ca4ebd3099078f220aa47ec39c48ad5b5df9314debd6eb

# The version upstream.yml pins (tools/build.py passes it).
ARG VERSION

# git and a shell for the agents and for cloning repos inside the app; curl for
# their installers; tini as PID 1 so the server's children are reaped.
RUN set -eux; \
    apt-get update; \
    apt-get install -y --no-install-recommends git curl ca-certificates tini; \
    rm -rf /var/lib/apt/lists/*

RUN set -eux; cd /tmp; \
    asset="t3-${VERSION#v}-linux-x64.tar.gz"; \
    curl -fsSL -o "$asset" "https://github.com/pingdotgg/t3code/releases/download/${VERSION}/${asset}"; \
    curl -fsSL -o SHA256SUMS "https://github.com/pingdotgg/t3code/releases/download/${VERSION}/SHA256SUMS"; \
    grep " $asset\$" SHA256SUMS | sha256sum -c -; \
    tar -xzf "$asset"; \
    mv "t3-${VERSION#v}-linux-x64" /opt/t3; \
    rm -f "$asset" SHA256SUMS; \
    /opt/t3/t3 --version

# HOME and T3CODE_HOME are the data bind: the SQLite databases, secrets,
# worktrees, caches and the agent logins all live there, so they survive a
# restart. The npm prefix is under HOME so an agent installed with `npm i -g`
# works as the app's own user. The server binds all interfaces because moose's
# proxy reaches it by container name, and the browser opener and telemetry are
# off.
ENV HOME=/data \
    T3CODE_HOME=/data \
    T3CODE_HOST=0.0.0.0 \
    T3CODE_PORT=3773 \
    T3CODE_NO_BROWSER=true \
    T3CODE_TELEMETRY_ENABLED=false \
    NPM_CONFIG_PREFIX=/data/.npm-global \
    PATH=/opt/t3:/data/.npm-global/bin:$PATH

EXPOSE 3773
ENTRYPOINT ["/usr/bin/tini", "--"]
CMD ["/opt/t3/t3", "serve"]
