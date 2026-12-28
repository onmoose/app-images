#!/bin/sh
# Start the proxy, which starts the app. The proxy owns the launch token
# exchange, so nothing here needs a secret.
set -eu

# The brain always injects the public URL. The fallback keeps a bare
# `docker run` working, with the app advertising its own container address.
export MOOSE_APP_URL="${MOOSE_APP_URL:-http://127.0.0.1:3080}"

# An OpenAI-compatible provider from DSH_CUSTOM_BASE_URL, _MODEL and _API_KEY (see
# custom-provider.mjs). A failure here must not keep the app from starting. dsh cannot
# send a request with no key, so a server that needs none gets this word as its key.
node /opt/moose/custom-provider.mjs || echo "warning: the OpenAI-compatible provider could not be set up" >&2
if [ -n "${DSH_CUSTOM_BASE_URL:-}" ] && [ -z "${DSH_CUSTOM_API_KEY:-}" ]; then
  export DSH_CUSTOM_API_KEY=no-key
fi

exec node /opt/moose/server.mjs
