# SPDX-License-Identifier: AGPL-3.0-only
"""Real application ports, synthetic HA replies and a GET-only Plex server."""

import json
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import update

from beepcorn.cards import bindings, cards
from beepcorn.db import create_database_engine, migrate_database
from beepcorn.ha_bus import Bus, Entity
from beepcorn.ha_player import Player
from beepcorn.ha_screen import PLEX, TRANSPORT
from beepcorn.pairing import Pairing
from beepcorn.playback_api import Pipeline, PlayerPort, WebPlay
from beepcorn.playback_settings import Preferences
from beepcorn.plex_playback import PlaybackError
from beepcorn.plex_settings import plex_settings
from beepcorn.readers import DestinationView, destinations, readers

pytestmark = pytest.mark.anyio
TV = "media_player.panel"
SHIELD = "media_player.android"
CLIENT = "media_player.plex"
SCAN = "button.scan_clients"
ORIGIN = "https://server.test"
TAG = {"event_type": "tag_scanned", "data": {"device_id": "phone", "tag_id": "fixture"}}


@pytest.fixture
def anyio_backend():
    return "asyncio"


class Rig:
    def __init__(self, path: Path, *, idle_probe=False, standby=False):
        app = FastAPI()
        self.engine = create_database_engine(path)
        migrate_database(self.engine)
        config = DestinationView(
            id=uuid4(),
            name="Screen",
            tv_entity_id=TV,
            input_entity_id=TV,
            input_source="HDMI 1",
            player_entity_id=SHIELD,
            plex_entity_id=CLIENT,
            scan_entity_id=SCAN,
        )
        self.key = str(config.id)
        self.reader = uuid4()
        with self.engine.begin() as db:
            db.execute(
                update(plex_settings).values(
                    token="fixture-account",
                    selection={
                        "account_profile_id": "17",
                        "server_id": "local",
                        "server_url": ORIGIN,
                        "library_ids": ["1"],
                    },
                )
            )
            db.execute(destinations.insert().values(**config.model_dump(mode="json")))
            db.execute(
                readers.insert().values(
                    id=str(self.reader),
                    name="Phone",
                    role="playback",
                    ha_device_id="phone",
                    plex_profile_id="17",
                    destination_id=self.key,
                )
            )
            for i, key in enumerate(["123", "124", "125"], 1):
                db.execute(
                    cards.insert().values(
                        id=i,
                        server_id="local",
                        kind="series" if i == 3 else "film",
                        media_key=key,
                        title="Same title",
                        playback_overrides={"film_start": "resume"} if i == 2 else {},
                    )
                )
            db.execute(bindings.insert().values(card_id=1, tag_id="fixture"))
        self.socket = Mock()
        self.socket.send = AsyncMock(side_effect=self.send)
        self.bus = Bus(self.socket, lambda: True)
        self.bus.connected = True
        self.bus.registry = {
            SHIELD: {"platform": "androidtv_remote"},
            CLIENT: {
                "platform": "plex",
                "unique_id": "local:shield",
                "config_entry_id": "server",
            },
            SCAN: {
                "platform": "plex",
                "unique_id": "plex-scan_clients-local",
                "config_entry_id": "server",
            },
        }
        self.bus.states = {
            TV: Entity("off", {}) if standby else Entity("on", {"source": "HDMI 1"}),
            SHIELD: Entity("off", {}) if standby else Entity("on", {"app_id": PLEX}),
            SCAN: Entity("unknown", {}),
            CLIENT: Entity("unavailable", {})
            if standby
            else Entity("idle", {"supported_features": TRANSPORT}),
        }
        self.bus.services = {
            "media_player": {
                s: {}
                for s in (
                    "turn_on",
                    "select_source",
                    "play_media",
                    "media_play",
                    "media_pause",
                    "media_seek",
                    "media_stop",
                )
            },
            "button": {"press": {}},
        }
        self.calls: list[tuple[str, str, dict[str, Any]]] = []
        self.rows: list[dict[str, Any]] = []
        self.fault = ""
        self.idle_id: str | None = "17"
        self.transport = httpx.MockTransport(self.plex)
        app.state.plex_transport = self.transport
        app.state.plex_token_override = None
        ports: dict[str, PlayerPort] = {}
        self.pipe = app.state.playback = Pipeline(
            self.engine, Pairing(self.engine, {}), ports, None
        )
        self.player = Player(
            self.bus, config, app, idle_profile=self.probe if idle_probe else None
        )
        ports[self.key] = self.player
        self.bus.changed = self.player.changed

    def probe(self, server: str, machine: str):
        assert (server, machine) == ("local", "shield")
        result = self.idle_id
        if self.fault == "profile_changed":
            self.idle_id = "19"
        return result

    def change(self, key: str, state: str, **attrs):
        self.bus.states[key] = Entity(state, attrs)
        self.bus.changed({key})

    def play(self, key="99", session="previous", offset=0, status="playing"):
        self.rows = [
            {
                "ratingKey": key,
                "viewOffset": offset,
                "Player": {"machineIdentifier": "shield", "state": status},
                "User": {"id": "17", "title": "tester"},
                "Session": {"id": session},
            }
        ]
        self.change(
            CLIENT,
            status,
            username="tester",
            media_content_id=int(key),
            supported_features=TRANSPORT,
        )

    def plex(self, req: httpx.Request):
        assert req.method == "GET" and "token" not in str(req.url).lower()
        token = req.headers.get("x-plex-token")
        if req.url.host == "plex.tv":
            assert token == "fixture-account"
            return httpx.Response(
                200,
                json={"username": "tester", "id": 17, "protected": self.fault == "pin"},
            )
        if req.url.host == "clients.plex.tv":
            assert token == "fixture-account"
            return httpx.Response(
                200,
                json=[
                    {
                        "clientIdentifier": "local",
                        "provides": "server",
                        "accessToken": "fixture-server",
                        "connections": [{"uri": ORIGIN}],
                    }
                ],
            )
        assert req.url.host == "server.test"
        if req.url.path == "/identity":
            assert not token
            return httpx.Response(
                200, text='<MediaContainer machineIdentifier="local"/>'
            )
        assert token == "fixture-server"
        if req.url.path == "/status/sessions":
            entries = self.rows
        elif req.url.path.endswith("/allLeaves"):
            page = int(req.url.params["X-Plex-Container-Start"])
            return httpx.Response(
                200,
                json={
                    "MediaContainer": {
                        "size": 1,
                        "offset": page,
                        "totalSize": 2,
                        "Metadata": [
                            {
                                "type": "episode",
                                "grandparentRatingKey": "125",
                                "ratingKey": str(
                                    9 if self.fault == "duplicate" else 9 - page
                                ),
                                "viewOffset": page * 300,
                            }
                        ],
                    }
                },
            )
        else:
            assert (
                req.url.path.startswith("/library/metadata/")
                and req.url.params["skipRefresh"] == "1"
            )
            key = req.url.path.split("/")[-1]
            entries = [
                {
                    "ratingKey": key,
                    "type": "show" if key == "125" else "movie",
                    "librarySectionID": "2" if self.fault == "library" else "1",
                    "viewOffset": 31415,
                    "title": "Same title",
                }
            ]
            if self.fault == "duplicate":
                entries *= 2
            if self.fault == "missing":
                return httpx.Response(404)
            if self.fault == "removed":
                with self.engine.begin() as db:
                    db.execute(bindings.delete())
        return httpx.Response(
            200, json={"MediaContainer": {"size": len(entries), "Metadata": entries}}
        )

    async def send(self, raw):
        call = json.loads(raw)
        assert call["type"] == "call_service"
        key, service, data = (
            call["target"]["entity_id"],
            call["service"],
            call["service_data"],
        )
        self.calls.append((key, service, data))
        if key == SHIELD:
            if service == "turn_on":
                self.change(key, "on", app_id="com.google.android.tvlauncher")
            else:
                assert data == {
                    "media_content_type": "url",
                    "media_content_id": "plex://",
                }
                self.change(key, "on", app_id=PLEX)
        elif key == TV:
            self.change(key, "on", source=data.get("source", "HDMI 2"))
        elif key == SCAN:
            self.change(CLIENT, "idle", supported_features=TRANSPORT)
        elif key == CLIENT:
            if service == "play_media":
                payload = json.loads(data["media_content_id"])
                if self.fault != "stale":
                    self.play(
                        "877"
                        if self.fault == "wrong_item"
                        else str(payload["plex_key"]),
                        "fresh",
                        round(payload["offset"] * 1000),
                    )
                if self.fault == "wrong_user":
                    self.rows[0]["User"]["id"] = "23"
                if self.fault == "wrong_offset":
                    self.rows[0]["viewOffset"] = 12000
                if self.fault == "missing_offset":
                    del self.rows[0]["viewOffset"]
                if self.fault == "intervention":
                    self.change(TV, "on", source="HDMI 2")
                if self.fault == "disconnect":
                    self.bus.invalidate()
                    return
            elif service == "media_stop":
                self.rows.clear()
                self.change(CLIENT, "idle", supported_features=TRANSPORT)
            else:
                row = self.rows[0]
                status = {
                    "media_play": "playing",
                    "media_pause": "paused",
                    "media_seek": row["Player"]["state"],
                }[service]
                self.play(
                    row["ratingKey"],
                    "fresh",
                    0 if service == "media_seek" else row["viewOffset"],
                    status,
                )
        else:
            pytest.fail("unexpected target")
        self.bus.dispatch({"type": "result", "id": call["id"], "success": True})

    async def web(self, card=1):
        first = await self.pipe.route(self.reader, card)
        if first.outcome == "confirm":
            assert first.confirmation
            return await self.pipe.route(
                self.reader, card, confirmation=first.confirmation
            )
        return first

    async def stop(self, card=1):
        return await self.pipe.stop(
            WebPlay(reader_id=self.reader, card_id=card, action="stop")
        )


