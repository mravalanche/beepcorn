# SPDX-License-Identifier: AGPL-3.0-only

import ast
from pathlib import Path

import httpx
import pytest

from beepcorn.app import app, create_app
from dev.living_room import RoomConfig


def test_explicit_room_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BEEPCORN_DATA_DIR", str(tmp_path / "other"))
    room = RoomConfig(tmp_path)
    assert room.data == tmp_path / "household"
    assert room.world == tmp_path / "world"
    assert not room.data.exists() and not room.world.exists()
    for path in (Path("/"), Path("data"), tmp_path / ".."):
        with pytest.raises(ValueError):
            RoomConfig(path)
    for seed in (-1, 2**32, True):
        with pytest.raises(ValueError):
            RoomConfig(tmp_path, seed=seed)


def test_production_imports_stay_independent() -> None:
    for source in Path("src/beepcorn").rglob("*.py"):
        for node in ast.walk(ast.parse(source.read_text())):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            else:
                continue
            assert all(
                name.split(".")[0] not in {"dev", "living_room"} for name in names
            ), source


@pytest.mark.anyio
async def test_normal_app_has_no_room(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("BEEPCORN_LIVING_ROOM", "1")
    monkeypatch.setenv("BEEPCORN_DATA_DIR", str(tmp_path))
    for application in (app, create_app(tmp_path)):
        async with (
            application.router.lifespan_context(application),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=application),
                base_url="https://example.test",
            ) as client,
        ):
            assert not application.state.pairing.ports
            assert not application.state.playback.ports
            assert application.state.plex_transport is None
            schema = (await client.get("/openapi.json")).json()
            assert not any(path.startswith("/room") for path in schema["paths"])
            for route in ("/room", "/room/", "/room/api/v1/snapshot"):
                assert (await client.get(route)).status_code == 404
