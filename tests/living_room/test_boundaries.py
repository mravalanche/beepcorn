# SPDX-License-Identifier: AGPL-3.0-only
"""J4–J6. Require positive evidence before switching playback or replacing a tag."""

from pathlib import Path

import pytest
from test_host import isolated  # noqa: F401
from test_household import home
from test_matrix import bound, effects, fault, starts, trace
from test_races import defaults

from beepcorn.playback_api import Outcome
from dev.living_room import scenario as s
from dev.living_room.devices import operate
from dev.living_room.projection import project

pytestmark = pytest.mark.anyio


@pytest.mark.parametrize(
    "change",
    ["reader", "destination", "card", "profile", "session", "physical", "replay"],
)
async def test_j4_web_approval_is_scoped_and_one_use(
    tmp_path: Path, change: str
) -> None:
    async with home(tmp_path) as (house, browser):
        room = house.room
        assert house.password
        login = await browser.post(
            "/api/v1/auth/login", json={"password": house.password.get_secret_value()}
        )
        assert login.status_code == 204
        lounge = room.lifecycle.manual_start("lounge", "702", "42", "42")
        study = room.lifecycle.manual_start("study", "700", "42", "42")

        async def play(**changes: object) -> Outcome:
            body = {
                "reader_id": house.readers["desk"],
                "card_id": house.cards["series"],
            } | changes
            response = await browser.post("/api/v1/play", json=body)
            assert response.status_code == 200
            return Outcome.model_validate(response.json())

        candidate = await play()
        assert candidate.outcome == "confirm" and candidate.confirmation
        approval = str(candidate.confirmation)
        altered: dict[str, object] = {}
        if change == "reader":
            altered["reader_id"] = house.readers["hall"]
        elif change == "destination":
            altered["reader_id"] = house.readers["den"]
        elif change == "card":
            altered["card_id"] = house.cards["film"]
        elif change == "profile":
            await house.execute(
                s.Configure(
                    at_ms=0,
                    op="save_reader",
                    reader="desk",
                    role="both",
                    room="lounge",
                    profile="sam",
                )
            )
        elif change == "session":
            lounge = room.lifecycle.manual_start("lounge", "702", "42", "42")
        elif change == "physical":
            await room.ingress.present("desk", "series")
            await room.world.clock.settle()
            assert room.ingress.cues[-1].cue == "confirm" and not starts(room)
        else:
            assert (await play(confirmation=approval)).outcome == "submitted"
        assert (await play(confirmation=approval, **altered)).outcome == "unavailable"
        await room.world.clock.advance(5001)
        assert room.sessions.current("study") == study and not starts(room, "study")
        if change == "replay":
            assert starts(room) == ["attempt", "accepted"]
            current = room.sessions.current("lounge")
            assert (
                current and current.profile_id == "701" and current.status == "playing"
            )
        else:
            assert room.sessions.current("lounge") == lounge and not starts(room)


@pytest.mark.parametrize(
    "prop", ["unknown", "blank", "disabled", "unreadable", "removed", "unverified"]
)
async def test_j5_invalid_or_unbound_physical_cards(tmp_path: Path, prop: str) -> None:
    async with home(tmp_path) as (house, _):
        room = house.room
        clock = room.world.clock
        card = prop
        if prop == "removed":
            await house.execute(s.CardIntent(at_ms=0, op="delete_card", card="film"))
            card = "film"
            assert len(bound(room)) == 1
        elif prop == "unverified":
            card = "spare"
            await house.execute(
                s.Pair(
                    at_ms=0, op="pair", reader="desk", method="writer", cards=("film",)
                )
            )
            await room.ingress.present("desk", card)
            await clock.advance(501)
            assert await house.pairing("desk") == "verify"
            await house.execute(
                s.ReaderIntent(at_ms=0, op="cancel_pairing", reader="desk")
            )
            await clock.advance(500)
            await room.ingress.report("desk")
            await clock.settle()
            assert not room.ingress.cues
            await room.ingress.lift("desk")
            assert len(bound(room)) == 2
        if prop in ("removed", "unverified"):
            sticker = next(c for c in project(room).cards if c.alias == card)
            assert sticker.binding == "unpaired" and sticker.sticker == "written"
        saved = bound(room)
        await room.ingress.present("desk", card)
        await clock.settle()
        await room.ingress.report("desk")
        await clock.advance(50001)
        valid_id = prop in ("unknown", "removed", "unverified")
        assert [cue.cue for cue in room.ingress.cues if cue.outcome == "delivered"] == (
            ["read", "unknown_tag"] if valid_id else []
        )
        assert bound(room) == saved and not starts(room)
        assert (
            not room.sessions.current("lounge")
            and not room.televisions["lounge"].tv.power
        )
        await room.ingress.lift("desk")
        await room.ingress.present("desk", "series")
        await clock.settle()
        assert effects(room) == 1 and project(room).rooms[0].verified


