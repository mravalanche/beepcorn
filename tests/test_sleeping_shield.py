# SPDX-License-Identifier: AGPL-3.0-only

import asyncio

import pytest
from test_playback_session import Device

from beepcorn.playback import play
from beepcorn.playback_policy import PlaybackPolicy
from beepcorn.playback_session import EndPolicy, SessionOwner
from beepcorn.plex_playback import PlaybackError
from beepcorn.scan_dispatcher import (
    DestinationSnapshot,
    PlaybackIntent,
    ScanCard,
    ScanDispatcher,
    TagScan,
)


@pytest.mark.parametrize("wrong_user", [False, True])
def test_single_tap_from_standby(wrong_user):
    async def probe():
        owner = SessionOwner()
        device = Device()
        device.wrong = wrong_user
        dispatcher = ScanDispatcher()
        tap = TagScan("reader", "screen", "child", "tag", True, ScanCard(1, "series"))

        async def observe(destination: str):
            assert destination == "screen"
            return await device.snapshot()

        async def submit(intent: PlaybackIntent):
            result = await play(device, intent, "probe", PlaybackPolicy())
            owner.accept(intent, result, device.state, EndPolicy(action="off"))

        async def overflow(intent, key):
            raise AssertionError("Unexpected second episode")

        if wrong_user:
            with pytest.raises(PlaybackError, match="unverified"):
                await dispatcher.dispatch(tap, observe, submit)
            assert not owner.current
        else:
            assert (
                await dispatcher.dispatch(tap, observe, submit)
            ).outcome == "submitted"
            prior = device.state
            assert prior.session and prior.session.profile_id == "child"
            assert prior.session.media_key == "one"
            device.state = DestinationSnapshot(prior.revision + 1)
            await owner.finish(device, prior, device.state, "completed", overflow)
            assert not owner.current
        assert (await dispatcher.dispatch(tap, observe, submit)).outcome == "held"
        assert device.commands == [
            "wake_player",
            "wake_tv",
            "select_input",
            "launch_plex",
            "switch",
            "one",
        ] + ([] if wrong_user else ["off"])

    asyncio.run(probe())
