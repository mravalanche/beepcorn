# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
import json
import logging
import ssl
from collections.abc import AsyncGenerator, Awaitable, Callable
from dataclasses import dataclass
from random import uniform
from typing import Any
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, TypeAdapter, ValidationError
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed, InvalidStatus, WebSocketException

from beepcorn.settings import Settings

SETUP_TIMEOUT = 10
MAX_RETRIES = 5
SUBSCRIPTION_ID = 1

# Keep frame logging outside the application's logger configuration.
_wire_logger = logging.Logger(  # noqa: LOG001
    "beepcorn.home_assistant.wire", level=logging.CRITICAL + 1
)


class HomeAssistantError(Exception):
    """A safe-to-report Home Assistant failure."""


class HomeAssistantAuthenticationError(HomeAssistantError):
    """Home Assistant rejected the configured token."""


@dataclass(frozen=True)
class StateSnapshot:
    states: dict[str, str]


@dataclass(frozen=True)
class StateChanges:
    upserts: dict[str, str]
    removed: tuple[str, ...]


@dataclass(frozen=True)
class Disconnected:
    """Previously delivered states are stale until the next snapshot."""


class DiscoveredDevice(BaseModel):
    id: str
    name: str


class HomeAssistantDiscovery(BaseModel):
    devices: list[DiscoveredDevice]
    entity_ids: list[str]


class _RegistryDevice(BaseModel):
    id: str
    name: str | None = None
    name_by_user: str | None = None


class _EntityReference(BaseModel):
    entity_id: str


_registry_devices = TypeAdapter(list[_RegistryDevice])
_entity_references = TypeAdapter(list[_EntityReference])


class _DirectConnect(connect):
    def process_redirect(self, exc: Exception) -> Exception:
        # The access token is sent after the upgrade, so stripping HTTP headers
        # alone would not prevent an upgraded redirect target from receiving it.
        return exc


class _AddedState(BaseModel):
    attributes: dict[str, Any] = Field(default_factory=dict, alias="a")
    state: str = Field(alias="s")


class _ChangedState(BaseModel):
    attributes: dict[str, Any] = Field(default_factory=dict, alias="a")
    state: str | None = Field(default=None, alias="s")


class _RemovedAttributes(BaseModel):
    attributes: tuple[str, ...] = Field(default=(), alias="a")


class _EntityChange(BaseModel):
    removed: _RemovedAttributes = Field(default_factory=_RemovedAttributes, alias="-")
    updated: _ChangedState = Field(default_factory=_ChangedState, alias="+")


class _StateDiff(BaseModel):
    additions: dict[str, _AddedState] = Field(default_factory=dict, alias="a")
    changes: dict[str, _EntityChange] = Field(default_factory=dict, alias="c")
    removals: tuple[str, ...] = Field(default=(), alias="r")


def _read_diff(
    message: dict[str, Any], subscription: int = SUBSCRIPTION_ID
) -> _StateDiff:
    if (
        message.get("type") != "event"
        or type(message.get("id")) is not int
        or message["id"] != subscription
    ):
        raise HomeAssistantError("Unexpected Home Assistant subscription message.")
    try:
        diff = _StateDiff.model_validate(message.get("event"))
    except ValidationError:
        raise HomeAssistantError("Invalid Home Assistant state update.") from None
    if not diff.model_fields_set:
        raise HomeAssistantError("Invalid Home Assistant state update.")
    return diff


def _state_changes(diff: _StateDiff) -> StateChanges:
    upserts = {entity_id: entry.state for entity_id, entry in diff.additions.items()}
    upserts.update(
        (entity_id, entry.updated.state)
        for entity_id, entry in diff.changes.items()
        if entry.updated.state is not None
    )
    return StateChanges(upserts, diff.removals)


async def _receive(socket: ClientConnection) -> dict[str, Any]:
    frame = await socket.recv()
    try:
        message = json.loads(frame)
    except (ValueError, RecursionError):
        raise HomeAssistantError("Invalid Home Assistant message.") from None
    if not isinstance(message, dict):
        raise HomeAssistantError("Invalid Home Assistant message.")
    return message


async def _request_result(socket: ClientConnection, request_id: int, kind: str) -> Any:
    await socket.send(json.dumps({"id": request_id, "type": kind}))
    response = await _receive(socket)
    if (
        response.get("type") != "result"
        or type(response.get("id")) is not int
        or response["id"] != request_id
        or response.get("success") is not True
    ):
        raise HomeAssistantError("Home Assistant refused a WebSocket command.")
    return response.get("result")


