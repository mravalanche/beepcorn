# SPDX-License-Identifier: AGPL-3.0-only
"""Private HA WebSocket fixture. The entities and presence signals are assumptions."""

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

from websockets.asyncio.server import ServerConnection, serve
from websockets.exceptions import ConnectionClosed

from beepcorn.home_assistant import HomeAssistantClient
from beepcorn.settings import Settings
from dev.living_room.faults import ALL
from dev.living_room.world import World

if TYPE_CHECKING:
    from dev.living_room.ha_bus import HABus, Service

HOST = "127.0.0.1"
PORT = 18123
HA_URL = f"http://{HOST}:{PORT}"
HA_TOKEN = "room-ha-token"
READERS = {"desk": "Desk", "hall": "Hall", "phone": "Phone verification", "den": "Den"}
PRESENCE = {alias: f"binary_sensor.{alias}_present" for alias in READERS}
# A private logger prevents frame contents from appearing with root DEBUG enabled.
WIRE_LOGGER = logging.Logger("living_room.ha.wire", logging.CRITICAL + 1)  # noqa: LOG001


@dataclass(frozen=True, slots=True)
class RoomEntities:
    tv_entity_id: str
    input_entity_id: str
    player_entity_id: str
    ready_entity_id: str
    app_entity_id: str
    network_entity_id: str
    input_source: str = "HDMI 1"

    def initial(self) -> dict[str, str]:
        return {
            self.tv_entity_id: "off",
            self.input_entity_id: "HDMI 2",
            self.player_entity_id: "off",
            self.ready_entity_id: "off",
            self.app_entity_id: "home",
            self.network_entity_id: "on",
        }


ROOMS = {
    name: RoomEntities(
        f"media_player.{name}_tv",
        f"select.{name}_input",
        f"media_player.{player}",
        f"binary_sensor.{name}_ready",
        f"sensor.{name}_app",
        f"binary_sensor.{name}_network",
    )
    for name, player in (("lounge", "shield"), ("study", "study_shield"))
}
DEVICES = READERS | {
    "lounge": "Lounge TV",
    "study": "Study TV",
    "shield": "Shield",
    "study-shield": "Study Shield",
}


@dataclass(frozen=True, slots=True)
class Subscription:
    socket: ServerConnection
    id: int
    epoch: int

    async def publish(self, event: dict[str, Any]) -> None:
        await self.socket.send(
            json.dumps({"id": self.id, "type": "event", "event": event})
        )


async def result(
    socket: ServerConnection, request_id: int, data: object = None, *, ok: bool = True
) -> None:
    await socket.send(
        json.dumps({"id": request_id, "type": "result", "success": ok, "result": data})
    )


def _decode(frame: str | bytes) -> dict[str, Any]:
    message = json.loads(frame)
    if not isinstance(message, dict):
        raise TypeError("Expected object")
    return message