async def test_confirmed_switch_and_transport(tmp_path: Path):
    rig = Rig(tmp_path)
    rig.play()
    assert not rig.player.reasons()
    assert (await rig.stop()).outcome == "unavailable" and not rig.calls
    assert (await rig.web(2)).outcome == "submitted"
    key, action, data = rig.calls[0]
    assert (
        key == CLIENT
        and action == "play_media"
        and data["media_content_type"] == "movie"
    )
    assert json.loads(data["media_content_id"]) == {
        "plex_key": 124,
        "username": "tester",
        "offset": 31.415,
        "continuous": False,
        "resume": False,
    }
    assert (await rig.web(2)).outcome == "submitted"
    assert (await rig.web(2)).outcome == "submitted"
    assert (await rig.stop()).outcome == "unavailable"
    assert (await rig.stop(2)).outcome == "submitted"
    assert (await rig.stop(2)).outcome == "unavailable"
    assert [call[1] for call in rig.calls] == [
        "play_media",
        "media_pause",
        "media_play",
        "media_stop",
    ]


async def test_restart_and_state_loss(tmp_path: Path):
    rig = Rig(tmp_path, idle_probe=True)
    rig.pipe.configure(Preferences(film_rescan="restart"))
    assert (await rig.web(2)).outcome == "submitted"
    assert (await rig.web(2)).outcome == "submitted"
    assert rig.calls[-1] == (CLIENT, "media_seek", {"seek_position": 0})
    rig.change(TV, "on", source="HDMI 2")
    rig.change(TV, "on", source="HDMI 1")
    assert (await rig.stop(2)).outcome == "unavailable"
    assert (await rig.pipe.route(rig.reader, 2)).outcome == "confirm"
    assert len(rig.calls) == 2


