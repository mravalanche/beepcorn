# SPDX-License-Identifier: AGPL-3.0-only
"""Development composition root. The household remains a separate ASGI app."""

import asyncio
import json
import os
from collections.abc import AsyncIterator, Callable
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from fastapi import FastAPI
from starlette.responses import JSONResponse
from starlette.staticfiles import StaticFiles
from starlette.types import Message, Receive, Scope, Send

from beepcorn import plex_settings, settings
from beepcorn.app import create_app
from beepcorn.home_assistant import (
    HomeAssistantClient,
    HomeAssistantError,
    StateChanges,
    StateSnapshot,
)
from beepcorn.timing import Timing
from dev.living_room import RoomConfig, control, workbench
from dev.living_room.access import LOCAL_ORIGIN, Access, body_limit, install
from dev.living_room.clock import Clock, DestinationLock
from dev.living_room.evidence import Evidence
from dev.living_room.ha_bus import HABus, Service
from dev.living_room.ha_peer import HA_TOKEN, HA_URL, ROOMS, HAPeer
from dev.living_room.household import Household
from dev.living_room.ingress import Ingress
from dev.living_room.library import PROFILES, SERVER, Library
from dev.living_room.lifecycle import Lifecycle
from dev.living_room.player import Client
from dev.living_room.plex_transport import (
    ACCOUNT_TOKEN,
    RESTRICTED_TOKEN,
    PlexTransport,
)
from dev.living_room.readers import CAPABILITIES, PROPS, Readers
from dev.living_room.recording import Recorder
from dev.living_room.registry import Registry
from dev.living_room.sessions import Sessions
from dev.living_room.television import Television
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
        self.household: Household | None = None
        self.workbench: workbench.Workbench | None = None
        self.access = Access()
        self.ready = False
        self._admin = asyncio.Lock()
        self._server = AsyncExitStack()
        self._host: FastAPI | None = None
        self._origin = LOCAL_ORIGIN
        self.controls = control.Controls(self)
        self._atlas = atlas
        self.epoch = 0
        self._owner = uuid4().hex
        self.checkpoint: Callable[[], None] | None = None
        self._initialise(config)

    def _initialise(self, config: RoomConfig) -> None:
        self.restored = False
        self.config = config
        self.world = make_world(config)
        self.recorder = Recorder(self)
        self.peer = HAPeer(self.world)
        self.readers = Readers(self.world)
        self.plex = PlexTransport(self.world, Library(config.fixture), self._atlas)
        self.sessions = Sessions(self.world, self.plex.library)
        self._wiring = asyncio.Lock()
        self._connections = AsyncExitStack()
        self._listening = False
        self.ingress = Ingress(self)
        self.bus = self._new_bus()
        self.televisions = {
            alias: Television(self.world, self.bus, alias, self._intervention(alias))
            for alias in ROOMS
        }
        self.clients = {alias: Client() for alias in ROOMS}
        self.registry = Registry(self, self.bus, self.televisions, self.clients)
        self.lifecycle = Lifecycle(self.sessions, self.registry.by_room, self.clients)
        self.peer.service = self._service
        self.app: FastAPI | None = None
        self._requests: set[asyncio.Task[Any]] = set()
        self._stop = asyncio.Event()
        self._child: asyncio.Task[None] | None = None

    def _service(self, service: Service) -> bool:
        if service.command == "cue":
            return self.ingress.accept(service)
        device = self.televisions.get(service.device)
        return bool(device and device.accept(service))

    def _intervention(self, alias: str):
        def revoke() -> None:
            port = self.registry.by_room(alias)
            if port:
                port.player.invalidate()
            else:
                self.sessions.intervene(alias)

        return revoke

    def _new_bus(self) -> HABus:
        return HABus(self.peer, self.ingress.on_tag, self._lost, self._observed)

    def _observed(self, change: StateSnapshot | StateChanges) -> None:
        if self.app:
            self.registry.reconcile(self.app)
            self.ingress.on_state(change)

    def _lost(self) -> None:
        self.ingress.lost()
        if self.app:
            for device in CAPABILITIES:
                self.app.state.playback.disconnect(device)
            self.registry.reconcile(self.app)

    async def _detach(self) -> None:
        await self.ingress.close()
        self.registry.close()
        await self.registry.drain()
        if self._listening:
            self._listening = False
            await self._connections.aclose()
            self.bus = self._new_bus()
            self.registry.bus = self.bus
            for tv in self.televisions.values():
                tv.bus = self.bus

    async def reconnect_ha(self) -> None:
        app = self.app
        if not app or self.bus.ready:
            return
        async with self._wiring:
            if self.app is not app or self.bus.ready:
                return
            await self._detach()
        await self.reconcile(app)

    async def reconcile(self, app: FastAPI) -> None:
        async with self._wiring:
            if self.app is not app:
                return
            self.registry.reconcile(app)
            if self.registry.enabled and not self._listening:
                await self._connections.enter_async_context(
                    self.bus.listen(allow_pending=not self.ready)
                )
                self._listening = True
                self.registry.reconcile(app)
            elif not self.registry.enabled and self._listening:
                await self._detach()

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
                pairing_ports=self.registry.writers,
                playback_ports=self.registry.players,
                reader_allowed=self.registry.permits,
                observer=Evidence(self),
                feedback=self.ingress.feedback,
                disabled_feedback=self.ingress.disabled,
                timing=Timing(
                    clock.monotonic,
                    clock.sleep,
                    clock.timeout,
                    lambda: DestinationLock(clock),
                ),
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
                    self.lifecycle.attach(app.state.playback)
                    await self.reconcile(app)
                    ready.set_result(None)
                    await self._stop.wait()
                finally:
                    self.app = None
                    await self.lifecycle.close()
                    await self._detach()
                    maintenance.cancel()
                    await asyncio.gather(maintenance, return_exceptions=True)
        except Exception:  # noqa: BLE001 - never publish startup exceptions containing configuration
            if not ready.done():
                ready.set_exception(RuntimeError("Household startup failed"))
            else:
                raise RuntimeError("Household stopped unexpectedly") from None

    async def start(self, *, seeding: bool = False) -> None:
        if self._child is not None:
            raise RuntimeError("Household already active")
        self.epoch += 1
        self._stop = asyncio.Event()
        ready = asyncio.get_running_loop().create_future()
        self._child = asyncio.create_task(self._run_child(ready))
        try:
            async with asyncio.timeout(15):
                await ready
        except BaseException:
            self._child.cancel()
            await asyncio.gather(self._child, return_exceptions=True)
            self._child = None
            raise
        self.ready = not seeding

    async def stop(self) -> None:
        self.ready = False
        if self.household:
            self.household.restarted()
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

    def bind(self, host: FastAPI, origin: str) -> None:
        self._host = host
        self._origin = origin
        self.household = Household(self, host, origin=origin)

    async def restart_app(self) -> None:
        async with self._admin:
            if not self.ready:
                raise RuntimeError("Room unavailable")
            self.ready = False
            await self.controls.close()
            await self.stop()
            await self.start()
            self.world.emit("app", "app", "restart_app", "applied", revision=self.epoch)

    async def _open(self) -> None:
        data = self.config.data
        if data.is_symlink():
            raise RuntimeError("Unsafe room data")
        if not data.exists():
            data.mkdir(parents=True, mode=0o700)
            (data / ".room-owner").write_text(self._owner)
        await self._server.enter_async_context(self.peer.serve())
        await self.start(seeding=True)
        if self.household:
            if not self.restored:
                await self.household.seed()
            elif self.household.password:
                await self.household.login()
        self.ready_ms = self.world.clock.now_ms
        self.ready_sequence = self.world.sequence
        self.ready = True

    async def _close(self) -> None:
        self.ready = False
        if self.workbench:
            await self.workbench.abort()
        await self.controls.close()
        await self.world.clock.set_speed(0)
        await self.stop()
        if self.household:
            await self.household.close()
        await self._server.aclose()
        await self.world.clock.close()

    async def reset(
        self, fixture: Literal["clean", "family"], *, seed: int | None = None
    ) -> None:
        config = replace(
            self.config,
            fixture=fixture,
            seed=self.config.seed if seed is None else seed,
        )
        async with self._admin:
            marker = self.config.data / ".room-owner"
            if (
                not self.ready
                or self.config.data.is_symlink()
                or marker.is_symlink()
                or marker.read_text() != self._owner
            ):
                raise RuntimeError("Cannot reset unowned data")
            self.access.rotate()
            await self._close()
            for suffix in ("", "-wal", "-shm", "-journal"):
                (config.data / ("beepcorn.db" + suffix)).unlink(missing_ok=True)
            self._initialise(config)
            if self._host:
                self.bind(self._host, self._origin)
            try:
                await self._open()
            except BaseException:
                self.ready = False
                raise

    @asynccontextmanager
    async def running(self) -> AsyncIterator[None]:
        check_environment()
        try:
            await self._open()
            yield
            if self.ready and self.checkpoint:
                await self.world.clock.set_speed(0)
                await self.world.clock.settle()
                self.checkpoint()
        finally:
            await self._close()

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
        if (
            self.workbench
            and self.workbench.blocked
            and scope["method"] not in ("GET", "HEAD")
        ):
            return await reject(409)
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

            async def committed(message: Message) -> None:
                if (
                    message["type"] == "http.response.start"
                    and 200 <= message["status"] < 300
                    and scope["method"] in ("POST", "PATCH", "PUT", "DELETE")
                    and path.startswith(
                        (SETTINGS, "/api/v1/readers", "/api/v1/playback-destinations")
                    )
                ):
                    await self.reconcile(app)
                if (
                    message["type"] == "http.response.start"
                    and 200 <= message["status"] < 300
                    and scope["method"] in ("POST", "PATCH", "PUT", "DELETE")
                ):
                    self.world.emit("app", "app", "state", "applied")
                await send(message)

            receive, send = self.recorder.wrap(scope, receive, send)
            if scope["method"] in ("POST", "PUT", "PATCH", "DELETE"):
                with self.world.clock.adopt():
                    await app(scope, receive, committed)
            else:
                await app(scope, receive, committed)
        finally:
            self._requests.discard(task)


def create_host(
    room: Room, *, origin: str = LOCAL_ORIGIN, static: Path | None = None
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(host: FastAPI) -> AsyncIterator[None]:
        async with room.running():
            yield

    host = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    room.bind(host, origin)
    install(host, room, origin)
    control.install(host, room)
    workbench.install(host, room)
    if static is not None:
        host.mount("/room", StaticFiles(directory=static, html=True))
    host.mount("/", room.forward)
    return host
