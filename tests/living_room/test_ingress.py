# SPDX-License-Identifier: AGPL-3.0-only

from dataclasses import replace
from pathlib import Path
from unittest.mock import AsyncMock

import httpx
import pytest
from test_host import SETTINGS, host_client, isolated  # noqa: F401
from test_registry import (
    DESTINATIONS,
    PAIRING,
    READERS,
    both,
    card,
    configure,
    destination,
)

from dev.living_room.ha_peer import PRESENCE
from dev.living_room.host import Room
from dev.living_room.scenario import Fault

pytestmark = pytest.mark.anyio


async def lease(client: httpx.AsyncClient, reader: str, card_id: int) -> str:
    path = PAIRING + "/sessions"
    started = await client.post(
        path, json={"reader_id": reader, "card_ids": [card_id], "method": "writer"}
    )
    assert started.status_code == 201
    return path + "/" + started.json()["id"]


async def pair(
    room: Room,
    client: httpx.AsyncClient,
    reader: str,
    card_id: int,
    card: str = "series",
    device: str = "desk",
) -> None:
    path = await lease(client, reader, card_id)
    await room.ingress.present(device, card)
    assert (await client.get(path)).json()["status"] == "verify"
    await room.world.clock.advance(1000)
    assert (await client.get(path)).json()["status"] == "complete"
    await room.ingress.lift(device)


