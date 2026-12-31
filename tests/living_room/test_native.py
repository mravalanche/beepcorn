# SPDX-License-Identifier: AGPL-3.0-only
"""Exercise production port registration against the room's isolated HA peer."""

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from beepcorn import auth, ha_runtime
from beepcorn.app import create_app
from beepcorn.cards import bindings
from beepcorn.ha_bus import Bus
from beepcorn.ha_player import Player
from beepcorn.readers import DestinationView
from dev.living_room.ha_peer import HA_TOKEN
from dev.living_room.library import SERVER
from dev.living_room.native import BOX, CLIENT, PROFILE, TV, NativePeer, NativeTransport
from dev.living_room.plex_transport import ACCOUNT_TOKEN

pytestmark = pytest.mark.anyio
READY = "/api/v1/settings/home-assistant/readiness"
PLAY = "/api/v1/play"
DEST = "/api/v1/playback-destinations"
CONFIG = {
    "name": "Room",
    "tv_entity_id": TV,
    "input_entity_id": TV,
    "input_source": "HDMI 1",
    "player_entity_id": BOX,
    "plex_entity_id": CLIENT,
}


@asynccontextmanager
async def room(
    path: Path, peer: NativePeer
) -> AsyncIterator[tuple[httpx.AsyncClient, FastAPI, dict[str, Any], str]]:
    app = create_app(path, plex_transport=NativeTransport(peer), catalogue_interval=0)
    async with (
        asyncio.timeout(12),
        peer.serve(ephemeral=True) as ha_url,
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="https://beepcorn.test",
            headers={"X-Beepcorn-Request": "1"},
        ) as client,
    ):
        assert (await client.get(READY)).status_code == 403
        secret = auth.issue_bootstrap_secret(app.state.database)
        assert (
            await client.post(
                "/api/v1/auth/setup",
                json={"mode": "disabled", "bootstrap_secret": secret},
            )
        ).is_success
        assert (
            await client.put(
                "/api/v1/settings/plex",
                json={
                    "server_id": SERVER.id,
                    "server_url": SERVER.https_origins[0],
                    "library_ids": ["1"],
                    "token": ACCOUNT_TOKEN,
                },
            )
        ).is_success
        card = (
            await client.post(
                "/api/v1/cards",
                json={
                    "target": {
                        "kind": "film",
                        "server_id": SERVER.id,
                        "media_key": "44",
                        "title": "Beyond the Sound",
                    }
                },
            )
        ).json()["id"]
        with app.state.database.begin() as db:
            db.execute(bindings.insert().values(card_id=card, tag_id="prop"))
        key = (await client.post(DEST, json=CONFIG)).json()["id"]
        reader = (
            await client.post(
                "/api/v1/readers",
                json={
                    "name": "Phone",
                    "role": "playback",
                    "ha_device_id": "phone",
                    "destination_id": key,
                    "plex_profile_id": PROFILE.id,
                },
            )
        ).json()["id"]
        assert (
            await client.patch(
                "/api/v1/settings",
                json={"home_assistant_url": ha_url, "home_assistant_token": HA_TOKEN},
            )
        ).is_success
        while not (await client.get(READY)).json()["connected"]:
            await asyncio.sleep(0.01)
        yield client, app, {"reader_id": reader, "card_id": card}, key


