# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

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
) -> AsyncIterator[tuple[httpx.AsyncClient, FastAPI]]:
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
        yield client, app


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
    async with household(tmp_path, transport) as (client, _):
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
    async with household(tmp_path, transport) as (client, _):
        assert (await client.get(SETTINGS)).json() == saved.json()
        assert (
            await client.post(f"{SETTINGS}/discover", json=TARGET)
        ).status_code == 200


@pytest.mark.parametrize("decision", ["cancelled", "denied", "expired", "authorized"])
async def test_headless_guided_setup(
    decision: str, tmp_path: Path, transport: PlexTransport
) -> None:
    async with household(tmp_path, transport) as (client, _):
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


async def catalogue(transport: PlexTransport) -> tuple[plex.CatalogueItem, ...]:
    return await plex.fetch_catalogue(
        ACCOUNT_TOKEN,
        CLIENT,
        account_profile_id="700",
        server_id=SERVER.id,
        server_url=ORIGIN,
        library_ids=("1", "2"),
        transport=transport,
    )


async def test_catalogue_paging_and_cap(transport: PlexTransport) -> None:
    entries = await catalogue(transport)
    assert len(entries) == 105
    assert entries[0].rating_key == "42" and entries[101].rating_key == "50"
    assert entries[0].guid == transport.library.title("42").guid
    assert sum(event.action == "catalogue" for event in transport.world.since(0)) == 3
    transport.page_fault = ("1", 0, "oversize")
    with pytest.raises(plex.PlexProbeError, match="exceeds the sync item limit"):
        await catalogue(transport)
    transport.page_fault = ("1", 100, "offset")
    with pytest.raises(plex.PlexProbeError, match="unexpected catalogue page offset"):
        await catalogue(transport)


@pytest.mark.parametrize("latency", [9999, 10_000, 10_001])
async def test_exact_virtual_transport_timeout(
    latency: int, transport: PlexTransport
) -> None:
    clock = transport.world.clock
    transport.latency_ms["identity"] = latency

    async def request():
        if latency < 10_000:
            assert len(await catalogue(transport)) == 105
        else:
            with pytest.raises(plex.PlexProbeError):
                await catalogue(transport)

    task = clock.spawn(request(), name="refresh")
    await clock.advance(9998)
    assert not task.done()
    await clock.advance(2)
    assert task.done() and not clock.parked
    ended = [event for event in transport.world.since(0) if event.action == "identity"][
        -1
    ]
    assert ended.at_ms == min(latency, 10_000)
    assert ended.outcome == ("delivered" if latency < 10_000 else "timeout")


async def test_total_catalogue_deadline(transport: PlexTransport) -> None:
    clock = transport.world.clock
    transport.library = Library(film_count=2000)
    transport.latency_ms["catalogue"] = 9_000
    transport.latency_ms["discover"] = 1_000

    async def request():
        with pytest.raises(plex.PlexProbeError):
            await catalogue(transport)

    task = clock.spawn(request(), name="refresh")
    await clock.advance(119_999)
    assert not task.done()
    await clock.advance(1)
    assert task.done() and not clock.parked
    assert transport.world.since(0)[-1].outcome == "timeout"


async def configure(client: httpx.AsyncClient) -> None:
    saved = await client.put(SETTINGS, json=SELECTION | {"token": ACCOUNT_TOKEN})
    assert saved.status_code == 200


async def test_last_snapshot_until_complete_refresh(
    tmp_path: Path, transport: PlexTransport
) -> None:
    async with household(tmp_path, transport) as (client, _):
        await configure(client)
        sync = "/api/v1/catalogue/sync"
        search = "/api/v1/catalogue?q=Midnight&include_missing=true"
        assert (await client.post(sync)).json() == {"items_seen": 105}
        initial = (await client.get(search)).json()
        assert initial["items"][0]["rating_key"] == "42"
        transport.library.rename("42", "Midnight Voyage")
        transport.library.set_available("42", False)
        transport.page_fault = ("2", 0, "incomplete")
        assert (await client.post(sync)).status_code == 502
        assert (await client.get(search)).json() == initial
        transport.page_fault = None
        assert (await client.post(sync)).json() == {"items_seen": 104}
        assert (await client.get(search)).json()["items"] == [
            initial["items"][0] | {"missing": True}
        ]
        transport.library.set_available("42", True)
        assert (await client.post(sync)).json() == {"items_seen": 105}
        restored = (await client.get(search)).json()
        assert restored["items"] == [initial["items"][0] | {"title": "Midnight Voyage"}]
        transport.online = False
        assert (await client.post(sync)).status_code == 502
        assert (await client.get(search)).json() == restored


