# SPDX-License-Identifier: AGPL-3.0-only
"""One ordered HA event stream per connection. Commands never cross sockets."""

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

from websockets.asyncio.client import ClientConnection
from websockets.exceptions import WebSocketException

from beepcorn.home_assistant import (
    SETUP_TIMEOUT,
    HomeAssistantClient,
    HomeAssistantError,
    _read_diff,
    _receive,
    _request_result,
)

STATES = 8
TAGS = 9
# A registry edit can reassign a name to different hardware. Rebuild the
# complete mapping before accepting further commands.
EVENTS = {
    1: "entity_registry_updated",
    2: "device_registry_updated",
    3: "service_registered",
    4: "service_removed",
}


@dataclass(frozen=True)
class Entity:
    state: str
    attributes: dict[str, Any]


def _index(rows: Any, field: str) -> dict[str, dict[str, Any]]:
    result = {}
    if not isinstance(rows, list):
        raise HomeAssistantError("Invalid registry.")
    for row in rows:
        if (
            not isinstance(row, dict)
            or not isinstance(key := row.get(field), str)
            or key in result
        ):
            raise HomeAssistantError("Invalid registry entry.")
        result[key] = row
    return result


class Bus:
    def __init__(self, socket: ClientConnection, current: Callable[[], bool]):
        self.socket = socket
        self.current = current
        self.connected = False
        self.tags_available = False
        self.states: dict[str, Entity] = {}
        self.registry: dict[str, dict[str, Any]] = {}
        self.devices: dict[str, dict[str, Any]] = {}
        self.services: dict[str, dict[str, Any]] = {}
        self.pending: dict[int, asyncio.Future[bool]] = {}
        self.sequence = TAGS
        self.changed: Callable[[set[str]], None] = lambda _: None
        self.tag: Callable[[dict[str, Any]], None] = lambda _: None

    def invalidate(self) -> None:
        self.connected = False
        for reply in self.pending.values():
            if not reply.done():
                reply.set_result(False)
        self.states.clear()

    def update(self, message: dict[str, Any], *, initial: bool = False) -> None:
        diff = _read_diff(message, STATES)
        if initial and (
            "additions" not in diff.model_fields_set or diff.changes or diff.removals
        ):
            raise HomeAssistantError("Missing HA snapshot.")
        changed = set(diff.removals)
        for key in diff.removals:
            self.states.pop(key, None)
        for key, entry in diff.additions.items():
            self.states[key] = Entity(entry.state, entry.attributes)
            changed.add(key)
        for key, change in diff.changes.items():
            previous = self.states.get(key)
            if previous is None:
                raise HomeAssistantError("Missing HA state.")
            attributes = previous.attributes | change.updated.attributes
            for name in change.removed.attributes:
                attributes.pop(name, None)
            state = change.updated.state
            entity = Entity(state if state is not None else previous.state, attributes)
            if entity != previous:
                self.states[key] = entity
                changed.add(key)
        if changed:
            self.changed(changed)

    async def subscribe(self, key: int, event: str) -> bool:
        await self.socket.send(
            json.dumps({"type": "subscribe_events", "event_type": event, "id": key})
        )
        while True:
            message = await _receive(self.socket)
            if message.get("type") == "result" and message.get("id") == key:
                if message.get("success") is True:
                    return True
                if key == TAGS and message.get("success") is False:
                    return False
                raise HomeAssistantError("Subscription refused.")
            self.dispatch(message)

    async def setup(self, client: HomeAssistantClient) -> None:
        await client._authenticate(self.socket)
        # Subscribe before listing. Any registry event racing a list reply
        # invalidates the handshake, so we never accept a stale identity.
        for key, event in EVENTS.items():
            await self.subscribe(key, event)
        self.devices = _index(
            await _request_result(self.socket, 5, "config/device_registry/list"), "id"
        )
        self.registry = _index(
            await _request_result(self.socket, 6, "config/entity_registry/list"),
            "entity_id",
        )
        services = await _request_result(self.socket, 7, "get_services")
        if not isinstance(services, dict) or not all(
            isinstance(v, dict) for v in services.values()
        ):
            raise HomeAssistantError("Invalid service list.")
        self.services = services
        await _request_result(self.socket, STATES, "subscribe_entities")
        self.update(await _receive(self.socket), initial=True)
        self.tags_available = await self.subscribe(TAGS, "tag_scanned")
        self.connected = True

    def dispatch(self, message: dict[str, Any]) -> None:
        key = message.get("id")
        if type(key) is not int:
            raise HomeAssistantError("Invalid HA message.")
        if message.get("type") == "result" and TAGS < key <= self.sequence:
            # Late replies to timed-out calls carry no authority.
            if (reply := self.pending.get(key)) and not reply.done():
                reply.set_result(message.get("success") is True)
            return
        if message.get("type") == "event":
            if key == STATES:
                self.update(message)
                return
            if key == TAGS:
                event = message.get("event")
                if (
                    isinstance(event, dict)
                    and event.get("event_type") == "tag_scanned"
                    and isinstance(data := event.get("data"), dict)
                ):
                    self.tag(data)
                return
        raise HomeAssistantError("HA discovery must be refreshed.")

    async def receive(self) -> None:
        try:
            while self.connected:
                self.dispatch(await _receive(self.socket))
        finally:
            self.invalidate()

    async def call(
        self, domain: str, service: str, entity_id: str | None, data: dict[str, Any]
    ) -> None:
        if (
            not self.connected
            or service not in self.services.get(domain, {})
            or not self.current()
        ):
            raise HomeAssistantError("Control unavailable.")
        self.sequence += 1
        key = self.sequence
        message: dict[str, Any] = {
            "id": key,
            "type": "call_service",
            "domain": domain,
            "service": service,
            "service_data": data,
        }
        if entity_id is not None:
            message["target"] = {"entity_id": entity_id}
        reply = self.pending[key] = asyncio.get_running_loop().create_future()
        try:
            async with asyncio.timeout(SETUP_TIMEOUT):
                await self.socket.send(json.dumps(message))
                if not await reply or not self.connected:
                    raise HomeAssistantError("HA action failed.")
        except (WebSocketException, OSError):
            raise HomeAssistantError("HA action outcome unknown.") from None
        finally:
            self.pending.pop(key, None)


@asynccontextmanager
async def connect_bus(
    client: HomeAssistantClient, current: Callable[[], bool]
) -> AsyncIterator[Bus]:
    async with client._connect() as socket:
        bus = Bus(socket, current)
        try:
            async with asyncio.timeout(SETUP_TIMEOUT):
                await bus.setup(client)
            yield bus
        finally:
            bus.invalidate()
