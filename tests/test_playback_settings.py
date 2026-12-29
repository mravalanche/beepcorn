# SPDX-License-Identifier: AGPL-3.0-only

from pathlib import Path

import pytest
from test_pairing import HEADERS
from test_playback_api import TAG, URL, running

from beepcorn.scan_dispatcher import DestinationSnapshot, ObservedSession

pytestmark = pytest.mark.anyio
SETTINGS = "/api/v1/settings/playback"


@pytest.fixture
def anyio_backend():
    return "asyncio"


async def test_persist_and_apply(tmp_path: Path):
    async with running(tmp_path) as (client, pipe, player, cues, _):
        initial = (await client.get(SETTINGS)).json()
        assert initial["policy"]["episode_limit"] == 1
        assert initial["end"]["action"] == "leave"
        settings = {
            **initial,
            "feedback": False,
            "series_rescan": "ignore",
            "policy": {**initial["policy"], "episode_limit": 2},
            "end": {"action": "home", "delay_seconds": 0},
        }
        assert (await client.put(SETTINGS, json=settings)).status_code == 403
        assert (
            await client.put(SETTINGS, json=settings, headers=HEADERS)
        ).json() == settings
        assert (await pipe.scan(TAG)).outcome == "submitted"
        pipe.pairing.removed("desk")
        assert (await pipe.scan(TAG)).outcome == "ignored"
        assert not cues
        for _ in range(2):
            prior = player.state
            player.state = DestinationSnapshot(prior.revision + 1)
            await pipe.ended(player.key, prior, player.state, "completed")
        assert player.commands[-3:] == ["one", "two", "home"]
    async with running(tmp_path) as (client, *_):
        assert (await client.get(SETTINGS)).json() == settings


@pytest.mark.parametrize(
    "invalid",
    [
        {"film_rescan": "next_episode"},
        {"confirmation_seconds": 0},
        {"confirmation_seconds": 301},
        {"feedback": 1},
        {"policy": {"episode_limit": False}},
        {"end": {"delay_seconds": -1}},
        {"end": {"action": "reboot"}},
    ],
)
async def test_invalid_settings_do_not_mutate(tmp_path: Path, invalid):
    async with running(tmp_path) as (client, *_):
        before = (await client.get(SETTINGS)).json()
        assert (
            await client.put(SETTINGS, json=invalid, headers=HEADERS)
        ).status_code == 422
        assert (await client.get(SETTINGS)).json() == before


async def test_policy_edit_invalidates_pending_confirmation(tmp_path: Path):
    async with running(tmp_path) as (client, _pipe, player, _cues, body):
        player.state = DestinationSnapshot(
            4, ObservedSession("other", "owner", "other", "playing")
        )
        token = (await client.post(URL, json=body, headers=HEADERS)).json()[
            "confirmation"
        ]
        await client.put(SETTINGS, json={"confirmation_seconds": 1}, headers=HEADERS)
        response = await client.post(
            URL, json={**body, "confirmation": token}, headers=HEADERS
        )
        assert response.json()["outcome"] == "unavailable"
        assert not player.commands


async def test_card_override_limits_global_budget(tmp_path: Path):
    async with running(tmp_path) as (client, pipe, player, _cues, _body):
        await client.put(
            SETTINGS, json={"policy": {"episode_limit": 2}}, headers=HEADERS
        )
        await client.patch(
            "/api/v1/cards/1",
            json={"playback_overrides": {"episode_limit": 1}},
            headers=HEADERS,
        )
        assert (await pipe.scan(TAG)).outcome == "submitted"
        prior = player.state
        player.state = DestinationSnapshot(prior.revision + 1)
        await pipe.ended(player.key, prior, player.state, "completed")
        assert player.commands[-1] == "one"
