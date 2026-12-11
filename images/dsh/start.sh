#!/bin/sh
# Start the proxy, which starts the app. The proxy owns the launch token
# exchange, so nothing here needs a secret.
set -eu

# The brain always injects the public URL. The fallback keeps a bare
# `docker run` working, with the app advertising its own container address.
export MOOSE_APP_URL="${MOOSE_APP_URL:-http://127.0.0.1:3080}"

exec node /opt/moose/server.mjs
