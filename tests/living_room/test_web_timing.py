# SPDX-License-Identifier: AGPL-3.0-only
"""Live HTTP work must settle on the same virtual timeline as replay."""

import asyncio
from pathlib import Path

import pytest
from test_host import isolated  # noqa: F401
from test_household import home
from test_matrix import fault, trace

from dev.living_room.clock import Clock
from dev.living_room.world import Event

pytestmark = pytest.mark.anyio


async def play(
    path: Path, *, split: bool
) -> tuple[str, int | None, list[tuple[int, str, str]]]:
    async with home(path) as (house, client):
        room = house.room
        clock = room.world.clock
        assert house.password
        login = await client.post(
            "/api/v1/auth/login", json={"password": house.password.get_secret_value()}
        )
        assert login.status_code == 204
        fault(room, "lounge", "start", "delay", ms=1000)
        admitted = asyncio.Event()

        def observe(event: Event) -> None:
            if (
                event.source == "plex"
                and event.action == "start"
                and event.outcome == "attempt"
            ):
                admitted.set()

        remove = room.world.listen(observe)
        request = asyncio.create_task(
            client.post(
                "/api/v1/play",
                json={
                    "reader_id": house.readers["desk"],
                    "card_id": house.cards["series"],
                },
            ),
            name="live-play",
        )
        try:
            async with asyncio.timeout(10):
                await admitted.wait()
                assert not request.done()
                await clock.advance(1000 if split else 20000)
                response = await request
                assert response.status_code == 200
                if split:
                    await clock.advance(19000)
        finally:
            remove()
            request.cancel()
            await asyncio.gather(request, return_exceptions=True)
        room.world.faults.verify()
        assert clock.task_names == ("catalogue", "ha-bus")
        current = room.sessions.current("lounge")
        return (
            response.json()["outcome"],
            current.position(clock.now_ms) if current else None,
            [
                (event.at_ms - room.ready_ms, event.action, event.outcome)
                for event in trace(room)
                if event.source == "plex" and event.action in ("start", "playing")
            ],
        )


async def test_live_play_settles_before_advancing_past_its_deadline(
    tmp_path: Path,
) -> None:
    split = await play(tmp_path / "split", split=True)
    assert split == (
        "submitted",
        349000,
        [
            (0, "start", "attempt"),
            (1000, "start", "accepted"),
            (1000, "playing", "applied"),
        ],
    )
    assert await play(tmp_path / "jump", split=False) == split


async def test_adopt_only_waits_for_work_inside_the_scope() -> None:
    clock = Clock()
    entered = asyncio.Event()
    finish = asyncio.Event()
    times = []

    async def external() -> None:
        with clock.adopt():
            entered.set()
            with clock.adopt():
                await clock.sleep(1)
            # A real service response can take multiple event loop turns.
            await asyncio.sleep(0)
            times.append(clock.now_ms)
        await finish.wait()

    task = asyncio.create_task(external(), name="http")
    try:
        async with asyncio.timeout(2):
            await entered.wait()
            assert clock.task_names == ("http",)
            await clock.advance(20000)
            assert times == [1000]
            assert not task.done() and not clock.task_names and not clock.parked
    finally:
        finish.set()
        await task
        await clock.close()


async def test_adopt_keeps_the_original_scenario_registration() -> None:
    clock = Clock(limit=1)

    async def replay() -> None:
        with clock.adopt():
            await asyncio.sleep(0)
        await clock.sleep(1)

    task = clock.spawn(replay(), name="scenario")
    await clock.settle()
    assert clock.task_names == ("scenario",)
    with pytest.raises(RuntimeError, match="Clock unavailable"), clock.adopt():
        pytest.fail("Capacity bypassed")
    await clock.advance(1000)
    assert task.done() and not clock.task_names
    await clock.close()
    with pytest.raises(RuntimeError, match="Clock unavailable"), clock.adopt():
        pytest.fail("Closed clock accepted work")


async def test_adopt_cancellation_removes_wait_and_deadline() -> None:
    clock = Clock()
    entered = asyncio.Event()

    async def external() -> None:
        with clock.adopt():
            entered.set()
            async with clock.timeout(15):
                await clock.barrier("start")

    task = asyncio.create_task(external(), name="http")
    await entered.wait()
    assert clock.parked == ("start",)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not clock.task_names and not clock.parked and clock.next_ms is None
    await clock.advance(20000)
    await clock.close()
