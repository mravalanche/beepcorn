# SPDX-License-Identifier: AGPL-3.0-only
"""Development composition root. The household remains a separate ASGI app."""

import asyncio
import json
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from starlette.responses import JSONResponse
from starlette.types import Message, Receive, Scope, Send

from beepcorn import plex_settings, settings
from beepcorn.app import create_app
from beepcorn.home_assistant import HomeAssistantClient, HomeAssistantError
from beepcorn.pairing import ReaderPort
from beepcorn.playback_api import PlayerPort
from beepcorn.timing import Timing
from dev.living_room import RoomConfig
from dev.living_room.clock import Clock
from dev.living_room.ha_peer import HA_TOKEN, HA_URL, ROOMS, HAPeer
from dev.living_room.library import PROFILES, SERVER, Library
from dev.living_room.plex_transport import (
    ACCOUNT_TOKEN,
    RESTRICTED_TOKEN,
    PlexTransport,
)
from dev.living_room.readers import CAPABILITIES, PROPS, Readers
from dev.living_room.sessions import Sessions
from dev.living_room.world import Actor, World

SETTINGS = "/api/v1/settings"
PLEX = SETTINGS + "/plex"
ACCOUNTS = {
    ACCOUNT_TOKEN: PROFILES["account"].id,
    RESTRICTED_TOKEN: PROFILES["restricted"].id,
}
BLOCKED = {
    "BEEPCORN_HA_URL",
    "BEEPCORN_HA_TOKEN",
    "BEEPCORN_PLEX_TOKEN",
    "BEEPCORN_PLEX_CLIENT_ID",
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "ALL_PROXY",
}


def check_environment() -> None:
    if any(name.upper() in BLOCKED for name in os.environ):
        raise RuntimeError(
            "Remove integration and proxy overrides before starting the room"
        )


def _valid_ha(value: settings.Settings) -> bool:
    return (
        value.home_assistant_url is None
        or str(value.home_assistant_url) == HA_URL + "/"
    ) and (
        value.home_assistant_token is None
        or value.home_assistant_token.get_secret_value() == HA_TOKEN
    )


def validate_saved(app: FastAPI) -> None:
    with app.state.database.connect() as connection:
        ha = settings.read_settings(connection, settings.Settings())
        plex = plex_settings.read_stored_settings(connection)
    token = plex.token.get_secret_value() if plex.token else None
    selected = plex.selection
    if (
        not _valid_ha(ha)
        or (token and token not in ACCOUNTS)
        or (
            selected
            and (
                not token
                or selected.server_id != SERVER.id
                or selected.server_url not in SERVER.https_origins
                or selected.account_profile_id != ACCOUNTS.get(token)
                or not set(selected.library_ids).issubset(
                    {"2"} if token == RESTRICTED_TOKEN else {"1", "2"}
                )
            )
        )
    ):
        raise ValueError("Unknown integration settings")


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    values = dict(pairs)
    if len(values) != len(pairs):
        raise ValueError("Duplicate field")
    return values


def _allowed(path: str, body: bytes) -> bool:
    try:
        values = json.loads(body.decode("utf-8"), object_pairs_hook=_unique)
    except (ValueError, RecursionError):
        return False
    if not isinstance(values, dict):
        return False
    if path == SETTINGS:
        return values.get("home_assistant_url") in (
            None,
            HA_URL,
            HA_URL + "/",
        ) and values.get("home_assistant_token") in (None, HA_TOKEN)
    return (
        "sign_in_id" not in values
        and values.get("token") in (None, ACCOUNT_TOKEN, RESTRICTED_TOKEN)
        and values.get("server_id") in (None, SERVER.id)
        and values.get("server_url") in (None, *SERVER.https_origins)
    )


async def body_limit(receive: Receive, limit: int) -> tuple[bytes, Receive]:
    data = bytearray()
    while True:
        message = await receive()
        if message["type"] != "http.request":
            raise ConnectionError("Request interrupted")
        data.extend(message.get("body", b""))
        if len(data) > limit:
            raise OverflowError
        if not message.get("more_body"):
            break
    body = bytes(data)
    delivered = False

    async def replay() -> Message:
        nonlocal delivered
        if delivered:
            return await receive()
        delivered = True
        return {"type": "http.request", "body": body, "more_body": False}

    return body, replay


def make_world(config: RoomConfig) -> World:
    actors = [
        Actor(alias="app", kind="app"),
        Actor(alias="clock", kind="clock"),
        Actor(alias="ha", kind="ha"),
        Actor(alias="plex", kind="plex"),
        Actor(alias="shield", kind="shield"),
        Actor(alias="study-shield", kind="shield"),
        *(Actor(alias=alias, kind="tv") for alias in ROOMS),
        *(Actor(alias=alias, kind="reader") for alias in CAPABILITIES),
        *(Actor(alias=alias, kind="card") for alias in PROPS),
    ]
    return World(Clock(config.seed), actors)


