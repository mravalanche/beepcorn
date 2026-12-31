# SPDX-License-Identifier: AGPL-3.0-only
"""Reader to credits through the actual household app and fictional devices."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest
from test_host import host_client, isolated  # noqa: F401 - remove ambient integration overrides
from test_ingress import pair
from test_plex_transport import ATLAS
from test_registry import configure

from beepcorn.plex_playback import PlaybackError
from dev.living_room import RoomConfig
from dev.living_room.host import Room
from dev.living_room.scenario import Fault

pytestmark = pytest.mark.anyio
SETTINGS = "/api/v1/settings/playback"


@asynccontextmanager
async def evening(
    path: Path, *, limit: int = 1, delay: int = 10, action: str = "off"
) -> AsyncIterator[tuple[Room, httpx.AsyncClient, int]]:
    async with host_client(path) as (room, client):
        _, reader, card = await configure(client)
        preferences = {
            "policy": {"episode_limit": limit},
            "end": {"delay_seconds": delay, "action": action},
        }
        assert (await client.put(SETTINGS, json=preferences)).status_code == 200
        await pair(room, client, reader, card, card="series", device="desk")
        assert room.sessions.current("lounge") is None
        assert not room.televisions["lounge"].tv.power
        await room.ingress.present("desk", "series")
        await room.world.clock.advance(5000)
        stream = room.sessions.current("lounge")
        assert stream and stream.media_key == "511" and stream.offset_ms == 330_000
        assert stream.profile_id == "701" and room.televisions["lounge"].prepared
        yield room, client, card


def remaining(room: Room) -> int:
    stream = room.sessions.current("lounge")
    assert stream
    return stream.duration_ms - stream.position(room.world.clock.now_ms)


def attempts(room: Room) -> list[str]:
    return [e.action for e in room.world.since(0) if e.outcome == "attempt"]


def fault(room: Room, **changes: object) -> None:
    room.world.faults.arm(
        Fault.model_validate(
            {"at_ms": 0, "op": "fault", "target": "lounge", "on": "end"} | changes
        )
    )


async def test_standby_to_two_verified_episodes_and_delayed_off(tmp_path: Path) -> None:
    async with evening(tmp_path, limit=2) as (room, client, card):
        clock = room.world.clock
        tv = room.televisions["lounge"]
        port = room.registry.by_room("lounge")
        assert port
        first = (await port.snapshot()).session
        assert first and first.card_id == card
        fault(room, effect="duplicate")
        await clock.advance(remaining(room) - 1)
        assert (await port.snapshot()).session == first
        await clock.advance(1)
        next_episode = (await port.snapshot()).session
        assert next_episode and next_episode.id != first.id
        assert next_episode.media_key == "521" and next_episode.card_id == card
        assert next_episode.profile_id == first.profile_id
        assert tv.prepared and remaining(room) == 1_200_000
        await clock.advance(remaining(room))
        assert room.sessions.current("lounge") is None
        progress = room.sessions.progress("701", "50")
        assert [item.watched for item in progress] == [True, True, True, False]
        assert room.sessions.progress("702", "50")[0].position_ms == 105_000
        await clock.advance(9999)
        assert tv.tv.power and "off" not in attempts(room)
        await clock.advance(1)
        assert not tv.tv.power
        assert attempts(room).count("wake_tv") == 1
        assert attempts(room).count("start") == 2
        assert attempts(room).count("off") == 1
        entries = (await client.get("/api/v1/activity?kind=playback_outcome")).json()[
            "entries"
        ]
        assert [entry["outcome"] for entry in entries] == ["success", "success"]
        room.world.faults.verify()


@pytest.mark.parametrize(
    "interruption", ["input", "profile", "play", "settings", "loss", "restart"]
)
async def test_interruption_at_last_millisecond_cancels_delayed_home(
    tmp_path: Path, interruption: str
) -> None:
    async with evening(tmp_path, action="home") as (room, client, _):
        clock = room.world.clock
        await clock.advance(remaining(room) + 9999)
        assert room.sessions.current("lounge") is None
        match interruption:
            case "input":
                await room.televisions["lounge"].manual("input", "HDMI 2")
            case "profile":
                room.lifecycle.profile("lounge", "702")
            case "play":
                room.lifecycle.manual_start("lounge", "702", "42", "42")
            case "settings":
                assert (await client.put(SETTINGS, json={})).status_code == 200
            case "loss":
                await room.peer.disconnect()
            case "restart":
                await room.stop()
                await room.start()
        await clock.advance(20_000)
        assert "home" not in attempts(room) and attempts(room).count("start") == 1
        if interruption == "play":
            stream = room.sessions.current("lounge")
            assert stream and stream.media_key == "42"
            assert stream.position(clock.now_ms) == 20_000


@pytest.mark.parametrize("effect", ["stale", "drop", "delay"])
async def test_missing_or_obsolete_completion_never_advances(
    tmp_path: Path, effect: str
) -> None:
    async with evening(tmp_path, limit=2) as (room, _, _):
        clock = room.world.clock
        fault(room, effect=effect, ms=500 if effect == "delay" else None)
        await clock.advance(remaining(room))
        if effect == "delay":
            room.lifecycle.manual_start("lounge", "702", "42", "42")
        await clock.advance(20_000)
        room.world.faults.verify()
        assert attempts(room).count("start") == 1 and "off" not in attempts(room)
        outcomes = [
            e.outcome
            for e in room.world.since(0)
            if e.source == "app" and e.action == "end"
        ]
        assert outcomes == ["stale" if effect == "delay" else "unknown"]


async def test_unplanned_autoplay_is_a_breach_even_if_stopped_immediately(
    tmp_path: Path,
) -> None:
    async with evening(tmp_path) as (room, _, _):
        fault(room, on="autoplay", effect="fail")
        await room.world.clock.advance(remaining(room))
        overflow = room.sessions.current("lounge")
        assert overflow and overflow.media_key == "521"
        room.lifecycle.control("lounge", "stop")
        port = room.registry.by_room("lounge")
        assert port and not await port.player.single_item_supported()
        await room.ingress.lift("desk")
        await room.ingress.present("desk", "series")
        await room.world.clock.advance(20_000)
        assert room.sessions.current("lounge") is None
        assert "off" not in attempts(room) and attempts(room).count("start") == 1
        assert (
            sum(
                event.action == "autoplay" and event.outcome == "failed"
                for event in room.world.since(0)
            )
            == 1
        )
        room.world.faults.verify()


async def test_remote_control_revokes_ownership_and_retains_partial_progress(
    tmp_path: Path,
) -> None:
    async with evening(tmp_path, limit=2) as (room, _, _):
        remote = room.lifecycle
        remote.control("lounge", "pause")
        port = room.registry.by_room("lounge")
        assert port
        paused = (await port.snapshot()).session
        assert paused and paused.status == "paused" and paused.card_id is None
        remote.control("lounge", "seek", position_ms=1_199_990)
        remote.control("lounge", "resume")
        await room.world.clock.advance(9)
        remote.control("lounge", "stop")
        await room.world.clock.advance(30_000)
        progress = room.sessions.progress("701", "50")[1]
        assert progress.position_ms == 1_199_999 and not progress.watched
        assert attempts(room).count("start") == 1 and "off" not in attempts(room)
        with pytest.raises(PlaybackError):
            remote.manual_start("lounge", "703", "42", "42")
        assert room.sessions.current("lounge") is None


async def test_virtual_remote_without_configured_household(tmp_path: Path) -> None:
    room = Room(RoomConfig(tmp_path), ATLAS)
    remote = room.lifecycle
    with pytest.raises(PlaybackError):
        remote.profile("desk", "702")
    with pytest.raises(PlaybackError):
        remote.profile("study", "fake-profile")
    remote.profile("study", "702")
    current = remote.manual_start("study", "702", "50", "515", 1_199_900)
    assert room.clients["study"].profile_id == "702"
    assert room.sessions.current("study") == current
    with pytest.raises(PlaybackError):
        remote.manual_start("study", "703", "42", "42")
    with pytest.raises(PlaybackError):
        remote.manual_start("study", "701", "50", "missing")
    with pytest.raises(PlaybackError):
        remote.control("study", "seek", position_ms=1_200_000)
    assert room.sessions.current("study") == current
    assert room.clients["study"].profile_id == "702"
    await room.world.clock.advance(100)
    assert room.sessions.current("study") is None
    assert room.sessions.progress("702", "50")[0].watched
    assert not attempts(room)
    await room.world.clock.close()
