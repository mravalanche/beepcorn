# SPDX-License-Identifier: AGPL-3.0-only
import asyncio
from pathlib import Path

import pytest
from test_host import isolated  # noqa: F401
from test_household import home
from test_matrix import bound, effects, fault, starts, trace

from dev.living_room import scenario as s

pytestmark = pytest.mark.anyio


@pytest.mark.parametrize("stage", ["start", "wake_tv", "profile", "visibility"])
async def test_rebinding_revokes_admitted_command(tmp_path: Path, stage: str):
    async with home(tmp_path) as (house, _):
        room = house.room
        clock = room.world.clock
        saved = bound(room)
        initial_profile = room.clients["lounge"].profile_id
        fault(room, "lounge", stage, "barrier", barrier="held")
        await room.ingress.present("desk", "series")
        await clock.settle()
        assert "fault-held" in clock.parked
        await room.ingress.lift("desk")
        await house.execute(
            s.Pair(at_ms=0, op="pair", reader="hall", method="writer", cards=("film",))
        )
        await room.ingress.present("hall", "series")
        await clock.settle()
        assert await house.pairing("hall") == "confirm"
        await house.execute(
            s.ReaderIntent(at_ms=0, op="confirm_pairing", reader="hall")
        )
        await clock.advance(2000)
        assert await house.pairing("hall") == "complete"
        assert bound(room) != saved and set(bound(room).values()) == {
            house.cards["film"]
        }
        room.world.faults.release("held")
        await clock.advance(50001)
        assert not effects(room) and "accepted" not in starts(room)
        if stage in ("profile", "visibility"):
            assert room.clients["lounge"].profile_id == initial_profile
        assert not any(
            e.action == stage and e.outcome == "applied" for e in trace(room)
        )
        room.world.faults.verify()


@pytest.mark.parametrize("stage", ["connect", "subscribe", "snapshot"])
async def test_ha_delay_does_not_block_restart_or_shutdown(tmp_path: Path, stage: str):
    async with home(tmp_path) as (house, _):
        room = house.room
        clock = room.world.clock
        fault(room, "ha", stage, "delay", ms=1000)
        restart = asyncio.create_task(room.restart_app())
        try:
            async with asyncio.timeout(3):
                await asyncio.shield(restart)
        finally:
            # In a failing implementation allow the blocked child to exit.
            if not restart.done():
                await clock.advance(1000)
                await restart
        assert room.ready and not room.bus.ready
        await clock.advance(999)
        assert not room.bus.ready
        await clock.advance(1)
        assert room.bus.ready and room.registry.by_room("lounge")
        room.world.faults.verify()
        fault(room, "ha", stage, "barrier", barrier="held")
        async with asyncio.timeout(3):
            await room.restart_app()
            assert not room.bus.ready
            await room.restart_app()
            assert room.bus.ready
            assert "fault-held" not in clock.parked


async def test_cancelled_start_does_not_leave_a_child(tmp_path: Path):
    async with home(tmp_path) as (house, _):
        room = house.room
        await room.stop()
        started = asyncio.Event()

        async def blocked(ready: asyncio.Future[None]) -> None:
            started.set()
            await asyncio.Event().wait()

        room._run_child = blocked
        startup = asyncio.create_task(room.start())
        await started.wait()
        startup.cancel()
        with pytest.raises(asyncio.CancelledError):
            await startup
        assert room._child is None and not room.ready


async def test_lost_episode_before_profile_change_leaves_client_alone(tmp_path: Path):
    async with home(tmp_path) as (house, _):
        room = house.room
        before = room.clients["lounge"].profile_id
        fault(room, "lounge", "profile", "barrier", barrier="held")
        await room.ingress.present("desk", "series")
        await room.world.clock.settle()
        room.plex.library.set_available("511", False)
        room.world.faults.release("held")
        await room.world.clock.advance(50001)
        assert not effects(room)
        assert room.clients["lounge"].profile_id == before
        assert not any(
            e.action == "profile" and e.outcome == "applied" for e in trace(room)
        )
        room.world.faults.verify()
