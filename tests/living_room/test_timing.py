# SPDX-License-Identifier: AGPL-3.0-only

from pathlib import Path

import pytest
from test_pairing import HEADERS, SESSIONS, Writer, seed, selection
from test_pairing import running as pairing
from test_playback_api import TAG, running

from beepcorn.media_selector import MediaProgress
from beepcorn.playback_policy import PlaybackPolicy
from beepcorn.playback_session import EndPolicy
from beepcorn.playback_settings import Preferences
from beepcorn.scan_dispatcher import DestinationSnapshot, ObservedSession
from beepcorn.timing import Timing
from dev.living_room.clock import Clock

pytestmark = [pytest.mark.anyio, pytest.mark.usefixtures("playback_only")]


async def test_pairing_lease_boundary(tmp_path: Path) -> None:
    clock = Clock()
    async with pairing(
        tmp_path, Writer(), timing=Timing(clock.monotonic, clock.sleep)
    ) as (client, _):
        reader = await seed(client)
        started = await client.post(SESSIONS, json=selection(reader), headers=HEADERS)
        url = f"{SESSIONS}/{started.json()['id']}"
        for delta, expected in ((299999, "present"), (1, "expired"), (1, "expired")):
            await clock.advance(delta)
            assert (await client.get(url)).json()["status"] == expected


@pytest.mark.parametrize("offset", [-1, 0, 1])
async def test_confirmation_boundary(tmp_path: Path, offset: int) -> None:
    clock = Clock()
    async with running(tmp_path, timing=Timing(clock.monotonic, clock.sleep)) as (
        _,
        pipe,
        player,
        _,
        _,
    ):
        player.state = DestinationSnapshot(
            4, ObservedSession("other", "owner", "other", "playing")
        )
        assert (await pipe.scan(TAG)).outcome == "confirm"
        pipe.pairing.removed("desk")
        await clock.advance(5000 + offset)
        assert (await pipe.scan(TAG)).outcome == (
            "submitted" if offset < 0 else "confirm"
        )
        assert bool(player.commands) == (offset < 0)


async def test_selector_on_both_grants_and_exact_end_delay(tmp_path: Path) -> None:
    clock = Clock()
    choices = []

    def choose(keys: tuple[str, ...]) -> str:
        choices.append(keys)
        return keys[0]

    async with running(
        tmp_path, timing=Timing(clock.monotonic, clock.sleep), choose=choose
    ) as (_, pipe, player, _, _):
        pipe.configure(
            Preferences(
                policy=PlaybackPolicy(episode_limit=2),
                end=EndPolicy(action="off", delay_seconds=86400),
            )
        )
        player.items = tuple(
            MediaProgress(key, watched=True) for key in ("a", "b", "c")
        )
        assert (await pipe.scan(TAG)).outcome == "submitted"
        for _ in range(2):
            prior = player.state
            player.state = DestinationSnapshot(prior.revision + 1)
            clock.spawn(
                pipe.ended(player.key, prior, player.state, "completed"), name="end"
            )
            await clock.settle()
        assert choices == [("a", "b", "c"), ("b", "c")]
        await clock.advance(86399999)
        assert player.commands[-2:] == ["a", "b"]
        await clock.advance(1)
        assert player.commands[-1] == "off"
        await clock.advance(1)
        assert player.commands.count("off") == 1
        await clock.close()


async def test_pin_expiry_and_empty_registry(tmp_path: Path) -> None:
    from beepcorn.app import create_app

    clock = Clock()
    ports = {}
    app = create_app(
        tmp_path, timing=Timing(clock.monotonic, clock.sleep), pairing_ports=ports
    )
    async with app.router.lifespan_context(app):
        ports["desk"] = Writer()
        assert app.state.pairing.ports["desk"] is ports["desk"]
        sign_in = app.state.plex_sign_in
        attempt = sign_in.start(None, "fixture", 15)
        await clock.advance(14999)
        assert sign_in.find(attempt.id, None).status == "pending"
        await clock.advance(1)
        assert sign_in.find(attempt.id, None).status == "expired"
