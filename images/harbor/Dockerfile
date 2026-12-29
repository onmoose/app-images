# syntax=docker/dockerfile:1@sha256:572cebbc2b15e6f84c077742952674889cb63cd5e9b80abdffcbe587b6f19183
# Context: the Harbor repo at the commit in upstream.yml. start.sh and proxy.py come from this folder.

# Stage 1: the web UI. This is upstream's scripts/build-viewer.sh, step for step:
# `bun install` and `bun run build` in apps/viewer, then the client build goes to
# src/harbor/viewer/static. `--frozen-lockfile` keeps bun.lock as upstream wrote it.
# bun is copied into a Node image on purpose. `react-router` starts with a
# `#!/usr/bin/env node` line, so with Node present `bun run build` runs it under
# Node, as it does on upstream's own machines. In the bun-only image it runs under
# bun, and the build fails on `renderToPipeableStream`.
FROM node:24.24.0-bookworm-slim@sha256:115c0283a4266dd3efe6c0cd3841738842d8fd66fb8b4fd2eebbaee2ff7d27b8 AS viewer
COPY --from=oven/bun:1.3.14-slim@sha256:d56a2534ffd262e92c12fd3249d3924d296d97086da773f821d7d0477435ea04 /usr/local/bin/bun /usr/local/bin/bun
WORKDIR /src/apps/viewer
COPY apps/viewer/ ./
RUN bun install --frozen-lockfile && bun run build

# Stage 2: the Python environment. uv.lock is upstream's, so every dependency is
# the version upstream resolved. Python 3.13 is what upstream pins in .python-version
# and builds its releases with. uv is held below 0.14 because pyproject.toml asks
# for uv_build below 0.14.
FROM python:3.13.18-slim-trixie@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f AS build
COPY --from=ghcr.io/astral-sh/uv:0.13.17@sha256:8378047194bd6f361220fb1a9af9cebb3f348ae967f2c7d5997d47fc3dd64fe9 /uv /usr/local/bin/uv
ENV UV_PROJECT_ENVIRONMENT=/opt/harbor/venv \
    UV_PYTHON_DOWNLOADS=never \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy
WORKDIR /src
COPY . .
COPY --from=viewer /src/apps/viewer/build/client/ src/harbor/viewer/static/
# The extras are the cloud sandboxes the app is meant to use: moose never gives an
# app the Docker socket, so Harbor's default local sandbox cannot run on a box.
# Each name is an extra of upstream's pyproject.toml. The list is moose's choice
# of which of upstream's own sandbox providers to carry, nothing more.
RUN uv sync --frozen --no-dev --no-editable \
      --extra daytona --extra e2b --extra modal --extra langsmith --extra novita \
      --extra tensorlake --extra runta --extra sail --extra blaxel

# Stage 3: the image. No Docker CLI: nothing here starts containers. git is here because
# Harbor downloads a dataset or task that lives in a git repo with the git binary
# (src/harbor/registry/client/git_repo.py), and the slim base has none.
FROM python:3.13.18-slim-trixie@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f
RUN apt-get update \
 && apt-get install -y --no-install-recommends git ca-certificates \
 && rm -rf /var/lib/apt/lists/*
COPY --from=build /opt/harbor/venv /opt/harbor/venv
COPY --from=packaging start.sh proxy.py /opt/harbor/
# HOME is the data bind, so the caches Harbor writes under ~/.cache/harbor and the
# job data both survive a restart. start.sh makes the folders.
# HARBOR_TELEMETRY=off stops the usage events Harbor sends to PostHog by default.
ENV PATH=/opt/harbor/venv/bin:$PATH \
    HOME=/data/home \
    HARBOR_DATA_DIR=/data/harbor \
    HARBOR_TELEMETRY=off \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
EXPOSE 8080
CMD ["/bin/sh", "/opt/harbor/start.sh"]
