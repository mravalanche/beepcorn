# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import pytest

from beepcorn.android_tv import TVState, prepare_tv
from beepcorn.scan_dispatcher import DestinationSnapshot
from dev.living_room.clock import Clock
from dev.living_room.ha_bus import HABus
from dev.living_room.ha_peer import HAPeer
from dev.living_room.television import Television
from dev.living_room.world import Actor, World

pytestmark = pytest.mark.anyio


class Household:
    def __init__(self):
        self.clock = Clock()
        self.world = World(
            self.clock,
            [
                Actor(alias="ha", kind="ha"),
                Actor(alias="lounge", kind="tv"),
                Actor(alias="shield", kind="shield"),
                Actor(alias="study", kind="tv"),
                Actor(alias="study-shield", kind="shield"),
            ],
        )
        self.peer = HAPeer(self.world)
        self.bus = HABus(self.peer, lambda _: None, lambda: None)
        self.interventions: list[str] = []
        self.lounge = Television(
            self.world, self.bus, "lounge", lambda: self.interventions.append("lounge")
        )
        self.study = Television(
            self.world, self.bus, "study", lambda: self.interventions.append("study")
        )
        self.peer.service = lambda service: (
            self.lounge.accept(service) or self.study.accept(service)
        )

    def attempts(self) -> list[str]:
        return [
            event.action for event in self.world.since(0) if event.outcome == "attempt"
        ]

    async def prepare(self, tv: Television | None = None) -> bool:
        return await prepare_tv(
            tv or self.lounge,
            clock=self.clock.monotonic,
            sleep=self.clock.sleep,
            timeout_scope=self.clock.timeout,
        )


@asynccontextmanager
async def household() -> AsyncIterator[Household]:
    house = Household()
    try:
        async with asyncio.timeout(5), house.peer.serve(), house.bus.listen():
            assert house.bus.ready
            yield house
    finally:
        await house.clock.close()


@pytest.mark.parametrize("automatic", [True, False])
async def test_cold_start_then_warm_and_wrong_input(automatic: bool) -> None:
    async with household() as house:
        lounge = house.lounge
        assert await lounge.observe() == TVState(False, False, False, False, False)
        lounge.automatic_wake = automatic
        assert await house.prepare() is not automatic
        assert lounge.prepared and not house.study.prepared
        assert await lounge.observe() == TVState(True, True, True, True, True)
        cold = (
            ["wake_player"]
            + ([] if automatic else ["wake_tv"])
            + ["select_input", "launch_plex"]
        )
        assert house.attempts() == cold
        assert not await house.prepare()
        assert house.attempts() == cold
        assert not house.interventions
        await lounge.manual("input", "HDMI 2")
        assert not lounge.prepared
        assert not await house.prepare()
        assert house.attempts() == [*cold, "select_input"]
        assert house.interventions == ["lounge"]
        assert (
            len(
                [
                    event
                    for event in house.world.since(0)
                    if event.action == "service" and event.outcome == "accepted"
                ]
            )
            == len(cold) + 1
        )


async def test_effect_and_observation_have_separate_latencies() -> None:
    async with household() as house:
        tv = house.lounge
        tv.delay_ms["wake_player"] = 3000
        tv.observation_delay_ms = 200
        task = house.clock.spawn(house.prepare(), name="prepare")
        await house.clock.advance(2999)
        assert not tv.shield.power
        await house.clock.advance(1)
        assert tv.shield.power
        assert house.bus.states[tv.entities.player_entity_id] == "off"
        assert not tv.available
        assert house.attempts() == ["wake_player"]
        await house.clock.advance(200)
        assert house.bus.states[tv.entities.player_entity_id] == "on"
        await house.clock.advance(600)
        assert task.result() and tv.prepared
        assert house.attempts() == [
            "wake_player",
            "wake_tv",
            "select_input",
            "launch_plex",
        ]