@pytest.mark.parametrize("phone", [False, True])
async def test_standby_with_positive_simulated_idle_identity(
    tmp_path: Path, phone: bool
):
    rig = Rig(tmp_path, idle_probe=True, standby=True)
    outcome = await rig.pipe.scan(TAG, scan_only=True) if phone else await rig.web()
    assert outcome.outcome == "submitted"
    assert [(key, service) for key, service, _ in rig.calls] == [
        (SHIELD, "turn_on"),
        (TV, "turn_on"),
        (TV, "select_source"),
        (SHIELD, "play_media"),
        (SCAN, "press"),
        (CLIENT, "play_media"),
    ]
    assert json.loads(rig.calls[-1][2]["media_content_id"])["offset"] == 0
    assert (await rig.pipe.scan(TAG, scan_only=True)).outcome == "ignored"


@pytest.mark.parametrize(
    "fault",
    [
        "unknown",
        "profile_changed",
        "pin",
        "library",
        "duplicate",
        "missing",
        "removed",
        "browse_only",
        "server",
        "busy",
        "series",
        "ambiguous",
        "conflict",
    ],
)
async def test_preflight_blocks_effects(tmp_path: Path, fault: str):
    rig = Rig(tmp_path, idle_probe=fault != "unknown")
    rig.fault = fault
    if fault == "browse_only":
        rig.change(CLIENT, "idle", supported_features=131584)
        assert rig.player.reasons()
        assert not rig.player.screen.state().ready
        return
    if fault == "server":
        rig.bus.registry[CLIENT]["unique_id"] = "other:shield"
    if fault == "busy":
        rig.change(SHIELD, "on", app_id="unrelated")
    if fault in ("ambiguous", "conflict"):
        rig.play()
        if fault == "ambiguous":
            rig.rows *= 2
        else:
            rig.rows[0]["ratingKey"] = "98"
    result = (
        await rig.pipe.scan(TAG, scan_only=True)
        if fault == "removed"
        else await rig.web(3 if fault == "series" else 1)
    )
    assert result.outcome in ("failed", "mismatch", "unavailable")
    assert not rig.calls


