# SPDX-License-Identifier: AGPL-3.0-only

import pytest

from beepcorn.plex_playback import PlaybackError
from dev.living_room.clock import Clock
from dev.living_room.library import Library
from dev.living_room.sessions import EPOCH_SECONDS, Sessions
from dev.living_room.world import Actor, World

pytestmark = pytest.mark.anyio


def setup() -> Sessions:
    return Sessions(
        World(
            Clock(), [Actor(alias=alias, kind="tv") for alias in ("lounge", "study")]
        ),
        Library(),
    )


async def test_pause_seek_resume_and_natural_end() -> None:
    sessions = setup()
    clock = sessions.world.clock
    ends = []
    sessions.on_end = ends.append
    session = sessions.start("lounge", 0, "701", "50", "511", 330000)
    await clock.advance(5000)
    sessions.control("lounge", 1, "pause")
    await clock.advance(86400000)
    assert sessions.progress("701", "50")[1].position_ms == 335000 and not ends
    sessions.control("lounge", 2, "seek", position_ms=1199900)
    sessions.control("lounge", 3, "resume")
    await clock.advance(99)
    assert sessions.progress("701", "50")[1].position_ms == 1199999
    assert not ends
    await clock.advance(1)
    assert sessions.current("lounge") is None
    assert len(ends) == 1 and ends[0].prior.id == session.id and ends[0].revision == 5
    assert [e.outcome for e in sessions.world.since(0) if e.action == "end"] == [
        "completed"
    ]
    watched = sessions.progress("701", "50")[1]
    assert watched.watched and watched.last_watched_at == EPOCH_SECONDS + 86405
    assert watched.resume_offset == 0
    with pytest.raises(PlaybackError):
        sessions.finish("lounge", 4, "completed")
    await clock.advance(86400000)
    assert len(ends) == 1 and clock.next_ms is None


async def test_concurrent_players_and_switches_preserve_each_history() -> None:
    sessions = setup()
    clock = sessions.world.clock
    sessions.start("lounge", 0, "701", "42", "42", 1000)
    with pytest.raises(PlaybackError, match="conflicting"):
        sessions.start("study", 0, "701", "42", "42", 0)
    sessions.start("study", 0, "702", "42", "42", 0)
    await clock.advance(501)
    sessions.control("study", 1, "stop")
    previous = sessions.progress("702", "42")[0]
    assert (
        previous.position_ms == 501
        and previous.watched
        and previous.last_watched_at == 1700050000
    )
    sessions.start("lounge", 1, "701", "50", "521", 0)
    await clock.advance(200)
    assert sessions.progress("701", "42")[0].position_ms == 1501
    assert sessions.progress("702", "42")[0] == previous
    assert sessions.progress("701", "50")[2].position_ms == 200
    assert sessions.progress("702", "50")[2].position_ms == 0
    assert sessions.progress("700", "42")[0].position_ms == 0


async def test_intervention_invalidates_stale_commands_and_old_ends() -> None:
    sessions = setup()
    clock = sessions.world.clock
    sessions.start("lounge", 0, "701", "50", "515", 1199998)
    await clock.advance(1)
    sessions.intervene("lounge")
    with pytest.raises(PlaybackError, match="changed"):
        sessions.control("lounge", 1, "stop")
    sessions.control("lounge", 2, "restart")
    await clock.advance(2)
    assert sessions.progress("701", "50")[0].position_ms == 2
    assert sessions.progress("701", "50")[0].watched
    sessions.library.set_available("515", False)
    sessions.control("lounge", 3, "stop")
    sessions.library.set_available("515", True)
    assert sessions.progress("701", "50")[0].position_ms == 2
    assert clock.next_ms is None


async def test_invalid_item_and_early_completion_do_not_change_state() -> None:
    sessions = setup()
    for profile, key, offset in [
        ("701", "42", 0),
        ("bad", "511", 1),
        ("701", "511", 1200000),
        ("701", "511", -1),
    ]:
        with pytest.raises(PlaybackError):
            sessions.start("lounge", 0, profile, "50", key, offset)
    assert sessions.revision("lounge") == 0
    session = sessions.start("lounge", 0, "701", "50", "511", 0)
    with pytest.raises(PlaybackError):
        sessions.finish("lounge", 1, "completed")
    with pytest.raises(PlaybackError):
        sessions.control("lounge", 1, "seek", position_ms=-1)
    assert sessions.current("lounge") == session


async def test_buffer_freezes_position_and_reschedules_only_on_resume() -> None:
    sessions = setup()
    clock = sessions.world.clock
    ends = []
    sessions.on_end = ends.append
    start = sessions.start("lounge", 0, "701", "50", "511", 1199877)
    await clock.advance(23)
    sessions.control("lounge", 1, "buffer")
    assert clock.next_ms is None
    held = sessions.current("lounge")
    assert held and held.status == "buffering" and held.id == start.id
    await clock.advance(86400000)
    assert held.position(clock.now_ms) == 1199900
    assert sessions.progress("701", "50")[1].position_ms == 1199900
    assert not ends and not sessions.progress("701", "50")[1].watched
    with pytest.raises(PlaybackError, match="destination_changed"):
        sessions.control("lounge", 1, "resume")
    with pytest.raises(PlaybackError, match="invalid_control"):
        sessions.control("lounge", 2, "buffer")
    with pytest.raises(PlaybackError, match="session_mismatch"):
        sessions.finish("lounge", 2, "completed")
    sessions.control("lounge", 2, "resume")
    await clock.advance(99)
    assert sessions.progress("701", "50")[1].position_ms == 1199999
    assert not ends
    await clock.advance(1)
    assert len(ends) == 1 and ends[0].prior.id == start.id
    assert sessions.progress("701", "50")[1].watched
    assert [event.action for event in sessions.world.since(0)] == [
        "playing",
        "buffer",
        "resume",
        "end",
    ]


async def test_buffer_requires_playing_and_stop_keeps_exact_offset() -> None:
    sessions = setup()
    with pytest.raises(PlaybackError, match="session_mismatch"):
        sessions.control("lounge", 0, "buffer")
    sessions.start("lounge", 0, "701", "42", "42", 100)
    sessions.control("lounge", 1, "pause")
    with pytest.raises(PlaybackError, match="invalid_control"):
        sessions.control("lounge", 2, "buffer")
    sessions.control("lounge", 2, "resume")
    await sessions.world.clock.advance(101)
    sessions.control("lounge", 3, "buffer")
    await sessions.world.clock.advance(5400000)
    sessions.control("lounge", 4, "stop")
    (progress,) = sessions.progress("701", "42")
    assert progress.position_ms == 201 and not progress.watched
