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


def test_production_compose_and_source_do_not_select_dev_code() -> None:
    compose = Path("compose.yaml").read_text()
    assert "living_room" not in compose and "ROOM_" not in compose
    for source in Path("frontend/src").rglob("*"):
        if source.suffix in (".tsx", ".ts", ".css") and ".test." not in source.name:
            assert "/room/" not in source.read_text(), source


def test_distribution_gate_rejects_dynamic_chunks_and_wheel_leaks(
    tmp_path: Path,
) -> None:
    import runpy
    import zipfile

    check = runpy.run_path("scripts/check-production.py")
    (tmp_path / "index.html").write_text("Household")
    chunk = tmp_path / "lazy.js"
    chunk.write_text("fetch('/room/api/v1/snapshot')")
    with pytest.raises(ValueError, match="lazy.js"):
        check["frontend"](tmp_path)
    wheel = tmp_path / "beepcorn-0.1.0-py3-none-any.whl"
    with zipfile.ZipFile(wheel, "w") as package:
        package.writestr("beepcorn/app.py", "")
        package.writestr("dev/living_room/__init__.py", "")
    with pytest.raises(ValueError, match="wheel entry"):
        check["wheel"](wheel)


def test_launcher_pins_local_socket_and_ignores_remote_context(tmp_path: Path) -> None:
    import subprocess

    stub = tmp_path / "docker"
    stub.write_text("""#!/bin/bash
set -eu
[[ -z ${DOCKER_CONTEXT:-} && -z ${DOCKER_HOST:-} ]]
[[ $1 == --host && ( $2 == unix:///var/run/docker.sock || $2 == unix:///run/user/$UID/docker.sock ) ]]
[[ $3 == version ]]
""")
    stub.chmod(0o700)
    subprocess.run(
        ["bash", "-eu", "-c", "source scripts/room-engine.sh; engine version"],
        env={
            "PATH": f"{tmp_path}:/usr/bin:/bin",
            "HOME": str(tmp_path),
            "DOCKER_CONTEXT": "external",
            "DOCKER_HOST": "ssh://unavailable.invalid",
        },
        check=True,
        timeout=5,
    )


def test_smoke_requires_local_launcher_status_before_claim(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import subprocess

    from dev.living_room import smoke

    calls = []

    def reject(command: list[str], **kwargs: object) -> None:
        calls.append(command)
        assert kwargs["check"]
        raise subprocess.CalledProcessError(1, command)

    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setattr(subprocess, "run", reject)
    with pytest.raises(subprocess.CalledProcessError):
        smoke.main()
    assert calls == [["./scripts/living-room", "status"]]
