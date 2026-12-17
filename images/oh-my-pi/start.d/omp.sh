#!/bin/bash
# Print the baked version, and fail if the binary does not run. The base's page
# answers whether or not a CLI is present, so this line is what the image probe
# waits for (upstream.yml probe.log).
set -euo pipefail

echo "oh-my-pi $(omp --version) is installed"
