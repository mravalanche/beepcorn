# SPDX-License-Identifier: AGPL-3.0-only

import socket
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select
from test_plex_transport import ATLAS, SELECTION

from beepcorn.auth import issue_bootstrap_secret
from beepcorn.settings import settings_table
from dev.living_room import RoomConfig
from dev.living_room.ha_peer import HA_TOKEN, HA_URL
from dev.living_room.host import (
    BLOCKED,
    PLEX,
    SETTINGS,
    Room,
    check_environment,
    create_host,
)
from dev.living_room.plex_transport import ACCOUNT_TOKEN

pytestmark = pytest.mark.anyio
ORIGIN = "https://localhost:8443"
GUARD = {"X-Beepcorn-Request": "1", "Origin": ORIGIN}
HA = {"home_assistant_url": HA_URL, "home_assistant_token": HA_TOKEN}
CHECK = SETTINGS + "/home-assistant/check"


@pytest.fixture(autouse=True)
def isolated(monkeypatch: pytest.MonkeyPatch):
    for key in BLOCKED:
        monkeypatch.delenv(key, raising=False)
        monkeypatch.delenv(key.lower(), raising=False)


@asynccontextmanager
async def host_client(path: Path) -> AsyncIterator[tuple[Room, httpx.AsyncClient]]:
    room = Room(RoomConfig(path), ATLAS)
    host = create_host(room)
    async with (
        host.router.lifespan_context(host),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=host), base_url=ORIGIN, headers=GUARD
        ) as client,
    ):
        assert room.app
        assert (await client.get(SETTINGS)).status_code == 403
        secret = issue_bootstrap_secret(room.app.state.database)
        assert (
            await client.post(
                "/api/v1/auth/setup",
                json={"mode": "disabled", "bootstrap_secret": secret},
            )
        ).status_code == 204
        yield room, client
    assert room.app is None and not room.world.clock.parked


async def test_host_claim_discovery_and_scheduled_refresh(tmp_path: Path) -> None:
    async with host_client(tmp_path) as (room, client):
        for path in (
            "/docs",
            "/docs/oauth2-redirect",
            "/redoc",
            "/room/docs",
            "/room/redoc",
        ):
            assert (await client.get(path)).status_code == 404
        schema = (await client.get("/openapi.json")).json()
        assert schema["info"]["title"] == "Beepcorn"
        assert (await client.post(PLEX + "/sign-in")).status_code == 404
        saved = await client.patch(SETTINGS, json=HA)
        assert saved.status_code == 200 and HA_TOKEN not in saved.text
        checked = await client.post(CHECK)
        assert checked.status_code == 200 and HA_TOKEN not in checked.text
        assert "desk" in [d["id"] for d in checked.json()["devices"]]
        result = await client.put(PLEX, json=SELECTION | {"token": ACCOUNT_TOKEN})
        assert result.status_code == 200 and ACCOUNT_TOKEN not in result.text
        assert not (await client.get("/api/v1/catalogue")).json()["items"]
        await room.world.clock.advance(3600000)
        assert len((await client.get("/api/v1/catalogue")).json()["items"]) == 40


async def test_no_external_origin_credentials_or_poisoned_discovery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with host_client(tmp_path) as (room, client):
        assert room.app
        attempts = []

        def blocked(*args, **kwargs):
            attempts.append("unexpected")
            raise OSError("No outbound access")

        monkeypatch.setattr(socket, "getaddrinfo", blocked)
        monkeypatch.setattr(socket.socket, "connect", blocked)
        for body in (
            {"home_assistant_url": "https://canary.invalid"},
            {"home_assistant_token": "canary"},
        ):
            response = await client.patch(SETTINGS, json=body)
            assert response.status_code == 422 and "canary" not in response.text
        for path in (PLEX, PLEX + "/discover"):
            for body in ({"server_url": "https://canary.invalid"}, {"token": "canary"}):
                response = await client.request(
                    "PUT" if path == PLEX else "POST", path, json=body
                )
                assert response.status_code == 422 and "canary" not in response.text
        assert (
            await client.patch(
                SETTINGS,
                content=b'{"home_assistant_url":"canary","home_assistant_url":null}',
            )
        ).status_code == 422
        assert (await client.patch(SETTINGS, content=b"x" * 16385)).status_code == 413
        with room.app.state.database.begin() as db:
            assert not db.execute(select(settings_table)).all()
            db.execute(
                settings_table.insert(),
                [
                    {"name": "home_assistant_url", "value": "https://canary.invalid"},
                    {"name": "home_assistant_token", "value": HA_TOKEN},
                ],
            )
        for response in (await client.post(CHECK), await client.get(SETTINGS)):
            assert response.status_code == 409 and "canary" not in response.text
        assert not attempts and room.peer.connections == 0


@pytest.mark.parametrize("name", [*BLOCKED, "http_proxy", "https_proxy"])
async def test_ambient_integration_overrides_refused(
    name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(name, "canary")
    with pytest.raises(RuntimeError, match="overrides") as failure:
        check_environment()
    assert "canary" not in str(failure.value)
