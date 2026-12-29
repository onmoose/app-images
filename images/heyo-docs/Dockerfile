# syntax=docker/dockerfile:1@sha256:ecfaec9ed6d810b56388c508f4121597bfbba70d41a6dfeee4d8cad5f295fc32
#
# Heyo Docs on upstream's own base image (oven/bun, as in upstream's Dockerfile).
FROM oven/bun:1.3.1-alpine@sha256:514fe15804f8ad3772ba323c2298daf121bb4b42386e2522998de5e87f16a94c

# The @heyo-sh/heyo-docs version upstream.yml pins (tools/build.py passes it).
ARG VERSION
# The scaffolding tool. Upstream's Dockerfile runs it unpinned (`bun create`).
# renovate: datasource=npm depName=@heyo-sh/create-heyo-docs
ARG CREATE_VERSION=4.0.0

WORKDIR /app

# Node. Upstream's Dockerfile runs everything with Bun alone, and that fails:
# without a `node` on the PATH, Bun runs react-router's scripts itself and
# loads react-dom/server.bun.js, which has no renderToPipeableStream. The build
# then dies while prerendering ("Prerender: Request failed for /_.data ... 500")
# and `react-router-serve` dies on the missing export. With `node` present the
# same `bun run build` and `bun run start` work. The binary is copied from the
# official Node image, pinned by tag and digest.
COPY --from=node:24.21.0-alpine@sha256:ebfe2f90462722a7a4de65e91990e97fe0d401c70e0e762c5b53302f905ec1c1 /usr/local/bin/node /usr/local/bin/node

# Upstream's own steps: create the react-router project, then install it. The
# only change is that the heyo-docs dependency, which the tool writes as
# "latest", is pinned to the version upstream.yml names.
#
# Upstream has no lockfile for this project (it is generated, and `bun create`
# installs whatever is newest inside the caret ranges). So the install here is
# `--frozen-lockfile` against bun.lock in this folder, which makes the build
# repeat. bun.lock was made by running the steps of this RUN (create tool at
# CREATE_VERSION, the same pin edit, Bun 1.3.1) and then a plain `bun install`.
# It must be refreshed by hand when VERSION or CREATE_VERSION moves, which is
# what a Renovate pull request needs from a person: a changed version makes the
# frozen install fail ("lockfile had changes, but lockfile is frozen") until
# bun.lock is regenerated the same way and pushed to the Renovate branch.
RUN set -eux; \
    [ -n "${VERSION}" ] || { echo "VERSION is empty: pass --build-arg VERSION=<x.y.z>" >&2; exit 1; }; \
    bunx "@heyo-sh/create-heyo-docs@${CREATE_VERSION}" docs \
      --template react-router --deployment later --package-manager bun --no-install; \
    cd docs; \
    bun -e 'const f="package.json"; const v=process.argv.at(-1); const p=await Bun.file(f).json(); if (p.dependencies["@heyo-sh/heyo-docs"]!=="latest") throw new Error("unexpected heyo-docs range"); p.dependencies["@heyo-sh/heyo-docs"]=v; await Bun.write(f, JSON.stringify(p,null,2)+"\n");' "${VERSION}"
COPY --from=packaging bun.lock /app/docs/bun.lock
RUN set -eux; \
    cd docs; \
    bun install --frozen-lockfile; \
    got=$(bun -e 'console.log((await Bun.file("node_modules/@heyo-sh/heyo-docs/package.json").json()).version)'); \
    [ "$got" = "${VERSION}" ] || { echo "installed heyo-docs $got, not ${VERSION}" >&2; exit 1; }; \
    echo "heyo-docs $got"

WORKDIR /app/docs

# Two edits to the generated config, made the way upstream's own Dockerfile
# edits it for siteUrl: the content folder and the public URL come from the
# environment at start, so one image fits every box. Without them the config is
# upstream's own (the "content" folder, no siteUrl).
RUN set -eux; \
    bun -e 'const f="heyo-docs.config.ts"; let s=await Bun.file(f).text(); const a="  // siteUrl: \"https://docs.example.com\",\n"; if(!s.includes(a)) throw new Error("siteUrl line not found"); s=s.replace(a,"  siteUrl: process.env.HEYO_DOCS_SITE_URL || undefined,\n  content: process.env.HEYO_DOCS_CONTENT || \"content\",\n"); await Bun.write(f,s);'; \
    grep -Fq 'process.env.HEYO_DOCS_CONTENT' heyo-docs.config.ts; \
    grep -Fq 'process.env.HEYO_DOCS_SITE_URL' heyo-docs.config.ts

# Folder apps run as the owner's uid, not a user of this image, and `react-router
# build` writes to the project folder: the Vite config's temp file, `build/`,
# the typegen output `.react-router/` and the theme stylesheet under
# `node_modules/.heyo-docs/`. Open up those paths only, not the whole tree.
RUN set -eux; \
    mkdir -p build .react-router node_modules/.heyo-docs node_modules/.vite; \
    chmod 777 . node_modules build .react-router node_modules/.heyo-docs node_modules/.vite

# One image for every box: the start script builds the site from the folder the
# box mounts, then serves it (upstream's own `bun run build` and `bun run start`).
COPY --from=packaging --chmod=0755 start.sh /app/start.sh
ENV HOST=0.0.0.0 PORT=3000
EXPOSE 3000
CMD ["/app/start.sh"]
