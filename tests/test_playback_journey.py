# SPDX-License-Identifier: AGPL-3.0-only

from pathlib import Path

import httpx
import pytest
from test_cards import artwork_fixture
from test_pairing import CARDS, HEADERS, READERS, SESSIONS, Writer, selection
from test_playback_api import Player
from test_plex_settings import (
    ACCOUNT_TOKEN,
    SELECTION,
    SETTINGS,
    PlexFixture,
    page,
    settings_client,
)
from test_readers import DESTINATION, DESTINATIONS

from beepcorn.app import create_app
from beepcorn.playback_api import Pipeline, PlayerPort
from beepcorn.scan_dispatcher import DestinationSnapshot, PlaybackIntent


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.anyio
async def test_library_to_verified_episode_after_restart(tmp_path: Path):
    plex = PlexFixture()
    plex.catalogue_pages = {
        ("1", 0): page(0, 0),
        ("2", 0): page(0, 1, {"ratingKey": "41", "type": "show", "title": "Orbit"}),
    }
    async with settings_client(tmp_path, plex) as client:
        assert (
            await client.put(
                SETTINGS, json=SELECTION | {"token": ACCOUNT_TOKEN}, headers=HEADERS
            )
        ).is_success
        assert (await client.post("/api/v1/catalogue/sync", headers=HEADERS)).is_success
        item = (await client.get("/api/v1/catalogue?q=Orbit")).json()["items"][0]
        target = {key: item[key] for key in ("kind", "server_id", "title")}
        target["media_key"] = item["rating_key"]
        batch = await client.post(
            CARDS + "/batch", json={"cards": [{"target": target}]}, headers=HEADERS
        )
        card_id = batch.json()[0]["id"]
        path = f"{CARDS}/{card_id}"
        assert (
            await client.post(
                path + "/artwork", content=artwork_fixture("red"), headers=HEADERS
            )
        ).is_success
        design = await client.post(
            path + "/design-revisions", json={"template": "framed"}, headers=HEADERS
        )
        revision = design.json()["revision"]
        pdf = await client.post(
            "/api/v1/print/pdf",
            json={"cards": [{"card_id": card_id, "revision": revision}]},
            headers=HEADERS,
        )
        assert pdf.content.startswith(b"%PDF")
        assert (
            await client.put(
                f"{path}/design-revisions/{revision}/print-state",
                json={"printed": True},
                headers=HEADERS,
            )
        ).is_success
        key = (
            await client.post(DESTINATIONS, json=DESTINATION, headers=HEADERS)
        ).json()["id"]
        reader = (
            await client.post(
                READERS,
                json={
                    "name": "Desk",
                    "ha_device_id": "desk",
                    "role": "both",
                    "destination_id": key,
                    "plex_profile_id": "child",
                },
                headers=HEADERS,
            )
        ).json()["id"]

    class SeriesPlayer(Player):
        async def progress(self, intent: PlaybackIntent):
            assert intent.card.id == card_id and intent.card.kind == "series"
            return await super().progress(intent)

    player = SeriesPlayer()
    player.key = key
    writer = Writer()
    ports: dict[str, PlayerPort] = {key: player}
    app = create_app(
        tmp_path,
        plex_transport=httpx.MockTransport(plex.respond),
        pairing_ports={"desk": writer},
        playback_ports=ports,
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="https://fixture.test",
            headers=HEADERS,
        ) as client,
    ):
        pipe: Pipeline = app.state.playback
        assert (
            await client.post(
                SESSIONS, json={**selection(reader), "card_ids": [card_id]}
            )
        ).status_code == 201
        assert not pipe.pairing.present("desk", None)
        pipe.pairing.readback(*writer.writes[0])
        payload = {
            "event_type": "tag_scanned",
            "data": {"device_id": "desk", "tag_id": writer.writes[0][2]},
        }
        assert (await pipe.scan(payload)).outcome == "ignored"
        assert not player.commands
        saved = (await client.get(path)).json()
        assert saved["paired"] and saved["current_design"]["printed"]
        pipe.pairing.removed("desk")
        assert (await pipe.scan(payload)).outcome == "submitted"
        prior = player.state
        assert (
            prior.session
            and prior.session.media_key == "one"
            and prior.session.profile_id == "child"
        )
        assert (await pipe.scan(payload)).outcome == "ignored"
        player.state = DestinationSnapshot(prior.revision + 1)
        await pipe.ended(key, prior, player.state, "completed")
        assert player.commands == [
            "wake_player",
            "wake_tv",
            "select_input",
            "launch_plex",
            "switch",
            "one",
        ]
        entries = (await client.get("/api/v1/activity?kind=playback_outcome")).json()[
            "entries"
        ]
        assert [entry["outcome"] for entry in entries] == ["success"]
