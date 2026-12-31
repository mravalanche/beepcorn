# SPDX-License-Identifier: AGPL-3.0-only

from pathlib import Path
from typing import get_args

import pytest
from test_host import host_client, isolated  # noqa: F401
from test_lifecycle import evening
from test_plex_transport import ATLAS
from test_registry import DESK, PAIRING, READERS, configure

from beepcorn.plex_playback import PlaybackError
from dev.living_room import RoomConfig, scenario
from dev.living_room.devices import ITEM_ALIASES, ITEM_KEYS, operate
from dev.living_room.host import Room

pytestmark = pytest.mark.anyio


async def test_phone_uses_only_current_step_and_requires_physical_return(
    tmp_path: Path,
) -> None:
    async with host_client(tmp_path) as (room, client):
        _, _, item = await configure(client)
        phone = (
            await client.post(
                READERS, json=DESK | {"name": "Phone", "ha_device_id": "phone"}
            )
        ).json()["id"]
        copy = scenario.Placement(op="phone", reader="phone", card="blank")
        present = scenario.Placement(op="present", reader="phone", card="blank")
        with pytest.raises(ValueError):
            await operate(room, copy)
        response = await client.post(
            PAIRING + "/sessions",
            json={"reader_id": phone, "card_ids": [item], "method": "phone"},
        )
        assert response.status_code == 201
        path = PAIRING + "/sessions/" + response.json()["id"]
        writer = room.registry.writers["phone"]
        await operate(room, present)
        state = writer.pairing.current(writer.reader_id)
        assert state and state.status == "phone"
        state.version += 1
        with pytest.raises(ValueError):
            await operate(room, copy)
        await operate(room, scenario.ReaderButton(op="lift", reader="phone"))
        await operate(room, copy)
        assert room.readers.props["blank"].content
        assert (await client.get(path)).json()["status"] == "phone"
        await operate(room, present)
        await room.world.clock.settle()
        assert (await client.get(path)).json()["status"] == "complete"
        assert writer.pairing.current(writer.reader_id) is None
        assert not room.sessions.current("lounge")


async def test_ha_recovery_after_retry_limit_requires_positive_lift(
    tmp_path: Path,
) -> None:
    async with host_client(tmp_path) as (room, client):
        await configure(client)
        initial = room.peer.tag_subscriptions
        await operate(room, scenario.Connection(op="disconnect", target="ha"))
        await operate(
            room, scenario.Present(at_ms=0, op="present", reader="desk", card="unknown")
        )
        await room.world.clock.advance(60_000)
        assert room.bus.failure == "exhausted"
        assert not room.registry.writers and not room.registry.players
        for _ in range(2):
            await operate(room, scenario.Connection(op="connect", target="ha"))
        assert room.bus.ready and room.peer.tag_subscriptions == initial + 1
        assert "desk" in room.registry.writers
        await operate(room, scenario.ReaderButton(op="report", reader="desk"))
        await room.world.clock.settle()
        assert not room.ingress.cues
        await operate(room, scenario.ReaderButton(op="rescan", reader="desk"))
        await room.world.clock.settle()
        assert room.ingress.cues[-1].cue == "unknown_tag"


@pytest.mark.parametrize(
    "target", ["desk", "lounge", "shield", "plex", "study", "study-shield"]
)
async def test_disconnect_revokes_only_affected_room(
    tmp_path: Path, target: scenario.Component
) -> None:
    async with evening(tmp_path) as (room, _, _):
        assert room.app
        port = room.registry.by_room("lounge")
        assert port
        owner = room.app.state.playback.owners[port.key]
        assert owner.current
        stream = room.sessions.current("lounge")
        assert stream
        await operate(room, scenario.Connection(op="disconnect", target=target))
        if target == "plex":
            assert not (await port.snapshot()).available
            with pytest.raises(PlaybackError):
                await operate(room, scenario.RemoteButton(op="pause", room="lounge"))
        elif target in ("shield", "lounge"):
            assert room.registry.by_room("lounge") is None
        elif target == "desk":
            assert "desk" not in room.registry.writers
        await operate(room, scenario.Connection(op="connect", target=target))
        current = room.registry.by_room("lounge")
        assert current
        session = (await current.snapshot()).session
        assert session and session.id == stream.id
        unrelated = target in ("study", "study-shield")
        assert bool(session.card_id) == unrelated
        assert bool(owner.current) == unrelated


