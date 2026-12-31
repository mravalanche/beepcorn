# SPDX-License-Identifier: AGPL-3.0-only
from pathlib import Path

import pytest
from test_host import isolated  # noqa: F401
from test_household import home
from test_lifecycle import evening, remaining

from dev.living_room.scenario import Fault

pytestmark = pytest.mark.anyio


async def test_two_requests_keep_distinct_causal_edges_and_redact(tmp_path: Path):
    async with home(tmp_path) as (house, _):
        room = house.room
        world = room.world
        root = world.sequence
        clock = world.clock
        clock.spawn(room.ingress.present("desk", "film"), name="film")
        clock.spawn(room.ingress.present("den", "series"), name="series")
        await clock.settle()
        history = world.since(root)
        assert len([e for e in history if e.action == "request"]) == 2
        for device, target in (("desk", "lounge"), ("den", "study")):
            (request,) = [
                e for e in history if e.action == "request" and e.target == device
            ]
            events = [e for e in history if e.request == request.sequence]
            assert [e.action for e in events if e.action.startswith("activity_")] == [
                "activity_scan",
                "activity_request",
                "activity_result",
            ]
            assert {
                e.target
                for e in events
                if e.action in ("start", "playing", "activity_result")
            } == {target}
            assert any(e.action == "cue" and e.outcome == "delivered" for e in events)
            assert all(e.parent == request.sequence for e in events[1:])
        await room.ingress.report("desk")
        await clock.settle()
        assert any(
            e.action == "gate" and e.reason == "held_or_provisioning"
            for e in world.since(root)
        )
        serialised = str(world.since(root))
        assert not any(
            value in serialised
            for value in (*house.readers.values(), *house.destinations.values())
        )
        assert "https://" not in serialised


async def test_dropped_and_broken_observations_do_not_change_playback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    async with home(tmp_path) as (house, _):
        room = house.room
        assert room.app
        observer = room.app.state.playback.observer

        def unavailable(*_):
            raise RuntimeError("canary")

        monkeypatch.setattr(observer, "committed", unavailable)
        monkeypatch.setattr(observer, "begin", unavailable)
        room.world.listen(unavailable)
        await room.ingress.present("desk", "series")
        await room.world.clock.settle()
        assert room.sessions.current("lounge")
        assert "canary" not in str(room.world.recent(100))


async def test_accepted_timeout_is_a_failed_activity_at_deadline(tmp_path: Path):
    async with home(tmp_path) as (house, _):
        room = house.room
        world = room.world
        world.faults.arm(
            Fault(
                at_ms=0,
                op="fault",
                target="plex",
                on="start",
                phase="after",
                effect="drop",
            )
        )
        await room.ingress.present("desk", "film")
        await world.clock.advance(14999)
        assert room.sessions.current("lounge")
        assert all(e.action != "activity_result" for e in world.recent(100))
        await world.clock.advance(1)
        (result,) = [e for e in world.recent(100) if e.action == "activity_result"]
        assert (
            result.outcome == "failed"
            and result.reason == "timeout"
            and result.at_ms == world.clock.now_ms
        )


async def test_continuation_has_parent_request(tmp_path: Path):
    async with evening(tmp_path, limit=2) as (room, *_):
        await room.world.clock.advance(remaining(room))
        first, second = [e for e in room.world.recent(200) if e.action == "request"]
        assert second.reason == "continuation" and second.parent == first.sequence
        assert first.request != second.request