async def test_scheduled_tick_blocks_concurrent_manual_sync(
    tmp_path: Path, transport: PlexTransport, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("BEEPCORN_CATALOGUE_SYNC_INTERVAL_SECONDS", "0")
    clock = transport.world.clock
    async with household(tmp_path, transport) as (client, app):
        await configure(client)
        transport.latency_ms["catalogue"] = 500
        job = clock.spawn(app.state.catalogue_refresher.maintain(60), name="scheduled")
        try:
            await clock.advance(59_999)
            assert (await client.get("/api/v1/catalogue")).json()["items"] == []
            await clock.advance(1)
            assert transport.world.since(0)[-1].outcome == "pending"
            conflict = await client.post("/api/v1/catalogue/sync")
            assert conflict.status_code == 409
            await clock.advance(1500)
            assert len((await client.get("/api/v1/catalogue")).json()["items"]) == 40
            assert clock.next_ms == 121_500
        finally:
            job.cancel()
            await asyncio.gather(job, return_exceptions=True)
            await clock.settle()
        assert not clock.parked and clock.next_ms is None


async def test_frozen_poster_and_offline_pdf(
    tmp_path: Path, transport: PlexTransport
) -> None:
    async with household(tmp_path, transport) as (client, _):
        await configure(client)
        title = transport.library.by_alias("film")
        card = await client.post(
            "/api/v1/cards",
            json={
                "target": {
                    "media_key": title.rating_key,
                    "kind": title.kind,
                    "title": title.title,
                    "server_id": SERVER.id,
                }
            },
        )
        assert card.status_code == 201
        card_id = card.json()["id"]
        base = f"/api/v1/cards/{card_id}"
        options = f"{base}/plex-artwork"
        choices = (await client.get(options)).json()
        assert [choice["selected"] for choice in choices] == [True, False]
        selected = f"{options}/{choices[0]['id']}"
        preview = await client.get(selected)
        assert preview.status_code == 200 and preview.content.startswith(b"\x89PNG")
        assert (await client.post(selected)).json()["revision"] == 2
        frozen = f"{base}/design-revisions/2/artwork"
        sheet = {"cards": [{"card_id": card_id, "revision": 2}]}
        pdf = await client.post("/api/v1/print/pdf", json=sheet)
        assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
        transport.library.set_artwork("42", "replaced")
        assert (await client.post(selected)).status_code == 404
        transport.library.set_artwork("42", "missing")
        assert (await client.get(options)).json() == []
        transport.library.set_artwork("42", "malformed")
        invalid = (await client.get(options)).json()[0]["id"]
        assert (await client.post(f"{options}/{invalid}")).status_code == 502
        assert (await client.get(frozen)).content == preview.content
    transport.online = False
    async with household(tmp_path, transport) as (client, _):
        assert (await client.get(options)).status_code == 502
        cursor = transport.world.sequence
        assert (await client.get(frozen)).content == preview.content
        assert (
            await client.post("/api/v1/print/pdf", json=sheet)
        ).content == pdf.content
        assert transport.world.since(cursor) == ()


async def test_restricted_catalogue_and_artwork_stay_in_scope(
    transport: PlexTransport,
) -> None:
    entries = await plex.fetch_catalogue(
        RESTRICTED_TOKEN,
        CLIENT,
        account_profile_id="703",
        server_id=SERVER.id,
        server_url=ORIGIN,
        library_ids=("2",),
        transport=transport,
    )
    assert len(entries) == 4 and all(entry.kind == "series" for entry in entries)
    with pytest.raises(plex.PlexAuthenticationError):
        await plex.fetch_posters(
            RESTRICTED_TOKEN,
            CLIENT,
            account_profile_id="703",
            server_id=SERVER.id,
            server_url=ORIGIN,
            rating_key="42",
            transport=transport,
        )
    with pytest.raises(plex.PlexSelectionError):
        await plex.fetch_catalogue(
            RESTRICTED_TOKEN,
            CLIENT,
            account_profile_id="700",
            server_id=SERVER.id,
            server_url=ORIGIN,
            library_ids=("2",),
            transport=transport,
        )
