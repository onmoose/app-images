# syntax=docker/dockerfile:1@sha256:572cebbc2b15e6f84c077742952674889cb63cd5e9b80abdffcbe587b6f19183
# Context: the OpenFuse repo at the commit in upstream.yml.
FROM node:24.24.0-bookworm-slim@sha256:115c0283a4266dd3efe6c0cd3841738842d8fd66fb8b4fd2eebbaee2ff7d27b8 AS build
RUN corepack enable
WORKDIR /src
COPY . .
RUN pnpm install --frozen-lockfile
RUN pnpm build:server
# Production dependencies of the root package only: the server needs nothing from apps/mobile.
# `--filter .` picks the root package by its path, not its name, so an upstream rename
# of the package does not empty the install.
RUN rm -rf node_modules apps/*/node_modules \
 && CI=true pnpm install --frozen-lockfile --prod --filter .

FROM node:24.24.0-bookworm-slim@sha256:115c0283a4266dd3efe6c0cd3841738842d8fd66fb8b4fd2eebbaee2ff7d27b8
WORKDIR /app
COPY --from=build /src/package.json ./
COPY --from=build /src/node_modules ./node_modules
COPY --from=build /src/dist ./dist
ENV NODE_ENV=production HOST=0.0.0.0 PORT=8787 DATA_DIR=/data
EXPOSE 8787
# No USER line: moose runs it as the identity that owns the data bind.
CMD ["node", "dist/apps/server/src/index.js"]
