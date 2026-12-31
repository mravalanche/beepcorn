# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
import logging
from contextlib import aclosing

import pytest

from beepcorn import home_assistant as ha
from dev.living_room.clock import Clock
from dev.living_room.ha_peer import DEVICES, HA_TOKEN, PRESENCE, ROOMS, HAPeer
from dev.living_room.world import Actor, World

pytestmark = pytest.mark.anyio


def peer() -> HAPeer:
    return HAPeer(World(Clock(), [Actor(alias="ha", kind="ha")]))


async def test_discover_and_stream_real_deltas() -> None:
    fixture = peer()
    with pytest.raises(RuntimeError):
        fixture.client()
    async with asyncio.timeout(5), fixture.serve():
        client = fixture.client()
        config = await client.discover()
        assert {device.id: device.name for device in config.devices} == DEVICES
        assert config.entity_ids == sorted(fixture.states)
        assert HA_TOKEN not in config.model_dump_json()
        lounge = ROOMS["lounge"]
        async with aclosing(client.watch_states()) as events:
            assert await anext(events) == ha.StateSnapshot(dict(fixture.states))
            assert fixture.entities_connected
            assert fixture.states[lounge.tv_entity_id] == "off"
            await fixture.update(
                {lounge.tv_entity_id: "on", lounge.input_entity_id: None}
            )
            assert await anext(events) == ha.StateChanges(
                {lounge.tv_entity_id: "on"}, (lounge.input_entity_id,)
            )
            assert lounge.input_entity_id not in (await client.discover()).entity_ids
            await fixture.update(
                {lounge.input_entity_id: lounge.input_source, PRESENCE["desk"]: "on"}
            )
            assert await anext(events) == ha.StateChanges(
                {lounge.input_entity_id: "HDMI 1", PRESENCE["desk"]: "on"}, ()
            )
            assert fixture.entity_subscriptions == 1
            with pytest.raises(ValueError):
                await fixture.update({lounge.tv_entity_id: "off", "fake.device": "on"})
            assert fixture.states[lounge.tv_entity_id] == "on"
    assert not fixture.entities_connected


@pytest.mark.parametrize("rejected", [True, False])
async def test_bad_auth_or_malformed_snapshot_is_terminal(
    rejected: bool, caplog: pytest.LogCaptureFixture
) -> None:
    fixture = peer()
    fixture.reject_auth = rejected
    fixture.malformed_snapshot = not rejected
    caplog.set_level(logging.DEBUG)
    async with (
        asyncio.timeout(5),
        fixture.serve(),
        aclosing(fixture.client().watch_states()) as events,
    ):
        error = (
            ha.HomeAssistantAuthenticationError if rejected else ha.HomeAssistantError
        )
        with pytest.raises(error) as failure:
            await anext(events)
        assert HA_TOKEN not in str(failure.value)
        assert HA_TOKEN not in caplog.text
        assert fixture.connections == 1
        assert fixture.world.clock.next_ms is None


async def test_virtual_delivery_and_no_old_lift_on_reconnect() -> None:
    fixture = peer()
    clock = fixture.world.clock
    sensor = PRESENCE["desk"]
    async with (
        asyncio.timeout(5),
        fixture.serve(),
        aclosing(fixture.client().watch_states()) as events,
    ):
        assert isinstance(await anext(events), ha.StateSnapshot)
        clock.spawn(fixture.update({sensor: "on"}, delay_ms=15), name="held")
        await clock.advance(14)
        assert fixture.states[sensor] == "on"
        assert not any(event.action == "state" for event in fixture.world.since(0))
        await clock.advance(1)
        assert await anext(events) == ha.StateChanges({sensor: "on"}, ())
        clock.spawn(fixture.update({sensor: "off"}, delay_ms=1000), name="lift")
        await clock.settle()
        await fixture.disconnect()
        assert await anext(events) == ha.Disconnected()
        await fixture.update({sensor: "on"})

        async def reconnect() -> ha.StateSnapshot:
            event = await anext(events)
            assert isinstance(event, ha.StateSnapshot)
            return event

        current = clock.spawn(reconnect(), name="reconnect")
        await clock.settle()
        assert clock.next_ms and 265 <= clock.next_ms <= 515
        await clock.step()
        assert current.result().states[sensor] == "on"
        await clock.advance(1000)
        assert fixture.entity_subscriptions == 2
        assert fixture.world.since(0)[-1].outcome == "stale"
        await fixture.update({sensor: "off"})
        assert await anext(events) == ha.StateChanges({sensor: "off"}, ())
    await clock.close()


async def test_reordered_entity_diff_forces_replacement() -> None:
    fixture = peer()
    clock = fixture.world.clock
    sensor = PRESENCE["hall"]
    async with (
        asyncio.timeout(5),
        fixture.serve(),
        aclosing(fixture.client().watch_states()) as events,
    ):
        assert isinstance(await anext(events), ha.StateSnapshot)
        clock.spawn(fixture.update({sensor: "off"}, delay_ms=10), name="late")
        await clock.settle()
        await fixture.update({sensor: "on"})
        assert await anext(events) == ha.Disconnected()
        await clock.advance(10)
        assert not fixture.entities_connected
        assert fixture.states[sensor] == "on"
    await clock.close()