async def test_manual_controls_and_inventory_without_app_or_catalogue(
    tmp_path: Path,
) -> None:
    room = Room(RoomConfig(tmp_path), ATLAS)
    library = room.plex.library
    try:
        assert set(ITEM_KEYS) == {
            alias
            for kind in (scenario.Film, scenario.Series, scenario.Episode)
            for alias in get_args(kind)
        }
        assert all(ITEM_ALIASES[key] == alias for alias, key in ITEM_KEYS.items())
        assert ITEM_KEYS["series-1-3"] == "511"
        start = scenario.ManualStart(
            at_ms=0,
            op="manual_start",
            room="study",
            profile="sam",
            item="series-1-3",
            position_ms=9000,
        )
        for item in ("series", "series-1-3"):
            remove = scenario.Inventory.model_validate(
                {"at_ms": 0, "op": "inventory", "item": item, "change": "remove"}
            )
            await operate(room, remove)
            with pytest.raises(PlaybackError):
                await operate(room, start)
            await operate(room, remove.model_copy(update={"change": "restore"}))
        await operate(room, start)
        current = room.sessions.current("study")
        assert current and (
            current.media_key,
            current.profile_id,
            current.offset_ms,
        ) == ("511", "702", 9000)
        await operate(room, scenario.RemoteButton(op="pause", room="study"))
        await operate(
            room, scenario.Seek(at_ms=0, op="seek", room="study", position_ms=4000)
        )
        paused = room.sessions.current("study")
        assert paused and paused.status == "paused" and paused.offset_ms == 4000
        await operate(room, scenario.RemoteButton(op="resume", room="study"))
        await operate(room, scenario.RemoteButton(op="restart", room="study"))
        await operate(
            room,
            scenario.SelectProfile(at_ms=0, op="profile", room="study", profile="alex"),
        )
        active = room.sessions.current("study")
        assert active and active.offset_ms == 0 and active.profile_id == "702"
        assert room.clients["study"].profile_id == "701"
        await operate(room, scenario.RemoteButton(op="stop", room="study"))
        assert room.sessions.current("study") is None
        original = library.by_alias("boat")
        await operate(
            room,
            scenario.Inventory(at_ms=0, op="inventory", item="boat", change="rename"),
        )
        await operate(
            room,
            scenario.Inventory(at_ms=0, op="inventory", item="boat", change="missing"),
        )
        updated = library.by_alias("boat")
        assert (
            original.rating_key == updated.rating_key
            and updated.title != original.title
        )
        assert not updated.posters
        await operate(
            room,
            scenario.Inventory(at_ms=0, op="inventory", item="boat", change="original"),
        )
        assert library.by_alias("boat").posters == original.posters
    finally:
        await room.world.clock.close()


async def test_barrier_released_and_fault_cleared_during_advance(
    tmp_path: Path,
) -> None:
    async with host_client(tmp_path) as (room, client):
        await configure(client)
        clock = room.world.clock
        tv = room.televisions["lounge"]
        await operate(
            room,
            scenario.Television(
                at_ms=0, op="television", room="lounge", control="power", value=True
            ),
        )
        assert tv.available and tv.tv.power
        fault = scenario.Fault(
            at_ms=0,
            op="fault",
            target="desk",
            on="scan",
            effect="barrier",
            barrier="hold",
        )
        await operate(room, fault)
        task = clock.spawn(
            operate(
                room, scenario.Placement(op="present", reader="desk", card="unknown")
            ),
            name="button",
        )
        await clock.advance(10)
        assert not task.done() and not room.ingress.cues
        await operate(room, scenario.Release(at_ms=10, op="release", barrier="hold"))
        await clock.settle()
        assert task.done() and room.ingress.cues[-1].cue == "unknown_tag"
        await operate(room, fault)
        await operate(room, scenario.Clear(at_ms=10, op="clear", target="desk"))
        assert not room.world.faults.active


@pytest.mark.parametrize("action", ["connect", "subscribe", "snapshot"])
async def test_virtual_delay_during_reconnect_releases_clock(
    tmp_path: Path, action: str
) -> None:
    async with host_client(tmp_path) as (room, client):
        await configure(client)
        await operate(room, scenario.Connection(op="disconnect", target="ha"))
        clock = room.world.clock
        await clock.advance(60_000)
        await operate(
            room,
            scenario.Fault.model_validate(
                {
                    "at_ms": clock.now_ms,
                    "op": "fault",
                    "target": "ha",
                    "on": action,
                    "effect": "delay",
                    "ms": 500,
                }
            ),
        )
        reconnect = clock.spawn(
            operate(room, scenario.Connection(op="connect", target="ha")),
            name="reconnect",
        )
        await clock.advance(499)
        assert not room.bus.ready and not reconnect.done()
        await clock.advance(1)
        assert room.bus.ready and reconnect.done() and "desk" in room.registry.writers
