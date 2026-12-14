# syntax=docker/dockerfile:1@sha256:572cebbc2b15e6f84c077742952674889cb63cd5e9b80abdffcbe587b6f19183
# Context: the OpenFuse repo at the commit in upstream.yml. nginx.conf comes from this folder.
FROM node:24.24.0-bookworm-slim@sha256:115c0283a4266dd3efe6c0cd3841738842d8fd66fb8b4fd2eebbaee2ff7d27b8 AS build
RUN corepack enable
WORKDIR /src
COPY . .
RUN pnpm install --frozen-lockfile
# "/" makes every API call relative (`/api/...`), so one image works on every box.
# api.ts strips the trailing slash after the `||` fallback, which "/" passes.
RUN EXPO_PUBLIC_API_URL=/ pnpm build:web

FROM nginxinc/nginx-unprivileged:1.31.7-alpine@sha256:b5047b9b76845eac124358373c6852377c52e4b05834a47647e955dd91cb8f1e
COPY --from=packaging nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /src/apps/mobile/dist/web /usr/share/nginx/html
EXPOSE 8080
