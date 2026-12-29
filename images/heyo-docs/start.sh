#!/bin/sh
# Build the docs site from the content folder, then serve it. The production
# build reads the folder once, so a page added later shows after a restart.
set -eu
cd /app/docs
bun run build
NODE_ENV=production exec bun run start
