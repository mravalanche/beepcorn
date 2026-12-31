# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
from dataclasses import replace
from typing import Any

import pytest
from websockets.asyncio.server import ServerConnection

from beepcorn.home_assistant import StateChanges, StateSnapshot
from beepcorn.tag_events import parse_tag_event
from dev.living_room import ha_bus
from dev.living_room.clock import Clock
from dev.living_room.ha_bus import HABus, Service
from dev.living_room.ha_peer import PRESENCE, ROOMS, HAPeer, Subscription
from dev.living_room.world import Actor, World

pytestmark = pytest.mark.anyio


class Household:
    def __init__(self):
        self.clock = Clock()
        self.peer = HAPeer(World(self.clock, [Actor(alias="ha", kind="ha")]))
        self.services: list[Service] = []
        self.tags: list[dict[str, Any]] = []
        self.losses: list[int] = []
        self.changes: list[StateSnapshot | StateChanges] = []
        self.bus = HABus(
            self.peer,
            self.tags.append,
            lambda: self.losses.append(self.clock.now_ms),
            self.changes.append,
        )
        self.peer.service = self.accept

    def accept(self, service: Service) -> bool:
        self.services.append(service)
        return service.command != "off"


async def test_acknowledgement_is_separate_from_observation() -> None:
    house = Household()
    peer, bus = house.peer, house.bus
    key = ROOMS["lounge"].tv_entity_id
    async with asyncio.timeout(5), peer.serve(), bus.listen():
        assert bus.ready
        assert house.changes == [StateSnapshot(dict(peer.states))]
        await bus.call("lounge", "wake_tv")
        assert house.services == [Service("lounge", "wake_tv")]
        assert bus.states[key] == "off"
        await peer.update({key: "on"})
        assert bus.states[key] == "on"
        assert house.changes[-1] == StateChanges({key: "on"}, ())
        with pytest.raises(ConnectionError):
            await bus.call("lounge", "off")
        with pytest.raises(ValueError):
            await bus.call("missing", "cue", "read")
        assert len(house.services) == 2
        assert not await peer.tag("desk", "unoccupied")
        await peer.update({PRESENCE["desk"]: "on"})
        assert await peer.tag("desk", "fixture-tag")
        assert await peer.tag("desk", "fixture-tag")
        assert [parse_tag_event(frame).tag_id for frame in house.tags] == [
            "fixture-tag"
        ] * 2
        with pytest.raises(ValueError):
            await peer.tag("missing", "bad")
        assert "fixture-tag" not in repr(peer.world.since(0))
    assert not bus.ready and not bus.states and peer.bus is None
    await house.clock.close()


async def test_interleaved_tag_and_late_service_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    house = Household()
    peer, bus = house.peer, house.bus
    started, release = asyncio.Event(), asyncio.Event()
    send = ha_bus.result

    async def delayed(
        socket: ServerConnection, key: int, data: object = None, *, ok: bool = True
    ) -> None:
        if key == 2:
            started.set()
            await release.wait()
        await send(socket, key, data, ok=ok)

    monkeypatch.setattr(ha_bus, "result", delayed)
    async with asyncio.timeout(5), peer.serve(), bus.listen():
        await peer.update({PRESENCE["desk"]: "on"})
        call = asyncio.create_task(bus.call("desk", "cue", "read"))
        await started.wait()
        assert await peer.tag("desk", "interactive")
        assert len(house.tags) == 1 and not call.done()
        call.cancel()
        with pytest.raises(asyncio.CancelledError):
            await call
        release.set()
        await bus.call("desk", "cue", "success")
        assert [item.cue for item in house.services] == ["read", "success"]
        assert any(
            event.action == "service" and event.outcome == "stale"
            for event in peer.world.since(0)
        )
    await house.clock.close()