async def test_single_entry_provisioning_and_volume(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with host_client(tmp_path) as (room, client):
        assert room.app
        _, reader, item = await configure(client)
        device = "desk"
        ingress = room.ingress
        caps = room.readers.slots[device].capabilities
        room.readers.configure(device, replace(caps, volume=0))
        await room.reconcile(room.app)
        pipe = room.app.state.playback
        scan = AsyncMock(wraps=pipe.scan)
        tap = AsyncMock(wraps=pipe.dispatcher.tap)
        dispatch = AsyncMock(wraps=pipe.dispatcher.dispatch)
        monkeypatch.setattr(pipe, "scan", scan)
        monkeypatch.setattr(pipe.dispatcher, "tap", tap)
        monkeypatch.setattr(pipe.dispatcher, "dispatch", dispatch)
        path = await lease(client, reader, item)
        await ingress.present(device, "unreadable")
        assert (await client.get(path)).json()["status"] == "present"
        await ingress.lift(device)
        await ingress.present(device, "series")
        assert (await client.get(path)).json()["status"] == "verify"
        scan.assert_not_called()
        await room.world.clock.advance(1000)
        assert (await client.get(path)).json()["status"] == "complete"
        await ingress.report(device)
        await room.world.clock.settle()
        scan.assert_awaited_once()
        assert not ingress.cues and not room.sessions.current("lounge")
        await ingress.rescan(device)
        await ingress.report(device)
        await room.world.clock.settle()
        assert scan.await_count == 3
        tap.assert_awaited_once()
        dispatch.assert_not_called()
        assert room.sessions.current("lounge")
        assert [(e.cue, e.outcome) for e in ingress.cues] == [
            ("read", "attempt"),
            ("read", "muted"),
            ("success", "attempt"),
            ("success", "muted"),
        ]
        assert ingress.cues[-1].light and not ingress.cues[-1].sound
        assert ingress.cues[-1].volume == 0


@pytest.mark.parametrize("loss", ["app", "ha", "reader", "entity"])
async def test_held_reconnect_needs_positive_empty(tmp_path: Path, loss: str) -> None:
    async with host_client(tmp_path) as (room, client):
        await configure(client)
        ingress = room.ingress
        room.world.faults.arm(
            Fault(at_ms=0, op="fault", target="desk", on="read", effect="fail")
        )
        await ingress.present("desk", "unknown")
        if loss == "app":
            await room.stop()
            await room.start()
        elif loss == "ha":
            await room.peer.disconnect()
            await room.world.clock.advance(1000)
        elif loss == "reader":
            await ingress.connect("desk", False)
            await ingress.connect("desk", True)
        else:
            await room.peer.update({PRESENCE["desk"]: None})
            await room.peer.update({PRESENCE["desk"]: "on"})
        assert room.bus.ready
        await ingress.report("desk")
        await room.world.clock.advance(60000)
        assert not ingress.cues
        await ingress.rescan("desk")
        await room.world.clock.settle()
        assert [(e.cue, e.outcome) for e in ingress.cues] == [
            ("read", "attempt"),
            ("read", "delivered"),
            ("unknown_tag", "attempt"),
            ("unknown_tag", "delivered"),
        ]


async def test_incapable_reader_and_stale_lift(tmp_path: Path) -> None:
    async with host_client(tmp_path) as (room, client):
        await configure(client)
        caps = room.readers.slots["desk"].capabilities
        room.readers.configure("desk", replace(caps, removal=False))
        await room.ingress.present("desk", "unknown")
        assert "desk" not in room.registry.writers
        await room.ingress.rescan("desk")
        assert not room.ingress.cues
        room.readers.configure("desk", caps)
        await room.ingress.report("desk")
        await room.world.clock.settle()
        assert not room.ingress.cues
        stale = room.readers.lift("desk")
        await room.ingress.present("desk", "unknown")
        await room.ingress.deliver(stale)
        await room.ingress.report("desk")
        await room.world.clock.settle()
        assert not room.ingress.cues
        await room.ingress.rescan("desk")
        await room.world.clock.settle()
        assert room.ingress.cues[-1].cue == "unknown_tag"


async def test_disabled_and_failed_feedback_do_not_retry_playback(
    tmp_path: Path,
) -> None:
    async with host_client(tmp_path) as (room, client):
        _, reader, item = await configure(client)
        await pair(room, client, reader, item)
        path = SETTINGS + "/playback"
        previous = (await client.get(path)).json()
        assert (
            await client.put(path, json=previous | {"feedback": False})
        ).status_code == 200
        await room.ingress.present("desk", "unknown")
        await room.world.clock.settle()
        assert [(e.cue, e.outcome) for e in room.ingress.cues] == [
            ("read", "disabled"),
            ("unknown_tag", "disabled"),
        ]
        await room.ingress.lift("desk")
        assert (await client.put(path, json=previous)).status_code == 200
        room.world.faults.arm(
            Fault(
                at_ms=1000,
                op="fault",
                target="desk",
                on="cue",
                effect="fail",
                occurrence=2,
            )
        )
        await room.ingress.present("desk", "series")
        await room.world.clock.settle()
        assert room.sessions.current("lounge")
        assert [(e.cue, e.outcome) for e in room.ingress.cues][-4:] == [
            ("read", "attempt"),
            ("read", "delivered"),
            ("success", "attempt"),
            ("success", "failed"),
        ]
        assert (
            sum(
                e.action == "scan" and e.outcome == "success"
                for e in room.world.since(0)
            )
            == 1
        )


async def test_queued_scan_lost_but_second_destination_stays_live(
    tmp_path: Path,
) -> None:
    async with host_client(tmp_path) as (room, client):
        assert room.app
        key, reader, item = await configure(client)
        await pair(room, client, reader, item)
        await pair(room, client, reader, await card(client, film=True), "film")
        study = (await client.post(DESTINATIONS, json=destination("study"))).json()[
            "id"
        ]
        added = await client.post(
            READERS,
            json=both(study)
            | {"ha_device_id": "den", "name": "Den", "role": "playback"},
        )
        assert added.status_code == 201
        room.televisions["lounge"].delay_ms["wake_player"] = 3000
        clock = room.world.clock
        ingress = room.ingress
        await ingress.present("desk", "series")
        await clock.settle()
        lock = room.app.state.playback.dispatcher.lock(key)
        assert lock.locked()
        await ingress.rescan("desk")
        await clock.settle()
        assert (
            sum(e.device == "desk" and e.outcome == "delivered" for e in ingress.cues)
            == 2
        )
        await ingress.present("den", "film")
        await clock.settle()
        assert room.sessions.current("study")
        assert lock.locked() and not room.sessions.current("lounge")
        await ingress.connect("desk", False)
        await ingress.connect("desk", True)
        await clock.advance(4000)
        assert not lock.locked()
        assert not room.sessions.current("lounge")
        assert not room.televisions["lounge"].shield.power
        assert room.sessions.current("study")
        assert room.app.state.playback.owners[study].current
        assert not any(e.cue == "success" and e.device == "desk" for e in ingress.cues)


async def test_delayed_tag_after_lift_before_sensor_update(tmp_path: Path) -> None:
    async with host_client(tmp_path) as (room, client):
        await configure(client)
        clock = room.world.clock
        for action, delay in (("scan", 100), ("removed", 200)):
            room.world.faults.arm(
                Fault.model_validate(
                    {
                        "at_ms": 0,
                        "op": "fault",
                        "target": "desk",
                        "on": action,
                        "effect": "delay",
                        "ms": delay,
                    }
                )
            )
        tag = clock.spawn(room.ingress.present("desk", "unknown"), name="tag")
        await clock.settle()
        lift = clock.spawn(room.ingress.lift("desk"), name="lift")
        await clock.advance(100)
        assert tag.done() and not lift.done()
        assert room.bus.states[PRESENCE["desk"]] == "on"
        assert not room.ingress.cues
        await clock.advance(100)
        assert lift.done() and room.bus.states[PRESENCE["desk"]] == "off"
        await room.ingress.present("desk", "unknown")
        await clock.settle()
        assert room.ingress.cues[-1].cue == "unknown_tag"


async def test_substitution_after_failed_read_does_not_prove_lift(
    tmp_path: Path,
) -> None:
    async with host_client(tmp_path) as (room, client):
        await configure(client)
        await room.ingress.present("desk", "unreadable")
        await room.ingress.present("desk", "unknown", substitute=True)
        await room.world.clock.settle()
        assert not room.ingress.cues
        await room.ingress.rescan("desk")
        await room.world.clock.settle()
        assert room.ingress.cues[-1].cue == "unknown_tag"
