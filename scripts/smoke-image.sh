#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
set -euo pipefail

if [[ $# -ne 1 ]]; then
  printf 'Usage: %s IMAGE\n' "$0" >&2
  exit 2
fi

container=$(docker create --pull never --network none -e BEEPCORN_LIVING_ROOM=1 -e ROOM_FIXTURE=family -- "$1")

cleanup() {
  local status=$?
  if (( status != 0 )); then
    docker logs "$container" >&2 || true
  fi
  docker rm -f "$container" >/dev/null || true
}
trap cleanup EXIT
docker start "$container" >/dev/null

docker exec -i "$container" python - <<'PY'
import io
import json
import os
import re
import tarfile
import time
from importlib.util import find_spec
from pathlib import Path, PurePosixPath
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, build_opener

assert os.getuid() != 0, "The container runs as root"
assert find_spec("dev") is None and find_spec("living_room") is None
assert not Path("/app/dashboard").exists()
for asset in Path("/app/web").rglob("*"):
    if asset.is_file():
        data = asset.read_bytes()
        for marker in (b"/room/api/", b"Virtual Living Room", b"room-ha-token", b"room-catalogue"):
            assert marker not in data, asset
client = build_opener(ProxyHandler({}))
base_url = "http://127.0.0.1:8000"
deadline = time.monotonic() + 30

while True:
    try:
        with client.open(base_url + "/health", timeout=2) as response:
            assert json.load(response) == {"status": "ok"}
        break
    except (URLError, TimeoutError):
        if time.monotonic() >= deadline:
            raise
        time.sleep(0.25)

with client.open(base_url + "/") as response:
    html = response.read().decode()
    assert response.headers.get_content_type() == "text/html"
    assert '<div id="root">' in html and "<title>Beepcorn</title>" in html
    script = re.search(r'<script[^>]+src="(/assets/[^"]+\.js)"', html)
    assert script, "The SPA is missing its built JavaScript"
with client.open(base_url + script[1]) as response:
    assert response.read(), "The built JavaScript could not be served"

for path, mime in (
    ("/favicon.ico", "image/vnd.microsoft.icon"),
    ("/assets/icons/favicon.svg", "image/svg+xml"),
    ("/assets/icons/favicon-32.png", "image/png"),
    ("/assets/icons/apple-touch-icon.png", "image/png"),
    ("/assets/site.webmanifest", "application/manifest+json"),
):
    assert f'href="{path}"' in html, path
    with client.open(base_url + path) as response:
        assert response.headers.get_content_type() == mime, path
        assert response.read(), path
for size in (192, 512):
    with client.open(f"{base_url}/assets/icons/icon-{size}.png") as response:
        assert response.headers.get_content_type() == "image/png"
        assert response.read()

for route in ("/pair", "/print", "/settings", "/cards/1/design"):
    with client.open(base_url + route) as response:
        assert response.read().decode() == html

with client.open(base_url + "/openapi.json") as response:
    paths = json.load(response)["paths"]
    assert not any(path.startswith("/room") for path in paths)
    assert "post" in paths["/api/v1/play"]
    assert {"get", "put"} <= paths["/api/v1/settings/playback"].keys()
try:
    client.open(base_url + "/api/v1/settings/playback")
except HTTPError as error:
    assert error.code == 403
else:
    raise AssertionError("Unclaimed playback preferences were exposed")

for route in ("/room", "/room/", "/room/api/v1/health", "/room/api/v1/snapshot", "/room/api/v1/access"):
    try:
        client.open(base_url + route)
    except HTTPError as error:
        assert error.code == 404
    else:
        raise AssertionError("Development route exposed")

from beepcorn.cards import DesignSpec
from beepcorn.pdf_render import PrintableCard, render_pdf
from beepcorn.sheet_geometry import Size, layout_sheet

cards = [
    PrintableCard("Orbit", "film", DesignSpec(template="branded", font=font), None)
    for font in ("fredoka", "dm-sans")
]
assert render_pdf(cards, layout_sheet(Size(58, 87))).startswith(b"%PDF-")

with client.open(base_url + "/license") as response:
    license_text = response.read()
    assert b"GNU AFFERO GENERAL PUBLIC LICENSE" in license_text

with client.open(base_url + "/source") as response:
    assert response.headers.get_content_type() == "application/gzip"
    source = io.BytesIO(response.read())
with tarfile.open(fileobj=source, mode="r:gz") as archive:
    files = {PurePosixPath(member.name): member for member in archive if member.isfile()}
    expected = {
        "Dockerfile", "LICENSE", "pyproject.toml", "uv.lock",
        "README.md", "CONTRIBUTING.md", "docs/api.md", "docs/install.md",
        "docs/using-beepcorn.md", "docs/plex-setup.png", "docs/playback-confirmation.png",
        "frontend/src/playback/PlayDialog.tsx", "src/beepcorn/playback_api.py",
        "src/beepcorn/migrations/versions/0012_playback_settings.py",
        "frontend/package-lock.json", "frontend/src/main.tsx",
        "src/beepcorn/app.py", "src/beepcorn/migrations/env.py",
        "scripts/prepare-print-fonts.py", "frontend/src/ui/brand-mark.svg",
        "dev/living_room/host.py", "dev/living_room/presets/slow-wake.json",
        "dev/living_room/Caddyfile", "frontend/room/Dashboard.tsx",
        "frontend/room/e2e/trust.py", "scripts/living-room",
        "scripts/generate-icons.py", "frontend/public/favicon.ico",
        "scripts/smoke-browser.sh", "scripts/smoke-browser.mjs",
        "src/beepcorn/fonts/LICENSE-dm-sans.txt", "src/beepcorn/fonts/LICENSE-fredoka.txt",
    }
    missing = {name for name in expected if PurePosixPath(name) not in files}
    assert not missing, f"Missing source files: {sorted(missing)}"
    for path in files:
        assert path.parts[0] != "data", path
        assert not {".git", ".venv", ".uv-cache", "node_modules"}.intersection(path.parts), path
        assert path.parts[:2] not in {
            ("frontend", "dist"),
            ("frontend", "dist-room"),
            ("frontend", "storybook-static"),
            ("frontend", "playwright-report"),
            ("frontend", "test-results"),
        }, path
        assert not path.name.startswith(".env"), path
        assert path.suffix not in {".db", ".db-shm", ".db-wal", ".key", ".pem"}, path
        assert path not in (PurePosixPath("design/dark.png"), PurePosixPath("design/light.png"))
    archived_license = archive.extractfile(files[PurePosixPath("LICENSE")])
    assert archived_license is not None and archived_license.read() == license_text

print("Image smoke passed: non-root, health, SPA, PDF, licence and public source archive.")
PY
