# SPDX-License-Identifier: AGPL-3.0-only

import json
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
from uuid import uuid4

import pytest
from test_host import isolated  # noqa: F401
from test_household import home
from test_plex_transport import ATLAS

from dev.living_room import RoomConfig, scenario
from dev.living_room.ha_peer import HA_TOKEN, PRESENCE
from dev.living_room.host import Room, create_host
from dev.living_room.persistence import MAX_BYTES, SNAPSHOT, restore, save
from dev.living_room.plex_transport import ACCOUNT_TOKEN
from dev.living_room.projection import project

pytestmark = pytest.mark.anyio


@asynccontextmanager
async def bound(
    path: Path, fixture: Literal["clean", "family"] = "clean", seed: int = 27
) -> AsyncIterator[Room]:
    room = Room(RoomConfig(path, fixture=fixture, seed=seed), ATLAS)
    create_host(room)
    assert room.household
    try:
        yield room
    finally:
        await room.household.close()
        await room.world.clock.close()


async def test_physical_state_sparse_inventory_and_clock_resume(tmp_path: Path) -> None:
    identity = uuid4().hex
    async with bound(tmp_path) as room:
        room.config.world.mkdir(mode=0o700)
        clock = room.world.clock
        room.lifecycle.manual_start("lounge", "701", "50", "515", 1_180_000)
        room.lifecycle.manual_start("study", "702", "42", "42", 1234)
        await clock.advance(2500)
        room.lifecycle.control("study", "pause")
        room.lifecycle.profile("study", "701")
        library = room.plex.library
        library.rename("50", "Lantern")
        library.set_artwork("50", "missing")
        library.set_available("511", False)
        library.set_available("50", False)
        room.clients["lounge"].breached = True
        await room.televisions["lounge"].manual("power", True)
        await room.televisions["study"].set_online("shield", False)
        await room.ingress.connect("desk", False)
        await room.ingress.present("hall", "unknown")
        room.plex.online = False
        room.peer.online = False
        room.world.faults.arm(
            scenario.Fault(
                at_ms=2500, op="fault", target="desk", on="read", effect="fail"
            )
        )
        code = room.access.issue()
        session = room.access.exchange(code)
        assert session
        clock.selection.random()
        clock.retry.random()
        clock.delays.random()
        save(room, identity)
        file = room.config.world / SNAPSHOT
        assert file.stat().st_mode & 0o777 == 0o600
        assert 0 < file.stat().st_size < MAX_BYTES
        saved = file.read_text()
        for private in (
            code,
            session[0],
            session[1].csrf,
            HA_TOKEN,
            ACCOUNT_TOKEN,
            "tag_scanned",
            "call_service",
        ):
            assert private not in saved
        expected = (
            clock.selection.random(),
            clock.retry.random(),
            clock.delays.random(),
        )
    async with bound(tmp_path) as resumed:
        restore(resumed, identity)
        clock = resumed.world.clock
        assert (
            clock.selection.random(),
            clock.retry.random(),
            clock.delays.random(),
        ) == expected
        assert clock.now_ms == 2500 and clock.speed == 0
        assert (
            not resumed.world.faults.active
            and not resumed.peer.online
            and not resumed.plex.online
        )
        assert resumed.access.exchange(code) is None
        assert not resumed.readers.slots["desk"].connected
        assert PRESENCE["desk"] not in resumed.peer.states
        assert resumed.peer.states[PRESENCE["hall"]] == "on"
        assert (
            resumed.televisions["lounge"].tv.power
            and not resumed.televisions["study"].player_online
        )
        assert (
            resumed.clients["lounge"].breached
            and resumed.clients["study"].profile_id == "701"
        )
        library = resumed.plex.library
        with pytest.raises(KeyError):
            library.title("50")
        library.set_available("50", True)
        assert (
            library.title("50").artwork == "missing"
            and library.title("50").title == "Lantern"
        )
        assert [item.media_key for item in library.progress("701", "50")] == [
            "515",
            "521",
            "522",
        ]
        assert resumed.sessions.progress("701", "50")[0].position_ms == 1_182_500
        await clock.advance(17_499)
        assert resumed.sessions.current("lounge")
        await clock.advance(1)
        assert resumed.sessions.current("lounge") is None
        assert resumed.sessions.progress("701", "50")[0].watched
        paused = resumed.sessions.current("study")
        assert (
            paused
            and paused.status == "paused"
            and paused.position(clock.now_ms) == 3734
        )


