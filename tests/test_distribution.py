# SPDX-License-Identifier: AGPL-3.0-only

from pathlib import Path

import httpx
import pytest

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
        assert (await client.get("/api/v1/cards")).status_code == 403
        assert (await client.get("/api/v1/not-a-route")).status_code == 404