@pytest.mark.parametrize("end", ["cancel", "expiry", "finish"])
async def test_j5_duplicate_writer_and_partial_batch(tmp_path: Path, end: str) -> None:
    async with home(tmp_path) as (house, _):
        room = house.room
        clock = room.world.clock
        saved = bound(room)
        await house.execute(
            s.Pair(
                at_ms=0,
                op="pair",
                reader="desk",
                method="writer",
                cards=("film", "series"),
            )
        )
        fault(room, "desk", "readback", "duplicate")
        await room.ingress.present("desk", "blank")
        await clock.advance(999)
        assert bound(room) == saved
        await clock.advance(1)
        assert await house.pairing("desk") == "remove"
        assert (
            sum(e.action == "readback" and e.outcome == "observed" for e in trace(room))
            == 2
        )
        partial = bound(room)
        assert (
            len(partial) == 3 and list(partial.values()).count(house.cards["film"]) == 2
        )
        await room.ingress.report("desk")
        await clock.settle()
        assert await house.pairing("desk") == "remove"
        await room.ingress.lift("desk")
        await room.ingress.present("desk", "spare")
        await clock.advance(501)
        assert bound(room) == partial
        if end == "cancel":
            await house.execute(
                s.ReaderIntent(at_ms=0, op="cancel_pairing", reader="desk")
            )
        if end == "expiry":
            fault(room, "desk", "readback", "drop")
        await clock.advance(300000)
        room.world.faults.verify()
        assert (
            await house.pairing("desk")
            == {"expiry": "expired", "finish": "complete", "cancel": "cancelled"}[end]
        )
        await room.ingress.report("desk")
        await clock.settle()
        assert not starts(room) and not room.ingress.cues
        assert partial.items() <= bound(room).items() and len(bound(room)) == 3 + int(
            end == "finish"
        )
        await room.ingress.lift("desk")
        await room.ingress.present("desk", "blank")
        await clock.settle()
        current = room.sessions.current("lounge")
        assert current and current.media_key == "42" and effects(room) == 1


async def test_j5_phone_mismatch_retry_then_replace(tmp_path: Path) -> None:
    async with home(tmp_path) as (house, _):
        room = house.room
        clock = room.world.clock
        saved = bound(room)
        await house.execute(
            s.Pair(at_ms=0, op="pair", reader="hall", method="phone", cards=("series",))
        )
        for attempt in range(2):
            await room.ingress.present("hall", "film")
            await clock.settle()
            assert await house.pairing("hall") == "confirm"
            await house.execute(
                s.ReaderIntent(at_ms=0, op="confirm_pairing", reader="hall")
            )
            assert await house.pairing("hall") == "phone"
            await room.ingress.lift("hall")
            assert bound(room) == saved
            if attempt == 0:
                await room.ingress.present("hall", "unknown")
                await clock.settle()
                assert await house.pairing("hall") == "mismatch"
                await room.ingress.lift("hall")
                await house.execute(
                    s.ReaderIntent(at_ms=0, op="retry_pairing", reader="hall")
                )
        await operate(room, s.Placement(op="phone", reader="hall", card="film"))
        assert bound(room) == saved and await house.pairing("hall") == "phone"
        await room.ingress.present("hall", "film")
        await clock.settle()
        assert await house.pairing("hall") == "complete"
        assert len(bound(room)) == 2 and set(bound(room).values()) == {
            house.cards["series"]
        }
        await room.ingress.report("hall")
        await clock.settle()
        assert not starts(room) and not room.ingress.cues
        await room.ingress.rescan("hall")
        await clock.settle()
        current = room.sessions.current("lounge")
        assert current and current.profile_id == "702" and current.media_key == "515"


async def test_j6_one_tv_cannot_borrow_another_reader_confirmation(
    tmp_path: Path,
) -> None:
    async with home(tmp_path) as (house, _):
        room = house.room
        clock = room.world.clock
        manual = room.lifecycle.manual_start("lounge", "700", "42", "42")
        for reader in ("desk", "hall", "desk"):
            await room.ingress.present(reader, "series")
            await clock.settle()
            await room.ingress.lift(reader)
            assert not starts(room) and room.sessions.current("lounge") == manual
            assert project(room).rooms[0].pending[0].reader == reader
        await room.ingress.present("desk", "series")
        await clock.advance(1234)
        assert starts(room) == ["attempt", "accepted"]
        assert project(room).rooms[0].owned_by == "desk"
        assert room.sessions.progress("701", "50")[1].position_ms == 331234
        assert room.sessions.progress("702", "50")[0].position_ms == 105000


@pytest.mark.parametrize("profile", ["701", "702"])
async def test_j6_preserve_unrelated_server_stream_and_progress(
    tmp_path: Path, profile: str
) -> None:
    async with home(tmp_path) as (house, _):
        room = house.room
        clock = room.world.clock
        await defaults(house, end={"action": "off", "delay_seconds": 2})
        other = room.lifecycle.manual_start("study", profile, "42", "42", 40000)
        await room.ingress.present("desk", "series")
        await clock.advance(5001)
        assert project(room).rooms[0].verified and not project(room).rooms[1].verified
        room.lifecycle.control("lounge", "pause")
        await room.ingress.report("desk")
        await clock.advance(3000)
        assert room.sessions.progress("701", "50")[1].position_ms == 335001
        room.lifecycle.control("lounge", "resume")
        await clock.advance(870000)
        assert not room.sessions.current("lounge")
        assert not any(e.action in ("home", "off") for e in trace(room))
        assert starts(room) == ["attempt", "accepted"] and not starts(room, "study")
        assert room.sessions.current("study") == other
        assert room.sessions.progress(profile, "42")[0].position_ms == 918001
        assert room.sessions.progress("702", "50")[0].position_ms == 105000
