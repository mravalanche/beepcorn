# SPDX-License-Identifier: AGPL-3.0-only

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path

import httpx
import pytest
from test_plex_transport import ATLAS, SELECTION, SETTINGS, configure, household
from test_television import household as devices

from beepcorn.playback import play
from beepcorn.playback_policy import PlaybackPolicy
from beepcorn.plex_playback import PlaybackError
from beepcorn.scan_dispatcher import DestinationSnapshot, PlaybackIntent, ScanCard
from beepcorn.timing import Timing
from dev.living_room.destination import Destination
from dev.living_room.library import SERVER, Library
from dev.living_room.player import Client
from dev.living_room.plex_transport import PlexTransport
from dev.living_room.sessions import Sessions
from dev.living_room.world import Actor, World

pytestmark = pytest.mark.anyio


@asynccontextmanager
async def configured(
    path: Path,
) -> AsyncIterator[tuple[Destination, PlaybackIntent, httpx.AsyncClient]]:
    async with devices() as house:
        clock = house.clock
        transport = PlexTransport(
            World(clock, [Actor(alias="plex", kind="plex")]), Library(), ATLAS
        )
        async with household(path, transport) as (client, app):
            await configure(client)
            assert (await client.post("/api/v1/catalogue/sync")).status_code == 200
            card = (
                await client.post(
                    "/api/v1/cards",
                    json={
                        "target": {
                            "server_id": SERVER.id,
                            "kind": "series",
                            "media_key": "50",
                            "title": "Saved snapshot",
                        }
                    },
                )
            ).json()
            entities = house.lounge.entities
            key = (
                await client.post(
                    "/api/v1/playback-destinations",
                    json={
                        "name": "Lounge",
                        "tv_entity_id": entities.tv_entity_id,
                        "input_entity_id": entities.input_entity_id,
                        "input_source": entities.input_source,
                        "player_entity_id": entities.player_entity_id,
                    },
                )
            ).json()["id"]
            reader = (
                await client.post(
                    "/api/v1/readers",
                    json={
                        "name": "Desk",
                        "ha_device_id": "desk",
                        "role": "both",
                        "plex_profile_id": "701",
                        "destination_id": key,
                    },
                )
            ).json()
            dest = Destination(
                app.state.database,
                key,
                house.lounge,
                Sessions(house.world, transport.library),
                transport,
                Client(),
                current=lambda: True,
                on_loss=lambda: app.state.playback.destination_lost(key),
            )
            house.lounge.on_intervention = dest.player.invalidate
            intent = PlaybackIntent(
                "start",
                reader["id"],
                key,
                "701",
                ScanCard(card["id"], "series"),
                await dest.snapshot(),
                1,
            )
            yield dest, intent, client


async def launch(dest: Destination, intent: PlaybackIntent):
    clock = dest.sessions.world.clock
    return await play(
        dest,
        intent,
        "first",
        PlaybackPolicy(),
        timing=Timing(clock.monotonic, clock.sleep, clock.timeout),
    )


async def test_real_card_profile_start_control_and_end(tmp_path: Path) -> None:
    async with configured(tmp_path) as (dest, intent, _):
        clock = dest.sessions.world.clock
        dest.player.client.observation_ms = 25
        job = clock.spawn(launch(dest, intent), name="play")
        await clock.advance(24)
        assert not job.done() and not (await dest.snapshot()).available
        await clock.advance(1)
        result = job.result()
        assert (
            result.woke_tv and result.selection and result.selection.offset_ms == 330000
        )
        assert (
            result.session.card_id == intent.card.id
            and result.session.media_key == "511"
        )
        assert result.session.profile_id == "701"
        paused = await launch(
            dest, replace(intent, action="pause", expected=await dest.snapshot())
        )
        assert paused.session.status == "paused"
        await launch(
            dest, replace(intent, action="resume", expected=await dest.snapshot())
        )
        await clock.advance(870000)
        idle = await dest.snapshot()
        assert idle.available and not idle.session
        await dest.end_action("off", idle)
        assert not dest.television.tv.power


@pytest.mark.parametrize(
    "change", ["reader", "selection", "removed", "overrides", "missing"]
)
async def test_stale_target_before_delayed_effect(tmp_path: Path, change: str) -> None:
    async with configured(tmp_path) as (dest, intent, client):
        clock = dest.sessions.world.clock
        dest.television.delay_ms["wake_player"] = 100

        async def reject():
            with pytest.raises((PlaybackError, OSError)):
                await launch(dest, intent)

        pending = clock.spawn(reject(), name="launch")
        await clock.advance(99)
        assert not pending.done()
        if change == "reader":
            assert (
                await client.delete("/api/v1/readers/" + intent.reader_id)
            ).status_code == 204
        elif change == "selection":
            response = await client.put(
                SETTINGS, json=SELECTION | {"library_ids": ["1"]}
            )
            assert response.status_code == 200
        elif change == "removed":
            dest.sessions.library.set_available("50", False)
        elif change == "overrides":
            response = await client.patch(
                f"/api/v1/cards/{intent.card.id}",
                json={"playback_overrides": {"episode_limit": 2}},
            )
            assert response.status_code == 200
        else:
            assert (
                await client.delete(f"/api/v1/cards/{intent.card.id}")
            ).status_code == 204
        await clock.advance(1)
        assert pending.done() and not dest.television.shield.power
        assert dest.sessions.current("lounge") is None


async def test_manual_takeover_prevents_control_and_conditional_off(
    tmp_path: Path,
) -> None:
    async with configured(tmp_path) as (dest, intent, _):
        await launch(dest, intent)
        before = await dest.snapshot()
        await dest.television.manual("input", "HDMI 2")
        after = await dest.snapshot()
        assert after.session and not after.session.card_id
        with pytest.raises(PlaybackError):
            await dest.control(replace(intent, expected=before, action="pause"))
        with pytest.raises(ConnectionError):
            await dest.end_action("off", DestinationSnapshot(before.revision))
        assert dest.television.tv.power
