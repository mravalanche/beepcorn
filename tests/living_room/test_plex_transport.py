# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest

from beepcorn import auth, plex
from beepcorn.app import create_app
from beepcorn.timing import Timing
from dev.living_room.clock import Clock
from dev.living_room.library import LIBRARIES, PROFILES, SERVER, Library
from dev.living_room.plex_transport import (
    ACCOUNT_TOKEN,
    RESTRICTED_TOKEN,
    SERVER_TOKEN,
    PlexTransport,
)
from dev.living_room.world import Actor, World

pytestmark = pytest.mark.anyio
ORIGIN = SERVER.https_origins[0]
TARGET = {"server_id": SERVER.id, "server_url": ORIGIN}
SELECTION = TARGET | {"library_ids": ["1", "2"]}
SETTINGS = "/api/v1/settings/plex"
PIN = f"{SETTINGS}/sign-in"
CLIENT = "fixture-client"
ATLAS = Path(__file__).parents[2] / "frontend/public/assets/fixture-posters.webp"


@pytest.fixture
def transport() -> PlexTransport:
    return PlexTransport(
        World(Clock(), [Actor(alias="plex", kind="plex")]), Library(), ATLAS
    )


@asynccontextmanager
async def household(
    path: Path, transport: PlexTransport
) -> AsyncIterator[httpx.AsyncClient]:
    clock = transport.world.clock
    app = create_app(
        path,
        plex_transport=transport,
        timing=Timing(clock.monotonic, clock.sleep, clock.timeout),
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="https://beepcorn.test",
            headers={"X-Beepcorn-Request": "1"},
        ) as client,
    ):
        secret = auth.issue_bootstrap_secret(app.state.database)
        if secret is not None:
            response = await client.post(
                "/api/v1/auth/setup",
                json={"mode": "disabled", "bootstrap_secret": secret},
            )
            assert response.status_code == 204
        yield client


async def test_token_scopes_and_identity(transport: PlexTransport) -> None:
    found = await plex.discover(
        ACCOUNT_TOKEN,
        CLIENT,
        server_id=SERVER.id,
        server_url=ORIGIN,
        transport=transport,
    )
    assert found.account_profile_id == PROFILES["account"].id
    assert found.home_profile_ids == tuple(item.id for item in PROFILES.values())
    assert found.servers == (SERVER,) and found.libraries == LIBRARIES
    assert [event.action for event in transport.world.since(0)] == [
        "discover",
        "discover",
        "identity",
        "discover",
        "libraries",
    ]
    limited = await plex.discover(
        RESTRICTED_TOKEN,
        CLIENT,
        server_id=SERVER.id,
        server_url=ORIGIN,
        transport=transport,
    )
    assert limited.account_profile_id == PROFILES["restricted"].id
    assert limited.home_profile_ids is None and limited.libraries == (LIBRARIES[1],)

    transport.identity = "other-server"
    with pytest.raises(plex.PlexSelectionError):
        await plex.discover(
            ACCOUNT_TOKEN,
            CLIENT,
            server_id=SERVER.id,
            server_url=ORIGIN,
            transport=transport,
        )
    assert transport.world.since(0)[-1].outcome == "mismatch"
    with pytest.raises(plex.PlexSelectionError):
        await plex.discover(
            ACCOUNT_TOKEN,
            CLIENT,
            server_id=SERVER.id,
            server_url="https://absent.example.test",
            transport=transport,
        )
    assert transport.world.since(0)[-1].action == "discover"