@pytest.mark.parametrize("mode", ["normal", "lost", "rejected", "intervention"])
async def test_web_play_and_reconcile(tmp_path: Path, mode: str):
    peer = NativePeer()
    async with room(tmp_path, peer) as (client, app, body, key):
        report = (await client.get(READY)).json()
        assert report["destinations"][key] == []
        assert "Scan only" in report["readers"][body["reader_id"]][0]
        first = (await client.post(PLAY, json=body)).json()
        assert first["outcome"] == "confirm" and not peer.commands
        peer.drop_reply = mode == "lost"
        peer.reject = mode == "rejected"
        result = (
            await client.post(PLAY, json=body | {"confirmation": first["confirmation"]})
        ).json()
        assert len(peer.commands) == 1
        command = peer.commands[0]
        assert command["target"] == {"entity_id": CLIENT}
        assert (
            command["domain"] == "media_player" and command["service"] == "play_media"
        )
        payload = json.loads(command["service_data"]["media_content_id"])
        assert payload == {
            "plex_key": 44,
            "username": PROFILE.name,
            "continuous": False,
            "resume": False,
            "offset": 0,
        }
        if mode == "lost":
            while (
                peer.tag_subscriptions < 2
                or not (await client.get(READY)).json()["connected"]
            ):
                await asyncio.sleep(0.01)
            assert result["outcome"] != "submitted"
            assert len(peer.commands) == 1
            assert peer.entity_subscriptions == peer.tag_subscriptions == 2
            return
        assert peer.entity_subscriptions == peer.tag_subscriptions == 1
        if mode == "rejected":
            assert result["outcome"] != "submitted"
            return
        assert result["outcome"] == "submitted"
        if mode == "intervention":
            await peer.change(TV, {"+": {"a": {"source": "Other"}}})
            while app.state.playback.owners[key].current:
                await asyncio.sleep(0.01)
        stop = (await client.post(PLAY, json=body | {"action": "stop"})).json()
        if mode == "intervention":
            assert len(peer.commands) == 1 and stop["outcome"] != "submitted"
        else:
            assert stop["outcome"] == "submitted"
            assert [c["service"] for c in peer.commands] == ["play_media", "media_stop"]
            assert "username" not in app.state.household.bus.states[CLIENT].attributes


@pytest.mark.parametrize("proof", [True, False])
async def test_phone_needs_machine_proof(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, proof: bool
):
    peer = NativePeer()
    peer.key = None
    if proof:

        class FixturePlayer(Player):
            def __init__(self, bus: Bus, config: DestinationView, app: FastAPI):
                super().__init__(
                    bus,
                    config,
                    app,
                    idle_profile=lambda server, machine: (
                        PROFILE.id if (server, machine) == (SERVER.id, "box") else None
                    ),
                )

        monkeypatch.setattr(ha_runtime, "Player", FixturePlayer)
    async with room(tmp_path, peer) as (client, app, _body, key):
        await peer.phone("prop")
        await peer.phone("prop")
        # The ordered attribute update fences both scan frames.
        await peer.change(TV, {"+": {"a": {"volume_level": 0.2}}})
        while (
            "volume_level" not in app.state.household.bus.states[TV].attributes
            or app.state.household.readers.tasks
        ):
            await asyncio.sleep(0.01)
        assert "/status/sessions" in app.state.plex_transport.reads
        assert len(peer.commands) == int(proof)
        if proof:
            assert app.state.playback.owners[key].current
        assert (
            await client.put(DEST + "/" + key, json=CONFIG | {"input_source": "HDMI 2"})
        ).is_success
        while (
            peer.tag_subscriptions < 2
            or not (await client.get(READY)).json()["connected"]
        ):
            await asyncio.sleep(0.01)
        assert app.state.household.players[key].screen.config.input_source == "HDMI 2"
        assert not app.state.playback.owners[key].current
        assert len(peer.commands) == int(proof)


async def test_replaced_client_cannot_inherit_authority(tmp_path: Path):
    peer = NativePeer()
    async with room(tmp_path, peer) as (client, app, body, key):
        peer.machine = "replacement"
        await peer.disconnect()
        while (
            peer.tag_subscriptions < 2
            or not (await client.get(READY)).json()["connected"]
        ):
            await asyncio.sleep(0.01)
        assert key not in app.state.household.players
        assert "replacement" in (await client.get(READY)).json()["destinations"][key][0]
        assert (await client.post(PLAY, json=body)).json()["outcome"] == "unavailable"
        assert not peer.commands
        assert (await client.put(DEST + "/" + key, json=CONFIG)).is_success
        while (
            peer.tag_subscriptions < 3
            or not (await client.get(READY)).json()["connected"]
        ):
            await asyncio.sleep(0.01)
        assert key in app.state.household.players


async def test_event_permission_is_separate_from_web_control(tmp_path: Path):
    peer = NativePeer()
    peer.allow_tags = False
    async with room(tmp_path, peer) as (client, app, body, key):
        report = (await client.get(READY)).json()
        assert report["destinations"][key] == []
        assert "tag_scanned" in report["readers"][body["reader_id"]][0]
        assert not app.state.pairing_ports
        assert (await client.post(PLAY, json=body)).json()["outcome"] == "confirm"
        assert not peer.commands