class HomeAssistantClient:
    def __init__(
        self,
        settings: Settings,
        *,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        jitter: Callable[[float, float], float] | None = None,
    ) -> None:
        self._sleep = sleep
        self._jitter = jitter or uniform
        if settings.home_assistant_url is None or settings.home_assistant_token is None:
            raise HomeAssistantError("A Home Assistant URL and token are required.")
        url = urlsplit(str(settings.home_assistant_url))
        self._endpoint = url._replace(
            scheme="wss" if url.scheme == "https" else "ws",
            path=f"{url.path.rstrip('/')}/api/websocket",
        ).geturl()
        self._token = settings.home_assistant_token

    def _connect(self) -> _DirectConnect:
        return _DirectConnect(
            self._endpoint,
            proxy=None,
            logger=_wire_logger,
            open_timeout=SETUP_TIMEOUT,
            close_timeout=2,
            max_size=8 * 1024 * 1024,
        )

    async def _authenticate(self, socket: ClientConnection) -> None:
        if (await _receive(socket)).get("type") != "auth_required":
            raise HomeAssistantError(
                "Unexpected Home Assistant authentication message."
            )
        await socket.send(
            json.dumps({"type": "auth", "access_token": self._token.get_secret_value()})
        )
        result = (await _receive(socket)).get("type")
        if result == "auth_invalid":
            raise HomeAssistantAuthenticationError("Home Assistant rejected the token.")
        if result != "auth_ok":
            raise HomeAssistantError("Unexpected Home Assistant authentication result.")

    async def _subscribe(self, socket: ClientConnection) -> StateSnapshot:
        await self._authenticate(socket)
        # The subscription supplies a snapshot and then ordered changes without a gap.
        await _request_result(socket, SUBSCRIPTION_ID, "subscribe_entities")
        diff = _read_diff(await _receive(socket))
        if "additions" not in diff.model_fields_set or diff.changes or diff.removals:
            raise HomeAssistantError("Home Assistant did not send a state snapshot.")
        return StateSnapshot(_state_changes(diff).upserts)

    async def discover(self) -> HomeAssistantDiscovery:
        """Read device and entity references without retaining raw state."""
        try:
            async with asyncio.timeout(SETUP_TIMEOUT), self._connect() as socket:
                await self._authenticate(socket)
                devices = _registry_devices.validate_python(
                    await _request_result(socket, 1, "config/device_registry/list")
                )
                states = _entity_references.validate_python(
                    await _request_result(socket, 2, "get_states")
                )
        except ValidationError:
            raise HomeAssistantError(
                "Invalid Home Assistant discovery response."
            ) from None
        except TimeoutError:
            raise
        except (WebSocketException, OSError):
            raise HomeAssistantError("Home Assistant discovery failed.") from None
        return HomeAssistantDiscovery(
            devices=sorted(
                (
                    DiscoveredDevice(
                        id=device.id,
                        name=device.name_by_user or device.name or device.id,
                    )
                    for device in devices
                ),
                key=lambda device: (device.name.casefold(), device.id),
            ),
            entity_ids=sorted({state.entity_id for state in states}),
        )

    async def watch_states(
        self,
    ) -> AsyncGenerator[StateSnapshot | StateChanges | Disconnected, None]:
        """Open one subscription at a time. Discard cached states on disconnect or error."""
        attempts = 0
        while True:
            ready = False
            try:
                async with self._connect() as socket:
                    async with asyncio.timeout(SETUP_TIMEOUT):
                        snapshot = await self._subscribe(socket)
                    ready = True
                    attempts = 0
                    try:
                        yield snapshot
                        while True:
                            changes = _state_changes(_read_diff(await _receive(socket)))
                            if changes.upserts or changes.removed:
                                yield changes
                    except GeneratorExit:
                        # An explicit generator close is a normal WebSocket shutdown.
                        return
            except InvalidStatus as error:
                if error.response.status_code not in {500, 502, 503, 504}:
                    raise HomeAssistantError(
                        "Home Assistant refused the connection."
                    ) from None
            except ssl.SSLError:
                raise HomeAssistantError(
                    "Home Assistant TLS verification failed."
                ) from None
            except (ConnectionClosed, OSError):
                pass
            except WebSocketException:
                raise HomeAssistantError(
                    "Home Assistant WebSocket negotiation failed."
                ) from None

            if ready:
                yield Disconnected()
            if attempts == MAX_RETRIES:
                raise HomeAssistantError("Home Assistant reconnect attempts exhausted.")
            # Exponential pacing with jitter, capped at eight seconds.
            delay = min(0.5 * 2**attempts, 8)
            attempts += 1
            await self._sleep(self._jitter(delay / 2, delay))