class HAPeer:
    def __init__(self, world: World):
        self.world = world
        self.online = True
        self.reject_auth = False
        self.malformed_snapshot = False
        self.epoch = 0
        self.entity_subscriptions = 0
        self.tag_subscriptions = 0
        self.bus: HABus | None = None
        self.service: Callable[[Service], bool] | None = None
        self.connections = 0
        self._states = dict.fromkeys(PRESENCE.values(), "off")
        for room in ROOMS.values():
            self._states.update(room.initial())
        self._known = frozenset(self._states)
        self._sockets: set[ServerConnection] = set()
        self._entities: Subscription | None = None
        self._revision = 0
        self._sent = 0
        self._serving = False

    @property
    def states(self) -> Mapping[str, str]:
        """Device truth, which may be newer than the consumer's last observation."""
        return MappingProxyType(self._states)

    @property
    def entities_connected(self) -> bool:
        return self._entities is not None

    def restore(self, states: Mapping[str, str | None]) -> None:
        """Initialise sensors before opening any listener."""
        if self._serving or set(states) != self._known:
            raise RuntimeError("Cannot restore HA sensors")
        self._states = {
            key: value for key, value in states.items() if value is not None
        }

    def client(self) -> HomeAssistantClient:
        if not self._serving:
            raise RuntimeError("HA fixture is not listening")
        settings = Settings.model_validate(
            {"home_assistant_url": HA_URL, "home_assistant_token": HA_TOKEN}
        )
        return HomeAssistantClient(
            settings,
            sleep=self.world.clock.sleep,
            jitter=self.world.clock.retry.uniform,
        )

    @asynccontextmanager
    async def serve(self, *, ephemeral: bool = False) -> AsyncIterator[str]:
        async with serve(
            self._handle,
            HOST,
            0 if ephemeral else PORT,
            logger=WIRE_LOGGER,
            max_size=16384,
            compression=None,
            open_timeout=5,
            close_timeout=2,
            origins=[None],
        ) as server:
            self._serving = True
            try:
                yield f"http://{HOST}:{server.sockets[0].getsockname()[1]}"
            finally:
                self._serving = False
                await self.disconnect()

    async def disconnect(self) -> None:
        """Drop active streams. Set online=False first for a sustained outage."""
        self.epoch += 1
        self._entities = None
        if self.bus:
            self.bus.invalidate()
        self.world.emit("ha", "ha", "disconnect", "lost", revision=self.epoch)
        await asyncio.gather(*(socket.close(1012) for socket in tuple(self._sockets)))

    async def _handle(self, socket: ServerConnection) -> None:
        self.connections += 1
        if (
            not self.online
            or not self._serving
            or not socket.request
            or socket.request.path != "/api/websocket"
            or len(self._sockets) >= 8
        ):
            await socket.close(1013)
            return
        self._sockets.add(socket)
        epoch = self.epoch
        try:
            await socket.send('{"type":"auth_required"}')
            async with asyncio.timeout(5):
                auth = _decode(await socket.recv())
            if self.reject_auth or auth != {"type": "auth", "access_token": HA_TOKEN}:
                await socket.send('{"type":"auth_invalid"}')
                self.world.emit("ha", "ha", "connect", "rejected")
                return
            await socket.send('{"type":"auth_ok"}')
            self.world.emit("ha", "ha", "connect", "accepted", revision=epoch)
            previous = 0
            async for frame in socket:
                message = _decode(frame)
                key = message.get("id")
                if epoch != self.epoch or not self.online:
                    return
                if type(key) is not int or key <= previous:
                    raise ValueError("Invalid request ID")
                previous = key
                await self._request(Subscription(socket, key, epoch), message)
        except (TypeError, ValueError, RecursionError, TimeoutError):
            await socket.close(1008)
        except ConnectionClosed:
            pass
        finally:
            self._sockets.discard(socket)
            if self._entities and socket is self._entities.socket:
                self._entities = None

    async def _request(self, request: Subscription, message: dict[str, Any]) -> None:
        socket, key = request.socket, request.id
        if message == {"id": key, "type": "config/device_registry/list"}:
            await result(
                socket, key, [{"id": k, "name": v} for k, v in DEVICES.items()]
            )
        elif message == {"id": key, "type": "get_states"}:
            await result(
                socket,
                key,
                [{"entity_id": k, "state": v} for k, v in self._states.items()],
            )
            self.world.emit("ha", "ha", "discover", "success")
        elif (
            message == {"id": key, "type": "subscribe_entities"} and not self._entities
        ):
            self._entities = request
            self.entity_subscriptions += 1
            self._sent = self._revision
            snapshot = {"a": {k: {"s": v} for k, v in self._states.items()}}
            self.world.emit("ha", "ha", "subscribe", "accepted", revision=request.epoch)
            await result(socket, key)
            await request.publish(
                {"invalid": True} if self.malformed_snapshot else snapshot
            )
        elif self.bus:
            await self.bus.request(request, message)
        else:
            await result(socket, key, ok=False)

    async def tag(self, device: str, tag_id: str, *, delay_ms: int = 0) -> bool:
        if not self.bus:
            return False
        return await self.bus.tag(device, tag_id, delay_ms)

    async def update(
        self, changes: Mapping[str, str | None], *, delay_ms: int = 0
    ) -> None:
        """Change physical state now and deliver a single diff to this subscriber only."""
        if (
            type(delay_ms) is not int
            or delay_ms < 0
            or any(
                key not in self._known
                or (value is not None and not isinstance(value, str))
                for key, value in changes.items()
            )
        ):
            raise ValueError("Invalid entity change")
        added = {}
        changed = {}
        removed = []
        for key, value in changes.items():
            if value is None:
                if key in self._states:
                    del self._states[key]
                    removed.append(key)
            else:
                if key in self._states:
                    changed[key] = {"+": {"s": value}}
                else:
                    added[key] = {"s": value}
                self._states[key] = value
        if not (added or changed or removed):
            return
        self._revision += 1
        self.world.changed("ha")
        stream = self._entities
        if not stream:
            return
        revision = self._revision
        bus = self.bus
        stamp = (
            bus.stamp(
                tuple(
                    device for device, sensor in PRESENCE.items() if sensor in changes
                )
            )
            if bus
            else None
        )
        # The original epoch, revision and reader serials travel with a
        # delayed state. A late empty observation cannot re-arm a slot.
        fault = await self.world.faults.apply("ha", "state", ALL)
        for device, sensor in PRESENCE.items():
            if changes.get(sensor) == "off":
                removal = await self.world.faults.apply(
                    device, "removed", ALL, also="ha"
                )
                if removal.blocked or (removal.duplicate and not fault.blocked):
                    fault = removal
        if delay_ms:
            await self.world.clock.sleep(delay_ms / 1000)
        if stream is not self._entities:
            self.world.emit("ha", "ha", "state", "stale", revision=revision)
            return
        if fault.blocked or revision != self._sent + 1:
            # A gap could hide a lift. Force a full replacement snapshot.
            await self.disconnect()
            return
        self._sent = revision
        event = {"a": added, "c": changed, "r": removed}
        if bus and stamp:
            if not await bus.deliver("entities", stamp, stream, event):
                self.world.emit("ha", "ha", "state", "dropped", revision=revision)
                return
        else:
            try:
                await stream.publish(event)
            except ConnectionClosed:
                return
        self.world.emit("ha", "ha", "state", "delivered", revision=revision)
        if fault.duplicate and stream is self._entities:
            # A repeated state revision is ambiguous even if values match.
            await self.disconnect()