class Room:
    def __init__(self, config: RoomConfig, atlas: Path):
        self.config = config
        self.world = make_world(config)
        self.peer = HAPeer(self.world)
        self.readers = Readers(self.world)
        self.plex = PlexTransport(self.world, Library(config.fixture), atlas)
        self.sessions = Sessions(self.world, self.plex.library)
        self.writers: dict[str, ReaderPort] = {}
        self.players: dict[str, PlayerPort] = {}
        self.app: FastAPI | None = None
        self.epoch = 0
        self._requests: set[asyncio.Task[Any]] = set()
        self._stop = asyncio.Event()
        self._child: asyncio.Task[None] | None = None

    def _client(self, value: settings.Settings) -> HomeAssistantClient:
        if (
            not _valid_ha(value)
            or not value.home_assistant_token
            or not value.home_assistant_url
        ):
            raise HomeAssistantError("Only the local fixture is available")
        return self.peer.client()

    async def _run_child(self, ready: asyncio.Future[None]) -> None:
        # AnyIO task groups must exit in their original task, even for an
        # application restart initiated by a later control request.
        try:
            check_environment()
            clock = self.world.clock
            app = create_app(
                self.config.data,
                plex_transport=self.plex,
                ha_client=self._client,
                pairing_ports=self.writers,
                playback_ports=self.players,
                timing=Timing(clock.monotonic, clock.sleep, clock.timeout),
                choose=clock.selection.choice,
                catalogue_interval=0,
            )
            async with app.router.lifespan_context(app):
                validate_saved(app)
                maintenance = clock.spawn(
                    app.state.catalogue_refresher.maintain(3600), name="catalogue"
                )
                try:
                    await clock.settle()
                    self.app = app
                    ready.set_result(None)
                    await self._stop.wait()
                finally:
                    self.app = None
                    maintenance.cancel()
                    await asyncio.gather(maintenance, return_exceptions=True)
        except Exception:  # noqa: BLE001 - never publish startup exceptions containing configuration
            if not ready.done():
                ready.set_exception(RuntimeError("Household startup failed"))
            else:
                raise RuntimeError("Household stopped unexpectedly") from None

    async def start(self) -> None:
        if self._child is not None:
            raise RuntimeError("Household already active")
        self.epoch += 1
        self._stop = asyncio.Event()
        ready = asyncio.get_running_loop().create_future()
        self._child = asyncio.create_task(self._run_child(ready))
        async with asyncio.timeout(15):
            await ready

    async def stop(self) -> None:
        self.app = None
        self.epoch += 1
        requests = tuple(self._requests)
        for task in requests:
            task.cancel()
        await asyncio.gather(*requests, return_exceptions=True)
        self._stop.set()
        if self._child:
            await self._child
            self._child = None
        self.writers.clear()
        self.players.clear()

    @asynccontextmanager
    async def running(self) -> AsyncIterator[None]:
        check_environment()
        async with self.peer.serve():
            try:
                await self.start()
                yield
            finally:
                await self.stop()
                await self.world.clock.close()

    async def forward(self, scope: Scope, receive: Receive, send: Send) -> None:
        app = self.app
        path = scope["path"].rstrip("/")

        async def reject(status: int) -> None:
            await JSONResponse(
                {"detail": "Unavailable in the simulation."},
                status_code=status,
                headers={"Cache-Control": "no-store"},
            )(scope, receive, send)

        if app is None:
            return await reject(503)
        if path in ("/docs", "/docs/oauth2-redirect", "/redoc") or path.startswith(
            PLEX + "/sign-in"
        ):
            return await reject(404)
        if path in (SETTINGS, PLEX, PLEX + "/discover") and scope["method"] in (
            "POST",
            "PUT",
            "PATCH",
        ):
            try:
                body, receive = await body_limit(receive, 16384)
            except OverflowError:
                return await reject(413)
            if not _allowed(path, body):
                return await reject(422)
        if path.startswith((SETTINGS, "/api/v1/catalogue")):
            try:
                validate_saved(app)
            except (RuntimeError, ValueError):
                return await reject(409)
        if self.app is not app:
            return await reject(409)
        task = asyncio.current_task()
        assert task
        self._requests.add(task)
        try:
            await app(scope, receive, send)
        finally:
            self._requests.discard(task)


def create_host(room: Room) -> FastAPI:
    @asynccontextmanager
    async def lifespan(host: FastAPI) -> AsyncIterator[None]:
        async with room.running():
            yield

    host = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    host.mount("/", room.forward)
    return host