async def test_two_reconnects_replace_both_streams_and_never_replay() -> None:
    house = Household()
    clock, peer, bus = house.clock, house.peer, house.bus
    sensor = PRESENCE["desk"]
    async with asyncio.timeout(5), peer.serve(), bus.listen():
        await peer.update({sensor: "on"})
        await bus.call("desk", "cue", "read")
        for count in (1, 2):
            old = clock.spawn(peer.tag("desk", "old", delay_ms=1000), name="old-tag")
            await clock.settle()
            await peer.disconnect()
            assert not bus.ready and not bus.states
            assert not await peer.tag("desk", "missed")
            with pytest.raises(ConnectionError):
                await bus.call("desk", "cue", "success")
            await clock.advance(1000)
            assert bus.ready and bus.states[sensor] == "on"
            assert not old.result()
            assert peer.entity_subscriptions == peer.tag_subscriptions == count + 1
            assert len(house.losses) == count
            assert not house.tags
        assert len(house.services) == 1
        assert len(house.changes) == 4
        assert isinstance(house.changes[-1], StateSnapshot)
        await peer.update({sensor: "off"})
        await peer.update({sensor: "on"})
        assert await peer.tag("desk", "new")
        assert [parse_tag_event(frame).tag_id for frame in house.tags] == ["new"]
    assert not clock.parked
    await clock.close()


async def test_cross_stream_sequence_gap_quarantines_reader() -> None:
    house = Household()
    clock, peer, bus = house.clock, house.peer, house.bus
    sensor = PRESENCE["desk"]
    async with asyncio.timeout(5), peer.serve(), bus.listen():
        await peer.update({sensor: "on"})
        delayed = clock.spawn(
            peer.update({sensor: "off"}, delay_ms=1500), name="old-lift"
        )
        await clock.settle()
        assert not await peer.tag("desk", "ambiguous")
        assert not bus.ready and house.losses == [0]
        await peer.update({sensor: "on"})
        await clock.advance(2000)
        assert delayed.done()
        assert bus.ready and bus.states[sensor] == "on"
        assert not house.tags
        assert all(
            not isinstance(item, StateChanges) or item.upserts.get(sensor) != "off"
            for item in house.changes
        )
    await clock.close()


@pytest.mark.parametrize("fault", ["wrong-id", "unknown-device"])
async def test_reject_unrouted_frames(
    monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    house = Household()
    peer, bus = house.peer, house.bus
    publish = Subscription.publish

    async def corrupt(stream: Subscription, event: dict[str, Any]) -> None:
        if event.get("event_type") == "tag_scanned":
            if fault == "wrong-id":
                stream = replace(stream, id=2)
            else:
                event["data"]["device_id"] = "not-a-device"
        await publish(stream, event)

    monkeypatch.setattr(Subscription, "publish", corrupt)
    async with asyncio.timeout(5), peer.serve(), bus.listen():
        await peer.update({PRESENCE["desk"]: "on"})
        assert not await peer.tag("desk", "unknown")
        assert not bus.ready and not house.tags and len(house.losses) == 1
    await house.clock.close()


async def test_retry_budget_and_auth_failure() -> None:
    house = Household()
    clock, peer, bus = house.clock, house.peer, house.bus
    peer.online = False
    async with asyncio.timeout(5), peer.serve(), bus.listen():
        assert not bus.ready
        for attempt, maximum in enumerate((500, 1000, 2000, 4000, 8000), 1):
            due = clock.next_ms
            assert due is not None and maximum // 2 <= due - clock.now_ms <= maximum
            assert peer.connections == attempt
            await clock.step()
        await bus.wait_stopped()
        assert not bus.ready and bus.failure == "exhausted"
        assert peer.connections == 6 and clock.next_ms is None
    await clock.close()
    rejected = Household()
    rejected.peer.reject_auth = True
    async with asyncio.timeout(5), rejected.peer.serve(), rejected.bus.listen():
        await rejected.bus.wait_stopped()
        assert not rejected.bus.ready and rejected.bus.failure == "authentication"
        assert rejected.peer.connections == 1 and rejected.clock.next_ms is None
    await rejected.clock.close()
