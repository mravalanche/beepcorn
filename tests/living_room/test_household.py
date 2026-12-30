# SPDX-License-Identifier: AGPL-3.0-only

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

import httpx
import pytest
from pydantic import SecretStr
from test_host import GUARD, ORIGIN, isolated  # noqa: F401
from test_plex_transport import ATLAS

from beepcorn.playback_policy import PlaybackOverrides
from dev.living_room import RoomConfig
from dev.living_room import scenario as s
from dev.living_room.devices import operate
from dev.living_room.host import Room, create_host
from dev.living_room.household import Household, HouseholdError

pytestmark = pytest.mark.anyio


@asynccontextmanager
async def home(
    path: Path, fixture: Literal["clean", "family"] = "family"
) -> AsyncIterator[tuple[Household, httpx.AsyncClient]]:
    room = Room(RoomConfig(path, fixture=fixture), ATLAS)
    app = create_host(room)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url=ORIGIN, headers=GUARD
        ) as browser,
    ):
        assert room.household is not None
        yield room.household, browser


async def test_family_bootstrap_login_and_physical_cards(tmp_path: Path) -> None:
    async with home(tmp_path) as (house, browser):
        room = house.room
        assert house.password
        assert (await browser.get("/api/v1/cards")).status_code == 401
        login = await browser.post(
            "/api/v1/auth/login", json={"password": house.password.get_secret_value()}
        )
        assert login.status_code == 204
        assert set(house.destinations) == {"lounge", "study"}
        assert set(house.readers) == {"desk", "hall", "phone", "den"}
        assert set(house.cards) == {"film", "series"}
        cards = (await browser.get("/api/v1/cards")).json()
        assert [item["target"]["media_key"] for item in cards] == ["42", "50"]
        assert all(
            item["paired"] and item["current_design"]["has_artwork"] for item in cards
        )
        assert room.readers.props["spare"].content is None
        assert all(not slot.card for slot in room.readers.slots.values())
        assert all(not television.tv.power for television in room.televisions.values())
        events = room.world.since(0)
        assert sum(e.action == "write" and e.outcome == "applied" for e in events) == 2
        assert not any(e.action == "start" for e in events)
        assert house.password.get_secret_value() not in str(events)
        with pytest.raises(HouseholdError, match="already claimed"):
            await house.seed()
        await room.ingress.present("hall", "film")
        await room.world.clock.settle()
        await room.ingress.present("den", "series")
        await room.world.clock.settle()
        lounge = room.sessions.current("lounge")
        study = room.sessions.current("study")
        assert lounge and lounge.profile_id == "702" and lounge.media_key == "42"
        assert study and study.profile_id == "701" and study.media_key == "511"


async def test_clean_claim_limited_catalogue_and_alias_updates(tmp_path: Path) -> None:
    async with home(tmp_path, "clean") as (house, browser):
        assert (await browser.get("/api/v1/auth/status")).json()["mode"] == "unclaimed"
        assert not house.cards and house.password is None
        with pytest.raises(HouseholdError, match="403"):
            await house.execute(s.Local(at_ms=0, op="connect_ha"))
        await house.execute(s.Claim(at_ms=0, op="claim", mode="disabled"))
        with pytest.raises(HouseholdError):
            await house.login()
        await house.execute(s.Local(at_ms=0, op="connect_ha"))
        await house.execute(
            s.ConnectPlex(
                at_ms=0, op="connect_plex", account="restricted", libraries="series"
            )
        )
        await house.execute(s.Local(at_ms=0, op="refresh"))
        missing = s.CreateCard(at_ms=0, op="create_card", card="other", title="film")
        with pytest.raises(HouseholdError, match="absent"):
            await house.execute(missing)
        await house.execute(
            s.ConnectPlex(at_ms=0, op="connect_plex", libraries="films")
        )
        await house.execute(s.Local(at_ms=0, op="refresh"))
        card = s.CreateCard(at_ms=0, op="create_card", card="other", title="remake")
        await house.execute(card)
        with pytest.raises(HouseholdError, match="Duplicate"):
            await house.execute(card)
        await house.execute(
            s.Defaults(
                at_ms=0,
                op="defaults",
                preferences=s.RecordedPreferences(confirmation_seconds=7),
            )
        )
        await house.execute(
            s.Overrides(
                at_ms=0,
                op="overrides",
                card="other",
                overrides=PlaybackOverrides(film_start="resume"),
            )
        )
        saved = (await browser.get(f"/api/v1/cards/{house.cards['other']}")).json()
        assert saved["target"]["media_key"] == "44"
        assert saved["playback_overrides"]["film_start"] == "resume"
        assert (await browser.get("/api/v1/settings/playback")).json()[
            "confirmation_seconds"
        ] == 7
        destination = s.Destination(at_ms=0, op="save_destination", room="study")
        await house.execute(destination)
        await house.execute(destination)
        await house.execute(
            s.Configure(
                at_ms=0,
                op="save_reader",
                reader="desk",
                role="both",
                profile="sam",
                room="study",
            )
        )
        with pytest.raises(HouseholdError, match="409"):
            await house.execute(
                s.Destination(at_ms=0, op="delete_destination", room="study")
            )
        reader = house.readers["desk"]
        await house.execute(
            s.Configure(at_ms=0, op="save_reader", reader="desk", role="programming")
        )
        assert reader == house.readers["desk"]
        await house.execute(
            s.Destination(at_ms=0, op="delete_destination", room="study")
        )
        await house.execute(s.ReaderIntent(at_ms=0, op="delete_reader", reader="desk"))
        await house.execute(s.CardIntent(at_ms=0, op="delete_card", card="other"))
        assert not house.readers and not house.cards and not house.destinations