async def test_only_advertised_credentials_after_identity(
    transport: PlexTransport,
) -> None:
    headers = {"X-Plex-Product": "Beepcorn", "X-Plex-Client-Identifier": CLIENT}
    server = {"X-Plex-Token": SERVER_TOKEN}
    account = {"X-Plex-Token": ACCOUNT_TOKEN}
    sections = f"{ORIGIN}/library/sections"
    resources = "https://clients.plex.tv/api/v2/resources?includeHttps=1"
    async with httpx.AsyncClient(transport=transport, headers=headers) as client:
        assert (await client.get(resources, headers=server)).status_code == 401
        assert (await client.get(resources, headers=account)).status_code == 200
        assert (await client.get(sections, headers=server)).status_code == 401
        assert (
            await client.get(f"{ORIGIN}/identity", headers=account)
        ).status_code == 401
        assert (await client.get(f"{ORIGIN}/identity")).status_code == 200
        assert (await client.get(sections, headers=account)).status_code == 401
        assert (await client.get(sections, headers=server)).status_code == 200
        other = await asyncio.create_task(client.get(sections, headers=server))
        assert other.status_code == 401
        limited = {"X-Plex-Token": RESTRICTED_TOKEN}
        assert (await client.get(resources, headers=limited)).status_code == 200
        assert (await client.get(f"{ORIGIN}/identity")).status_code == 200
        assert (await client.get(sections, headers=server)).status_code == 401
        for url in (
            "http://plex.tv/api/v2/user",
            "https://absent.example.test/api/v2/user",
            "https://plex.tv/api/v2/user?token=canary",
            f"{ORIGIN}/redirect",
            "https://lantern.example.test:99/identity",
        ):
            assert (await client.get(url, headers=account)).status_code == 400
        assert (
            await client.post("https://plex.tv/api/v2/user", headers=account)
        ).status_code == 400
    events = str(transport.world.since(0))
    for value in (
        CLIENT,
        SERVER_TOKEN,
        ACCOUNT_TOKEN,
        RESTRICTED_TOKEN,
        ORIGIN,
        "canary",
    ):
        assert value not in events


async def test_pin_provider_uses_virtual_time(transport: PlexTransport) -> None:
    pin = await plex.create_pin(CLIENT, transport=transport)
    await transport.world.clock.advance(pin.expires_in * 1000 - 1)
    assert (
        await plex.check_pin(CLIENT, pin.id, transport=transport)
    ).status == "pending"
    await transport.world.clock.advance(1)
    assert (
        await plex.check_pin(CLIENT, pin.id, transport=transport)
    ).status == "expired"
    with pytest.raises(ValueError):
        transport.decide_pin("authorized")
    second = await plex.create_pin(CLIENT, transport=transport)
    transport.decide_pin("denied")
    assert (
        await plex.check_pin(CLIENT, second.id, transport=transport)
    ).status == "denied"
    with pytest.raises(ValueError):
        transport.decide_pin("authorized")


async def test_real_settings_discovery_and_save(
    tmp_path: Path, transport: PlexTransport
) -> None:
    async with household(tmp_path, transport) as client:
        preview = await client.post(
            f"{SETTINGS}/discover", json=TARGET | {"token": ACCOUNT_TOKEN}
        )
        assert preview.status_code == 200 and len(preview.json()["libraries"]) == 2
        assert not (await client.get(SETTINGS)).json()["token_configured"]
        saved = await client.put(SETTINGS, json=SELECTION | {"token": ACCOUNT_TOKEN})
        assert saved.status_code == 200
        assert saved.json()["selection"] == SELECTION | {"account_profile_id": "700"}
        for changes, status in [
            ({"token": "canary-token"}, 502),
            ({"server_url": "https://absent.example.test"}, 422),
            ({"token": RESTRICTED_TOKEN}, 422),
        ]:
            failed = await client.put(SETTINGS, json=SELECTION | changes)
            assert failed.status_code == status and "canary-token" not in failed.text
        assert "canary-token" not in str(transport.world.since(0))
    async with household(tmp_path, transport) as client:
        assert (await client.get(SETTINGS)).json() == saved.json()
        assert (
            await client.post(f"{SETTINGS}/discover", json=TARGET)
        ).status_code == 200


@pytest.mark.parametrize("decision", ["cancelled", "denied", "expired", "authorized"])
async def test_headless_guided_setup(
    decision: str, tmp_path: Path, transport: PlexTransport
) -> None:
    async with household(tmp_path, transport) as client:
        # Exercise the app directly without visiting its external sign-in link.
        start = await client.post(PIN)
        assert start.status_code == 201
        attempt = start.json()["id"]
        url = f"{PIN}/{attempt}"
        if decision == "cancelled":
            assert (await client.delete(url)).status_code == 200
        elif decision == "expired":
            await transport.world.clock.advance(start.json()["expires_in"] * 1000)
        elif decision == "authorized":
            transport.decide_pin("authorized")
        else:
            transport.decide_pin("denied")
        status = await client.post(f"{url}/check")
        assert status.json() == {"id": attempt, "status": decision}
        saved = await client.put(SETTINGS, json=SELECTION | {"sign_in_id": attempt})
        assert saved.status_code == (200 if decision == "authorized" else 409)
        assert (await client.get(SETTINGS)).json()["token_configured"] is (
            decision == "authorized"
        )
        assert ACCOUNT_TOKEN not in saved.text
        assert ACCOUNT_TOKEN not in str(transport.world.since(0))