@pytest.mark.parametrize("fault", ["blocked", "stuck", "late"])
async def test_one_shared_deadline_and_no_late_effect(fault: str) -> None:
    async with household() as house:
        tv = house.lounge
        if fault == "stuck":
            tv.automatic_ready = False
        elif fault == "late":
            tv.delay_ms["wake_player"] = 15000
            tv.delay_ms["wake_tv"] = 15000
        else:
            tv.ignored.add("wake_player")

        async def timeout() -> None:
            with pytest.raises(TimeoutError):
                await house.prepare()

        task = house.clock.spawn(timeout(), name="blocked")
        await house.clock.advance(29999)
        assert not task.done()
        await house.clock.advance(1)
        assert task.done()
        await house.clock.advance(30000)
        assert not tv.prepared
        attempts = house.attempts()
        assert len(attempts) == len(set(attempts))
        if fault == "stuck":
            assert tv.shield.app == "plex" and not tv.shield.ready
        elif fault == "late":
            assert attempts == ["wake_player", "wake_tv"] and not tv.tv.power
        else:
            assert attempts == ["wake_player"] and not tv.shield.power


async def test_conflicting_or_missing_state_and_independent_room() -> None:
    async with household() as house:
        tv = house.lounge
        await house.peer.update({tv.entities.input_entity_id: "HDMI 1"})
        with pytest.raises(ConnectionError):
            await house.prepare()
        assert not house.attempts()
        await tv.sync()
        await tv.set_online("tv", False)
        assert tv.entities.tv_entity_id not in house.bus.states
        with pytest.raises(ConnectionError):
            await house.prepare()
        await tv.set_online("tv", True)
        await tv.set_online("shield", False)
        assert tv.entities.ready_entity_id not in house.bus.states
        assert await house.prepare(house.study)
        await tv.set_online("shield", True)
        await tv.manual("network", False)
        with pytest.raises(ConnectionError):
            await house.prepare()
        assert house.study.prepared
        await tv.manual("network", True)
        tv.failed.add("launch_plex")
        with pytest.raises(ConnectionError):
            await house.prepare()
        assert house.attempts().count("launch_plex") == 2
        assert tv.shield.app == "home" and not tv.prepared


@pytest.mark.parametrize("intervention", ["manual", "stale", "disconnect"])
async def test_guard_at_actual_end_effect(intervention: str) -> None:
    async with household() as house:
        tv = house.lounge
        assert await house.prepare()
        idle = DestinationSnapshot(3)
        current = idle
        with pytest.raises(ConnectionError):
            await tv.end_action("off", idle)
        tv.delay_ms["off"] = 500

        async def finish() -> None:
            with tv.guard(lambda: current == idle), pytest.raises(ConnectionError):
                await tv.end_action("off", idle)

        task = house.clock.spawn(finish(), name="off")
        await house.clock.advance(499)
        assert house.attempts()[-1] == "off" and not task.done()
        if intervention == "manual":
            await tv.manual("input", "HDMI 2")
        elif intervention == "disconnect":
            await house.peer.disconnect()
        else:
            current = DestinationSnapshot(4)
        await house.clock.advance(1000)
        assert task.done() and tv.tv.power
        assert all(
            event.action != "off" or event.outcome != "applied"
            for event in house.world.since(0)
        )


async def test_manual_controls_and_eligible_ends() -> None:
    async with household() as house:
        tv = house.lounge
        with pytest.raises(ValueError):
            await tv.manual("ready", True)
        with pytest.raises(ValueError):
            await tv.manual("input", "bad")
        assert not house.interventions
        await tv.manual("power", True)
        await tv.manual("player", True)
        await tv.manual("input", "HDMI 1")
        await tv.manual("app", "plex")
        await tv.manual("ready", False)
        assert not tv.prepared
        await tv.manual("ready", True)
        assert tv.prepared and not house.attempts()
        with tv.guard(lambda: True):
            await tv.end_action("home", DestinationSnapshot(5))
            assert tv.shield.app == "home" and not tv.shield.ready
            await tv.end_action("off", DestinationSnapshot(5))
        assert not tv.tv.power and tv.shield.power
        await tv.manual("player", False)
        assert not tv.shield.power
        assert len(house.interventions) == 7
