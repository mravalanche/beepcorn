# SPDX-License-Identifier: AGPL-3.0-only
"""Loopback wire contract for the production adapters, separate from scenario time."""

import json
from pathlib import Path
from typing import Any

import httpx

from dev.living_room.clock import Clock
from dev.living_room.ha_peer import HAPeer, Subscription, result
from dev.living_room.library import PROFILES, SERVER, Library
from dev.living_room.plex_transport import SERVER_TOKEN, PlexTransport
from dev.living_room.world import Actor, World

TV = "media_player.lounge_tv"
BOX = "media_player.shield"
CLIENT = "media_player.plex"
PROFILE = PROFILES["account"]


class NativePeer(HAPeer):
    def __init__(self) -> None:
        super().__init__(
            World(
                Clock(),
                [Actor(alias="ha", kind="ha"), Actor(alias="plex", kind="plex")],
            )
        )
        self.commands: list[dict[str, Any]] = []
        self.tags: Subscription | None = None
        self.key: str | None = "42"
        self.machine = "box"
        self.session = 1
        self.drop_reply = False
        self.reject = False
        self.allow_tags = True

    def player(self) -> dict[str, Any]:
        attributes: dict[str, Any] = {"supported_features": 20995}
        if self.key:
            attributes.update(username=PROFILE.name, media_content_id=self.key)
        return {"s": "playing" if self.key else "idle", "a": attributes}

    async def _request(self, request: Subscription, message: dict[str, Any]) -> None:
        socket, key = request.socket, request.id
        match message["type"]:
            case "config/entity_registry/list":
                await result(
                    socket,
                    key,
                    [
                        {
                            "entity_id": TV,
                            "platform": "webostv",
                            "unique_id": "television",
                        },
                        {
                            "unique_id": "android",
                            "entity_id": BOX,
                            "platform": "androidtv_remote",
                            "device_id": "shield",
                        },
                        {
                            "entity_id": CLIENT,
                            "platform": "plex",
                            "unique_id": SERVER.id + ":" + self.machine,
                        },
                    ],
                )
            case "get_services":
                await result(
                    socket, key, {"media_player": {"play_media": {}, "media_stop": {}}}
                )
            case "subscribe_entities":
                self.entity_subscriptions += 1
                self._entities = request
                await result(socket, key)
                await request.publish(
                    {
                        "a": {
                            BOX: {"s": "on", "a": {"app_id": "com.plexapp.android"}},
                            TV: {"s": "on", "a": {"source": "HDMI 1"}},
                            CLIENT: self.player(),
                        }
                    }
                )
            case "subscribe_events":
                if message["event_type"] == "tag_scanned":
                    if not self.allow_tags:
                        await result(socket, key, ok=False)
                        return
                    self.tags = request
                    self.tag_subscriptions += 1
                await result(socket, key)
            case "call_service":
                self.commands.append(message)
                if self.reject:
                    await result(socket, key, ok=False)
                    return
                if message["service"] == "play_media":
                    payload = json.loads(message["service_data"]["media_content_id"])
                    self.key = str(payload["plex_key"])
                    self.session += 1
                    # A physical change can precede the service response.
                    await self.change(CLIENT, {"+": self.player()})
                elif message["service"] == "media_stop":
                    self.key = None
                    await self.change(
                        CLIENT,
                        {
                            "+": {"s": "idle"},
                            "-": {"a": ["username", "media_content_id"]},
                        },
                    )
                else:
                    raise ValueError("Unexpected service")
                if self.drop_reply:
                    await socket.close(1012)
                else:
                    await result(socket, key)
            case _:
                await super()._request(request, message)

    async def change(self, key: str, diff: dict[str, Any]) -> None:
        assert self._entities
        await self._entities.publish({"c": {key: diff}})

    async def phone(self, tag: str) -> None:
        assert self.tags
        await self.tags.publish(
            {"event_type": "tag_scanned", "data": {"tag_id": tag, "device_id": "phone"}}
        )


class NativeTransport(PlexTransport):
    """Permit only the room's onboarding, single-film and session reads."""

    def __init__(self, peer: NativePeer):
        super().__init__(
            peer.world,
            Library(),
            Path(__file__).parents[2] / "frontend/public/assets/fixture-posters.webp",
        )
        self.peer = peer
        self.reads: list[str] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        url = str(request.url)
        origin = SERVER.https_origins[0]
        path = request.url.path
        self.reads.append(path)
        if (
            url == origin + "/status/sessions"
            or url == origin + "/library/metadata/44?skipRefresh=1"
        ):
            assert request.headers["X-Plex-Token"] == SERVER_TOKEN
            rows = []
            if path == "/status/sessions":
                if self.peer.key:
                    rows.append(
                        {
                            "ratingKey": self.peer.key,
                            "viewOffset": 0,
                            "Player": {"state": "playing", "machineIdentifier": "box"},
                            "User": {"id": PROFILE.id, "title": PROFILE.name},
                            "Session": {"id": str(self.peer.session)},
                        }
                    )
            else:
                rows.append(
                    {
                        "ratingKey": "44",
                        "type": "movie",
                        "librarySectionID": "1",
                        "duration": 90000,
                    }
                )
            return httpx.Response(
                200, json={"MediaContainer": {"size": len(rows), "Metadata": rows}}
            )
        assert self._operation(request) in {
            "discover",
            "identity",
            "libraries",
            "catalogue",
        }
        response = await super().handle_async_request(request)
        if path == "/api/v2/user" and response.is_success:
            return httpx.Response(
                200, json=response.json() | {"username": PROFILE.name}
            )
        return response
