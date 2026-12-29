#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
set -euo pipefail

if [[ $# -ne 1 ]]; then
  printf 'Usage: %s IMAGE\n' "$0" >&2
  exit 2
fi

# Use a new private container with no host ports or persistent volume.
app=$(docker run --pull never --network none --detach -- "$1")
trap 'docker rm -f "$app" >/dev/null' EXIT
docker exec "$app" python -c '
from time import sleep
from urllib.request import urlopen
for attempt in range(60):
    try:
        with urlopen("http://127.0.0.1:8000/health", timeout=1) as response:
            assert response.status == 200
            break
    except OSError:
        sleep(0.5)
else:
    raise SystemExit("Timed out waiting for the test container.")
'
# Only the isolated browser process receives the disposable setup value.
docker exec "$app" python -m beepcorn.auth |
  docker run --pull never --rm -i --network "container:$app" --shm-size=256m \
    -v "$PWD/frontend/node_modules:/work/node_modules:ro" \
    -v "$PWD/scripts/smoke-browser.mjs:/work/smoke-browser.mjs:ro" \
    -w /work mcr.microsoft.com/playwright:v1.58.2-noble node smoke-browser.mjs