async def test_web_confirmation_requires_fresh_explicit_intent(tmp_path: Path) -> None:
    async with home(tmp_path) as (house, _):
        first = s.WebPlay(op="play", reader="desk", card="film")
        change = s.WebPlay(op="play", reader="hall", card="series")
        approve = s.WebPlay(op="approve_switch", reader="hall", card="series")
        assert await house.execute(first) == "submitted"
        with pytest.raises(HouseholdError):
            await house.execute(approve)
        for _ in range(2):
            assert await house.execute(change) == "confirm"
        await house.room.world.clock.advance(5000)
        assert await house.execute(approve) == "unavailable"
        assert await house.execute(change) == "confirm"
        await house.room.stop()
        await house.room.start()
        with pytest.raises(HouseholdError):
            await house.execute(approve)
        assert await house.execute(change) == "confirm"
        assert await house.execute(approve) == "submitted"
        with pytest.raises(HouseholdError):
            await house.execute(approve)
        stream = house.room.sessions.current("lounge")
        assert stream and stream.profile_id == "702" and stream.media_key == "515"


async def test_reader_confirmation_retry_cancel_and_phone(tmp_path: Path) -> None:
    async with home(tmp_path) as (house, _):
        room = house.room
        desk = room.ingress
        await house.execute(
            s.Pair(
                at_ms=0, op="pair", reader="desk", cards=("series",), method="writer"
            )
        )
        await desk.present("desk", "film")
        await room.world.clock.settle()
        assert await house.pairing("desk") == "confirm"
        await house.execute(
            s.ReaderIntent(at_ms=0, op="confirm_pairing", reader="desk")
        )
        assert await house.pairing("desk") == "verify"
        await desk.lift("desk")
        assert await house.pairing("desk") == "mismatch"
        await house.execute(s.ReaderIntent(at_ms=0, op="retry_pairing", reader="desk"))
        assert await house.pairing("desk") == "present"
        await house.execute(s.ReaderIntent(at_ms=0, op="cancel_pairing", reader="desk"))
        assert await house.pairing("desk") == "cancelled"
        await house.execute(
            s.Pair(
                at_ms=0, op="pair", reader="phone", cards=("series",), method="phone"
            )
        )
        await desk.present("phone", "spare")
        assert await house.pairing("phone") == "phone"
        await desk.lift("phone")
        await operate(room, s.Placement(op="phone", reader="phone", card="spare"))
        await desk.present("phone", "spare")
        await room.world.clock.settle()
        assert await house.pairing("phone") == "complete"
        assert not room.sessions.current("lounge")


async def test_internal_client_honours_the_guard_and_hides_sign_in(
    tmp_path: Path,
) -> None:
    room = Room(RoomConfig(tmp_path), ATLAS)
    password = SecretStr("fixture-sign-in-canary")
    house = Household(
        room, create_host(room), origin="https://wrong.example.test", password=password
    )
    try:
        with pytest.raises(HouseholdError, match="403") as error:
            await house.login()
        assert password.get_secret_value() not in str(error.value)
        with pytest.raises(HouseholdError, match="403"):
            await house.execute(
                s.Destination(at_ms=0, op="save_destination", room="study")
            )
        assert not house.destinations
    finally:
        await house.close()
        assert room.household
        await room.household.close()
        await room.world.clock.close()
