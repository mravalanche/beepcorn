# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
from dataclasses import replace
from typing import Literal

import pytest
from test_playback import INTENT, Screen

from beepcorn.playback import play
from beepcorn.playback_policy import PlaybackPolicy
from beepcorn.playback_session import EndPolicy, SessionOwner
from beepcorn.scan_dispatcher import DestinationSnapshot, PlaybackIntent


class Device(Screen):
    async def end_action(self, action, expected):
        assert self.state == expected
        self.commands.append(action)


async def journey(
    limit=1,
    reason: Literal["completed", "stopped", "unknown"] = "completed",
    awake=False,
    intervention="",
    action: Literal["leave", "home", "off"] = "off",
):
    device = Device()
    device.ready = awake
    owner = SessionOwner()
    policy = PlaybackPolicy(episode_limit=limit)
    intent = replace(INTENT, episode_budget=limit)
    result = await play(device, intent, "first", policy)
    owner.accept(
        intent, result, device.state, EndPolicy(action=action, delay_seconds=10)
    )

    async def advance(follow: PlaybackIntent, key: str):
        assert follow.episode_budget is not None and 0 < follow.episode_budget < limit
        return await play(device, follow, "second", policy, after_key=key)

    async def sleep(seconds: float):
        assert seconds == 10
        if intervention == "cancel":
            owner.cancel()
        if intervention == "disconnect":
            device.state = DestinationSnapshot(99, available=False)
        if intervention == "other":
            device.state = DestinationSnapshot(99, result.session)
        if intervention == "input":
            device.state = DestinationSnapshot(99)

    for _ in range(limit):
        prior = device.state
        device.state = DestinationSnapshot(prior.revision + 1)
        await owner.finish(device, prior, device.state, reason, advance, sleep=sleep)
        if not owner.current:
            break
    assert not owner.current
    return device.commands


def test_two_items_then_only_one_owned_power_off():
    assert asyncio.run(journey(2))[-3:] == ["one", "two", "off"]


@pytest.mark.parametrize("reason", ["stopped", "unknown"])
def test_manual_stop_or_ambiguity_ends_budget(reason):
    assert asyncio.run(journey(2, reason))[-1] == "one"


@pytest.mark.parametrize("intervention", ["cancel", "other", "disconnect", "input"])
def test_revoke_during_delay(intervention):
    assert asyncio.run(journey(intervention=intervention))[-1] == "one"


def test_never_switch_off_already_awake_tv():
    assert asyncio.run(journey(awake=True))[-1] == "one"
    assert asyncio.run(journey(awake=True, action="home"))[-1] == "home"
    assert asyncio.run(journey(action="leave"))[-1] == "one"


def test_duplicate_completion_cannot_claim_delay_twice():
    async def exercise():
        device = Device()
        owner = SessionOwner()
        result = await play(device, INTENT, "first", PlaybackPolicy())
        prior = device.state
        owner.accept(INTENT, result, prior, EndPolicy(action="off", delay_seconds=1))
        device.state = DestinationSnapshot(prior.revision + 1)

        async def unexpected(intent, key):
            raise AssertionError

        async def duplicate(seconds):
            await owner.finish(device, prior, device.state, "completed", unexpected)

        await owner.finish(
            device, prior, device.state, "completed", unexpected, sleep=duplicate
        )
        assert device.commands.count("off") == 1

    asyncio.run(exercise())


def test_revoke_queued_advance_while_waiting_for_lock():
    async def exercise():
        device = Device()
        owner = SessionOwner()
        policy = PlaybackPolicy(episode_limit=2)
        intent = replace(INTENT, episode_budget=2)
        result = await play(device, intent, "first", policy)
        prior = device.state
        owner.accept(intent, result, prior, EndPolicy())
        device.state = DestinationSnapshot(prior.revision + 1)

        async def unexpected(intent, key):
            raise AssertionError

        lock = asyncio.Lock()
        async with lock:
            task = asyncio.create_task(
                owner.finish(
                    device, prior, device.state, "completed", unexpected, lock=lock
                )
            )
            await asyncio.sleep(0)
            owner.cancel()
        await task

    asyncio.run(exercise())


def test_end_of_series_before_budget():
    assert asyncio.run(journey(3))[-3:] == ["one", "two", "off"]
