# SPDX-License-Identifier: AGPL-3.0-only

from io import BytesIO
from pathlib import Path
from shutil import copyfile, copytree
from xml.etree import ElementTree

import httpx
import pytest
from PIL import Image
from PIL.IcoImagePlugin import IcoImageFile

from beepcorn.app import create_app


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.mark.anyio
async def test_package_serves_app_and_source_before_setup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    web = tmp_path / "web"
    (web / "assets").mkdir(parents=True)
    (web / "notices").mkdir()
    (web / "index.html").write_text("<title>Fixture app</title>")
    (web / "assets/app.js").write_text("export {};")
    (web / "notices/Font.txt").write_text("Fixture notice")
    archive = tmp_path / "fixture-source.tar.gz"
    archive.write_bytes(b"fixture archive")
    license_file = tmp_path / "LICENSE"
    license_file.write_text("Fixture licence")
    monkeypatch.setenv("BEEPCORN_WEB_DIR", str(web))
    monkeypatch.setenv("BEEPCORN_SOURCE_ARCHIVE", str(archive))
    monkeypatch.setenv("BEEPCORN_LICENSE_FILE", str(license_file))
    monkeypatch.setenv("ROOM_FIXTURE", "family")
    monkeypatch.setenv("BEEPCORN_LIVING_ROOM", "1")
    app = create_app(tmp_path / "data")

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="https://beepcorn.test"
        ) as client,
    ):
        for route in (
            "/",
            "/cards",
            "/cards/1/design",
            "/pair",
            "/library",
            "/sign-in",
            "/activity",
        ):
            result = await client.get(route)
            assert result.status_code == 200
            assert result.text == "<title>Fixture app</title>"
        for route in ("/room", "/room/", "/room/api/v1/health", "/room/api/v1/events"):
            assert (await client.get(route)).status_code == 404
        assert (await client.post("/room/api/v1/access", json={})).status_code == 404
        assert (await client.get("/assets/app.js")).text == "export {};"
        assert (await client.get("/notices/Font.txt")).text == "Fixture notice"
        assert (await client.get("/license")).text == "Fixture licence"
        result = await client.get("/source")
        assert result.status_code == 200
        assert result.content == b"fixture archive"
        assert "attachment" in result.headers["content-disposition"]
        assert (await client.get("/source/LICENSE")).status_code == 404
        assert (await client.get("/cards/missing/design")).status_code == 404
        assert (await client.get("/favicon.ico")).status_code == 404
        assert (await client.get("/api/v1/cards")).status_code == 403
        assert (await client.get("/api/v1/not-a-route")).status_code == 404


@pytest.mark.anyio
async def test_browser_icons_before_setup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    frontend = Path(__file__).resolve().parents[1] / "frontend"
    web = copytree(frontend / "public", tmp_path / "web")
    copyfile(frontend / "index.html", web / "index.html")
    (web / "private.txt").write_text("Not a public asset")
    monkeypatch.setenv("BEEPCORN_WEB_DIR", str(web))
    app = create_app(tmp_path / "data")

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="https://beepcorn.test"
        ) as client,
    ):
        html = (await client.get("/cards/123/design")).raise_for_status().text
        for path in ("/private.txt", "/assets/icons/missing.png", "/cards/favicon.ico"):
            assert (await client.get(path)).status_code == 404

        async def asset(
            path: str, mime: str, *, in_html: bool = True
        ) -> httpx.Response:
            if in_html:
                assert f'href="{path}"' in html
            response = (await client.get(path)).raise_for_status()
            assert response.headers["content-type"] == mime
            return response

        ico = await asset("/favicon.ico", "image/vnd.microsoft.icon")
        with Image.open(BytesIO(ico.content)) as image:
            assert isinstance(image, IcoImageFile)
            assert image.ico.sizes() == {(16, 16), (32, 32), (48, 48)}
            for size in image.ico.sizes():
                image.ico.getimage(size).load()

        svg = await asset("/assets/icons/favicon.svg", "image/svg+xml")
        assert (
            ElementTree.fromstring(svg.content).tag == "{http://www.w3.org/2000/svg}svg"
        )
        manifest = await asset("/assets/site.webmanifest", "application/manifest+json")
        icons = {icon["sizes"]: icon for icon in manifest.json()["icons"]}
        assert set(icons) == {"192x192", "512x512"}
        for name, side in (
            ("favicon-32", 32),
            ("apple-touch-icon", 180),
            ("icon-192", 192),
            ("icon-512", 512),
        ):
            path = f"/assets/icons/{name}.png"
            if side >= 192:
                icon = icons[f"{side}x{side}"]
                assert icon["src"] == path
                assert icon["type"] == "image/png"
            png = await asset(path, "image/png", in_html=side < 192)
            with Image.open(BytesIO(png.content)) as image:
                assert image.format == "PNG"
                assert image.size == (side, side)
                if side == 180:
                    assert image.mode == "RGB"
                image.load()
