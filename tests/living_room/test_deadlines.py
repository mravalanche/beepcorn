# SPDX-License-Identifier: AGPL-3.0-only

from pathlib import Path

import pytest
from test_playback_api import TAG, running

from beepcorn.timing import Timing
from dev.living_room.clock import Clock

pytestmark = [pytest.mark.anyio, pytest.mark.usefixtures("playback_only")]


@pytest.mark.parametrize(
    "operation,deadline",
    [
        ("snapshot", 5000),
        ("progress", 50000),
        ("observe", 30000),
        ("observe_start", 15000),
        ("send", 30000),
        ("start", 15000),
    ],
)
@pytest.mark.parametrize("offset", [-1, 0, 1])
async def test_parked_operation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    operation: str,
    deadline: int,
    offset: int,
) -> None:
    clock = Clock()
    timing = Timing(clock.monotonic, clock.sleep, clock.timeout)
    async with running(tmp_path, timing=timing) as (_, pipe, player, cues, _):
        original = getattr(player, operation)
        calls = 0

        async def delayed(*args):
            nonlocal calls
            calls += 1
            if calls == 1:
                await clock.sleep((deadline + offset) / 1000)
            return await original(*args)

        monkeypatch.setattr(player, operation, delayed)
        scan = clock.spawn(pipe.scan(TAG), name="scan")
        await clock.advance(deadline - 2)
        assert not scan.done()
        await clock.advance(1)
        assert scan.done() == (offset == -1)
        await clock.advance(1)
        assert scan.done()
        await clock.advance(60000)
        assert not clock.parked and clock.next_ms is None
        if offset == -1:
            assert scan.result().outcome == "submitted"
            assert cues == ["read", "success"]
        else:
            assert scan.result().outcome == "timeout"
            assert cues == ["read", "failure"]
            assert player.commands.count("one") == int(operation == "observe_start")
            assert not pipe.owners[player.key].current
        await clock.close()


@pytest.mark.parametrize("delay", [1999, 2000, 2001])
async def test_cue_timeout_does_not_retry(tmp_path: Path, delay: int) -> None:
    clock = Clock()
    timing = Timing(clock.monotonic, clock.sleep, clock.timeout)
    async with running(tmp_path, timing=timing) as (_, pipe, player, _, _):
        delivered = []

        async def cue(device, value):
            if value == "read":
                await clock.sleep(delay / 1000)
            delivered.append(value)

        pipe.feedback = cue
        scan = clock.spawn(pipe.scan(TAG), name="cue")
        await clock.advance(1998)
        assert not scan.done() and not player.commands
        await clock.advance(2)
        assert scan.result().outcome == "submitted"
        await clock.advance(1)
        assert delivered == (["read", "success"] if delay < 2000 else ["success"])
        assert player.commands.count("one") == 1
        assert clock.next_ms is None
        await clock.close()
