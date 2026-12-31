# SPDX-License-Identifier: AGPL-3.0-only

import asyncio

import pytest

from dev.living_room.clock import Clock

pytestmark = pytest.mark.anyio


async def test_chunks_and_ties() -> None:
    async def trace(chunks: list[int]) -> list[tuple[str, int]]:
        clock = Clock()
        events = []

        def record(label: str) -> None:
            events.append((label, clock.now_ms))

        async def consume() -> None:
            await clock.sleep(0.01)
            record("consumer")
            clock.call_later(0, lambda: record("nested"))
            await clock.sleep(0.01)
            record("end")

        clock.call_later(10, lambda: record("first"))
        clock.call_later(10, lambda: record("deleted")).cancel()
        clock.spawn(consume(), name="consumer")
        await clock.settle()
        clock.call_later(10, lambda: record("third"))
        for chunk in chunks:
            await clock.advance(chunk)
        assert clock.next_ms is None
        await clock.close()
        return events

    assert (
        await trace([20])
        == await trace([1, 9, 3, 7])
        == [("first", 10), ("consumer", 10), ("third", 10), ("nested", 10), ("end", 20)]
    )


async def test_step_barriers_and_teardown() -> None:
    clock = Clock(now_ms=125)
    order = []

    async def wait(label: str) -> None:
        await clock.barrier(label)
        order.append(label)

    one = clock.spawn(wait("first"), name="one")
    two = clock.spawn(wait("second"), name="two")
    clock.call_later(50, lambda: clock.release("second"))
    clock.call_later(50, lambda: order.append("later"))
    await clock.step()
    assert order == ["second"] and two.done()
    assert clock.parked == ("first",) and clock.next_ms == 175
    await clock.advance(0)
    assert order == ["second", "later"]
    with pytest.raises(ValueError):
        clock.release("second")
    await clock.close()
    assert one.cancelled() and not clock.parked
    with pytest.raises(RuntimeError):
        await clock.step()


async def test_timeout_and_external_cancellation() -> None:
    clock = Clock()

    async def timed() -> None:
        with pytest.raises(TimeoutError):
            async with clock.timeout(0.1), clock.timeout(1):
                await clock.sleep(0.1)
        await clock.barrier("recovered")

    task = clock.spawn(timed(), name="timed")
    await clock.advance(99)
    assert clock.parked == ("until-100",)
    await clock.advance(1)
    assert clock.parked == ("recovered",)
    assert not task.cancelling() and clock.next_ms is None
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await clock.close()


async def test_bounded_scheduling_and_independent_random_streams() -> None:
    clock = Clock(9, limit=3)
    clock.retry.random()
    clock.delays.random()
    assert clock.selection.random() == Clock(9).selection.random()
    assert clock.selection.random() != Clock(10).selection.random()
    with pytest.raises(ValueError):
        await clock.advance(-1)

    def again() -> None:
        clock.call_later(0, again)

    again()
    with pytest.raises(RuntimeError, match="Transition"):
        await clock.advance(1)
    clock.call_later(1, again)
    clock.call_later(2, again)
    with pytest.raises(RuntimeError, match="capacity"):
        again()
    await clock.close()


async def test_acceleration_pauses_without_leftover_ticker() -> None:
    clock = Clock()
    done = asyncio.Event()
    clock.call_later(100, done.set)
    await clock.set_speed(60)
    async with asyncio.timeout(2):
        await done.wait()
    await clock.set_speed(0)
    assert clock.now_ms >= 100 and clock.speed == 0
    await clock.close()


@pytest.mark.parametrize("ms", [1, 1001, 2007, 4001, 604800000])
async def test_milliseconds_survive_seconds_round_trip(ms: int) -> None:
    clock = Clock()
    task = clock.spawn(clock.sleep(ms / 1000), name="round-trip")
    await clock.advance(ms - 1)
    assert not task.done()
    await clock.advance(1)
    assert task.done()
    await clock.close()


async def test_clock_drains_destination_contention_and_skips_cancelled_waiter():
    from dev.living_room.clock import DestinationLock

    clock = Clock()
    lock = DestinationLock(clock)
    seen = []

    async def enter(index: int):
        async with lock:
            seen.append((index, clock.now_ms))
            await clock.sleep(0.01)

    jobs = [clock.spawn(enter(i), name="scan") for i in range(4)]
    await clock.advance(9)
    jobs[1].cancel()
    await clock.advance(21)
    assert seen == [(0, 0), (2, 10), (3, 20)]
    assert not clock.parked and not lock.locked()
    await clock.close()
