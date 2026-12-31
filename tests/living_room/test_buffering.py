# SPDX-License-Identifier: AGPL-3.0-only
"""A buffering client remains visible without authorising app commands."""

from pathlib import Path
from uuid import uuid4

import pytest
from test_control import send, unlock
from test_host import isolated  # noqa: F401
from test_household import home
from test_interpreter import running, scenario
from test_matrix import effects, expect, starts, trace
from test_persistence import bound

from dev.living_room.persistence import restore, save
from dev.living_room.projection import project

pytestmark = pytest.mark.anyio


async def test_retained_buffering_stream_has_no_end_timer(tmp_path: Path) -> None:
    identity = uuid4().hex
    async with bound(tmp_path) as room:
        room.config.world.mkdir(mode=0o700)
        original = room.lifecycle.manual_start("lounge", "701", "42", "42", 1000)
        await room.world.clock.advance(234)
        room.lifecycle.control("lounge", "buffer")
        save(room, identity)
    async with bound(tmp_path) as room:
        restore(room, identity)
        current = room.sessions.current("lounge")
        assert current and current.id == original.id and current.status == "buffering"
        clock = room.world.clock
        assert clock.next_ms is None
        await clock.advance(86400000)
        assert current.position(clock.now_ms) == 1234
        room.lifecycle.control("lounge", "resume")
        await clock.advance(101)
        assert room.sessions.progress("701", "42")[0].position_ms == 1335


async def test_live_buffer_revokes_ownership_and_blocks_scans(tmp_path: Path) -> None:
    async with home(tmp_path) as (house, client):
        room = house.room
        await unlock(room, client)
        await send(room, client, "desk", "present", card="series")
        assert project(room).rooms[0].verified
        await send(room, client, "clock", "advance", ms=1234)
        await send(room, client, "lounge", "buffer")
        scene = project(room).rooms[0]
        assert scene.stream and scene.stream.state == "buffering"
        assert not scene.verified and scene.owned_by is None
        assert scene.remaining_episodes is None and not scene.pending
        port = room.registry.by_room("lounge")
        assert port and not (await port.snapshot()).available
        await send(room, client, "desk", "rescan")
        await send(room, client, "clock", "advance", ms=900000)
        assert room.ingress.cues[-1].cue == "failure"
        assert room.sessions.progress("701", "50")[1].position_ms == 331234
        assert effects(room) == 1 and starts(room) == ["attempt", "accepted"]
        await send(room, client, "lounge", "resume")
        await send(room, client, "clock", "advance", ms=1000)
        resumed = project(room).rooms[0]
        assert resumed.stream and resumed.stream.position_ms == 332234
        assert resumed.stream.state == "playing" and not resumed.verified
        assert [e.action for e in trace(room) if e.source == "remote"] == [
            "buffer",
            "resume",
        ]


async def test_buffer_replay_freezes_progress_and_drops_future_grants(
    tmp_path: Path,
) -> None:
    script = scenario(
        {
            "op": "defaults",
            "preferences": {"policy": {"episode_limit": 2}, "end": {"action": "off"}},
        },
        {"op": "present", "reader": "desk", "card": "series"},
        expect(0, "lounge.remaining", 1),
        {"at_ms": 1234, "op": "buffer", "room": "lounge"},
        expect(1234, "lounge.status", "buffering"),
        expect(1234, "lounge.owned", False),
        expect(901234, "lounge.position_ms", 331234),
        expect(901234, "alex.series-1-3.watched", False),
        {"at_ms": 901234, "op": "resume", "room": "lounge"},
        expect(901234, "lounge.status", "playing"),
        expect(1769999, "lounge.position_ms", 1199999),
        expect(1770000, "lounge.status", "idle"),
        expect(1770000, "alex.series-1-3.watched", True),
        expect(2000000, "lounge.starts", 1),
        {"at_ms": 2000000, "op": "forbid", "action": "off", "target": "lounge"},
    )
    async with running(tmp_path, script) as runner:
        await runner.run()


async def test_buffering_during_start_observation_prevents_verification() -> None:
    from test_player import Room

    from beepcorn.plex_playback import PlaybackError

    room = Room()
    room.client.observation_ms = 1000
    outcomes = []

    async def start() -> None:
        with pytest.raises(PlaybackError) as error:
            await room.play(room.request(3))
        outcomes.append(str(error.value))

    room.clock.spawn(start(), name="start")
    await room.clock.advance(999)
    room.sessions.control("lounge", room.sessions.revision("lounge"), "buffer")
    await room.clock.advance(1)
    assert outcomes == ["unverified_stream"]
    assert not room.player.snapshot().available
    assert room.sessions.progress("701", "50")[1].position_ms == 999
    assert room.losses == 1
    await room.clock.close()