async def test_unverified_idle_identity_blocks_wake(tmp_path: Path):
    rig = Rig(tmp_path, standby=True)
    assert (await rig.web()).outcome == "mismatch"
    assert not rig.calls


async def test_unknown_foreground_app_blocks_input_change(tmp_path: Path):
    rig = Rig(tmp_path, idle_probe=True)
    rig.change(SHIELD, "on")
    rig.change(TV, "on", source="HDMI 2")
    assert (await rig.web()).outcome == "mismatch"
    assert not rig.calls


@pytest.mark.parametrize(
    "fault",
    [
        "wrong_user",
        "wrong_item",
        "wrong_offset",
        "missing_offset",
        "intervention",
        "disconnect",
        "stale",
    ],
)
async def test_acknowledgement_without_matching_evidence_never_retries(
    tmp_path: Path, fault: str
):
    rig = Rig(tmp_path, idle_probe=True)
    rig.fault = fault
    if fault == "stale":
        with patch("beepcorn.ha_player.asyncio.sleep", side_effect=TimeoutError):
            assert (await rig.web()).outcome == "timeout"
    else:
        assert (await rig.web()).outcome != "submitted"
    assert len(rig.calls) == 1
    assert not rig.pipe.owners[rig.key].current
    assert (await rig.stop()).outcome == "unavailable"
    assert len(rig.calls) == 1


async def test_ordered_episode_reads_and_duplicate_rejection(tmp_path: Path):
    rig = Rig(tmp_path)
    account = await rig.player._access()
    episodes = await account.episodes("125")
    assert [(item.media_key, item.position_ms) for item in episodes] == [
        ("9", 0),
        ("8", 300),
    ]
    rig.fault = "duplicate"
    with pytest.raises(PlaybackError):
        await account.episodes("125")


async def test_lost_physical_binding_prevents_web_control(tmp_path: Path):
    rig = Rig(tmp_path, idle_probe=True)
    assert (await rig.pipe.scan(TAG, scan_only=True)).outcome == "submitted"
    with rig.engine.begin() as db:
        db.execute(bindings.delete())
    assert (await rig.web()).outcome == "mismatch"
    assert len(rig.calls) == 1


async def test_settings_change_revokes_card_authority(tmp_path: Path):
    rig = Rig(tmp_path, idle_probe=True)
    assert (await rig.web()).outcome == "submitted"
    rig.pipe.configure(Preferences())
    assert (await rig.web()).outcome == "mismatch"
    assert (await rig.stop()).outcome == "unavailable"
    assert len(rig.calls) == 1