async def test_corrupt_or_incompatible_snapshot_does_not_partially_restore(
    tmp_path: Path,
) -> None:
    async with bound(tmp_path) as room:
        room.config.world.mkdir(mode=0o700)
        await room.world.clock.advance(100)
        save(room, "mine")
        path = room.config.world / SNAPSHOT
        good = path.read_bytes()
    async with bound(tmp_path) as target:
        with pytest.raises(RuntimeError):
            restore(target, "another")
        for corrupt in (
            good[:100],
            b"",
            b"[]",
            good.replace(b'"version":1', b'"version":2'),
            good.replace(b'"now_ms":100', b'"now_ms":200'),
            b" " * (MAX_BYTES + 1),
        ):
            path.write_bytes(corrupt)
            with pytest.raises(RuntimeError):
                restore(target, "mine")
            assert target.world.clock.now_ms == 0
        path.write_bytes(good)
        path.chmod(0o644)
        with pytest.raises(RuntimeError):
            restore(target, "mine")
        path.chmod(0o600)
        restore(target, "mine")
        assert target.world.clock.now_ms == 100
    async with bound(tmp_path, seed=100) as target:
        with pytest.raises(RuntimeError):
            restore(target, "mine")
    async with bound(tmp_path, fixture="family") as target:
        with pytest.raises(RuntimeError):
            restore(target, "mine")


async def test_atomic_write_refuses_bad_aliases_and_unsafe_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with bound(tmp_path) as room:
        assert room.household
        room.config.world.mkdir(mode=0o700)
        save(room, "mine")
        path = room.config.world / SNAPSHOT
        previous = path.read_bytes()
        room.household.cards.update({"film": 1, "other": 1})
        with pytest.raises(RuntimeError):
            save(room, "mine")
        room.household.cards.clear()
        room.household.cards["not an alias"] = 1
        with pytest.raises(RuntimeError):
            save(room, "mine")
        room.household.cards.clear()

        def interrupted(*args, **kwargs):
            raise OSError("Interrupted before commit")

        with monkeypatch.context() as patch:
            patch.setattr(os, "replace", interrupted)
            await room.world.clock.advance(99)
            with pytest.raises(RuntimeError):
                save(room, "mine")
        assert path.read_bytes() == previous and list(room.config.world.iterdir()) == [
            path
        ]
        save(room, "mine")
        assert json.loads(path.read_bytes())["state"]["now_ms"] == 99
        sentinel = tmp_path / "foreign"
        path.rename(sentinel)
        path.symlink_to(sentinel)
        for operation in (restore, save):
            with pytest.raises(RuntimeError):
                operation(room, "mine")
        assert (
            path.is_symlink()
            and json.loads(sentinel.read_bytes())["state"]["now_ms"] == 99
        )


async def test_no_restored_approval_authority_or_repair_of_interrupted_write(
    tmp_path: Path,
) -> None:
    async with home(tmp_path) as (house, _):
        room = house.room
        identity = room._owner
        room.config.world.mkdir(mode=0o700, exist_ok=True)
        old_code = room.access.issue()
        previous_generation = room.world.generation
        await room.ingress.present("desk", "series")
        await room.world.clock.settle()
        await room.ingress.lift("desk")
        await room.ingress.present("desk", "film")
        await room.world.clock.settle()
        view = project(room)
        assert view.rooms[0].verified and view.rooms[0].pending
        await house.execute(
            scenario.CreateCard(at_ms=0, op="create_card", card="extra", title="boat")
        )
        await house.execute(
            scenario.Pair(
                at_ms=0, op="pair", reader="hall", cards=("extra",), method="writer"
            )
        )
        await room.ingress.present("hall", "spare")
        await room.world.clock.advance(500)
        assert await house.pairing("hall") == "verify"
        sticker = room.readers.props["spare"]
        assert sticker.content
        aliases = (house.readers.copy(), house.cards.copy(), house.destinations.copy())
        now = room.world.clock.now_ms
        active = room.sessions.current("lounge")
        assert active
        save(room, identity)
    async with bound(tmp_path, fixture="family") as resumed:
        resumed._owner = identity
        restore(resumed, identity)
        assert resumed.world.generation != previous_generation
        assert resumed.access.exchange(old_code) is None
        assert resumed.household
        async with resumed.running():
            assert resumed.ready_ms == now
            await resumed.household.login()
            assert (
                resumed.household.readers,
                resumed.household.cards,
                resumed.household.destinations,
            ) == aliases
            assert await resumed.household.pairing("hall") is None
            await resumed.ingress.report("desk")
            await resumed.ingress.report("hall")
            await resumed.world.clock.advance(1000)
            assert not resumed.ingress.cues
            current = resumed.sessions.current("lounge")
            assert current and current.id == active.id
            assert current.position(now + 1000) == active.position(now) + 1000
            assert resumed.readers.props["spare"] == sticker
            state = project(resumed)
            assert (
                state.cards[3].sticker == "written"
                and state.cards[3].binding == "unpaired"
            )
            assert (
                state.cards[1].binding == "verified"
                and state.readers[1].pairing is None
            )
            assert not state.rooms[0].verified and not state.rooms[0].pending
            await resumed.world.clock.advance(active.duration_ms)
            assert resumed.sessions.current("lounge") is None
            assert resumed.televisions["lounge"].tv.power
            await resumed.ingress.rescan("desk")
            await resumed.world.clock.settle()
            new = resumed.sessions.current("lounge")
            assert new and new.media_key == "42" and new.id != active.id
