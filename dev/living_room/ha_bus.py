# SPDX-License-Identifier: AGPL-3.0-only
"""One private tag socket beside the real HA state subscription.

`living_room` services and separate positive presence sensors are fictional.
Delivery stamps and acknowledgements remain local to the fixture. Neither is
an assumption about guarantees made by Home Assistant or a physical reader.
"""

import asyncio
import json
from collections import deque
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import aclosing, asynccontextmanager
from contextvars import Context, copy_context
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Literal

from websockets.asyncio.client import ClientConnection
from websockets.exceptions import ConnectionClosed, WebSocketException

from beepcorn.home_assistant import (
    MAX_RETRIES,
    Disconnected,
    HomeAssistantAuthenticationError,
    HomeAssistantError,
    StateChanges,
    StateSnapshot,
    _receive,
)
from beepcorn.playback_api import Cue
from beepcorn.tag_events import normalise_tag_id
from dev.living_room.faults import ALL, OBSERVED, Phase
from dev.living_room.ha_peer import (
    PRESENCE,
    READERS,
    ROOMS,
    HAPeer,
    Subscription,
    result,
)

MAX_PENDING = 64
ServiceName = Literal[
    "wake_player", "wake_tv", "select_input", "launch_plex", "home", "off", "cue"
]
Channel = Literal["entities", "tags"]


@dataclass(frozen=True, slots=True)
class Service:
    device: str
    command: ServiceName
    cue: Cue | None = None

    def frame(self, key: int) -> dict[str, Any]:
        if self.command == "cue":
            if self.device not in READERS or self.cue not in (
                "read",
                "success",
                "confirm",
                "unknown_tag",
                "failure",
            ):
                raise ValueError("Unknown reader cue")
        elif (
            self.device not in ROOMS
            or self.command
            not in (
                "wake_player",
                "wake_tv",
                "select_input",
                "launch_plex",
                "home",
                "off",
            )
            or self.cue is not None
        ):
            raise ValueError("Unknown television service")
        return {
            "id": key,
            "type": "call_service",
            "domain": "living_room",
            "service": self.command,
            "service_data": {"device_id": self.device, "cue": self.cue},
        }


@dataclass(slots=True)
class Pending:
    service: Service
    reply: asyncio.Future[bool]
    context: Context = field(default_factory=copy_context)
    handled: bool = False


@dataclass(slots=True)
class Delivery:
    epoch: int
    serials: dict[str, int]
    accepted: asyncio.Future[bool]
    context: Context = field(default_factory=copy_context)


class HABus:
    """Join two subscriptions only after a fresh complete snapshot.

    Callbacks run synchronously at ingress. The caller queues slow playback
    work separately so observed lifts and disconnects can still revoke it.
    """

    def __init__(
        self,
        peer: HAPeer,
        on_tag: Callable[[dict[str, Any]], None],
        on_loss: Callable[[], None],
        on_state: Callable[[StateSnapshot | StateChanges], None] | None = None,
    ):
        self.peer = peer
        self.on_tag = on_tag
        self.on_loss = on_loss
        self.on_state = on_state
        self._states: dict[str, str] = {}
        self._epoch = -1
        self._socket: ClientConnection | None = None
        self._subscription: Subscription | None = None
        self._next_key = 1
        self._pending: dict[int, Pending] = {}
        self.calls: deque[tuple[int, Service, bool]] = deque(maxlen=32)
        self._deliveries: dict[Channel, deque[Delivery]] = {
            "entities": deque(),
            "tags": deque(),
        }
        self._sent = dict.fromkeys(READERS, 0)
        self._seen = self._sent.copy()
        self._ready = asyncio.Event()
        self._lost = asyncio.Event()
        self._stopped = asyncio.Event()
        self._first = asyncio.Event()
        self._wake_first: Callable[[], None] | None = None
        self._closing = False
        self._sessions = 0
        self._wake: Callable[[], None] | None = None
        self._failure: str | None = None

    @property
    def states(self) -> Mapping[str, str]:
        return MappingProxyType(self._states)

    @property
    def ready(self) -> bool:
        return self._ready.is_set() and self._epoch == self.peer.epoch

    @property
    def failure(self) -> str | None:
        return self._failure

    async def wait_ready(self) -> None:
        async with asyncio.timeout(5):
            await self._ready.wait()
        if not self.ready:
            raise ConnectionError("HA disconnected")

    async def wait_stopped(self) -> None:
        async with asyncio.timeout(5):
            await self._stopped.wait()

    def invalidate(self) -> None:
        was_ready = self._ready.is_set()
        self._ready.clear()
        self._states.clear()
        self._subscription = None
        self._socket = None
        self._epoch = -1
        self._lost.set()
        if self._wake:
            self._wake()
            self._wake = None
        for request in self._pending.values():
            if not request.reply.done():
                request.reply.set_result(False)
        self._pending.clear()
        for queue in self._deliveries.values():
            while queue:
                observation = queue.popleft()
                if not observation.accepted.done():
                    observation.accepted.set_result(False)
        if was_ready:
            self.on_loss()

    @asynccontextmanager
    async def listen(self, *, allow_pending: bool = False) -> AsyncIterator[None]:
        if self.peer.bus is not None or self._closing:
            raise RuntimeError("HA listener already used")
        self.peer.bus = self
        task = self.peer.world.clock.spawn(self._run(allow_pending), name="ha-bus")
        try:
            # The worker owns socket watchdogs. Its virtual faults can park
            # indefinitely while the clock is paused by a scene operator.
            async with self.peer.world.clock.park("ha-subscribing") as wake:
                self._wake_first = wake
                await self._first.wait()
            yield
        finally:
            self._closing = True
            self.invalidate()
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            finally:
                self.peer.bus = None

    def _attempted(self) -> None:
        if self._wake_first:
            self._wake_first()
            self._wake_first = None
        self._first.set()

    async def _run(self, allow_pending: bool) -> None:
        attempts = 0
        try:
            while True:
                self._lost.clear()
                previous = self._sessions
                epoch = self.peer.epoch
                try:
                    await self._session(self._attempted if allow_pending else None)
                except HomeAssistantAuthenticationError:
                    self._failure = "authentication"
                    return
                except (ConnectionClosed, OSError):
                    pass
                except (HomeAssistantError, WebSocketException):
                    self._failure = "protocol"
                    return
                finally:
                    self.invalidate()
                if self._closing:
                    return
                if self._sessions != previous:
                    if self.peer.epoch == epoch:
                        await self.peer.disconnect()
                    attempts = 0
                if attempts == MAX_RETRIES:
                    self._failure = "exhausted"
                    return
                delay = min(0.5 * 2**attempts, 8)
                attempts += 1
                clock = self.peer.world.clock
                self._attempted()
                await clock.sleep(clock.retry.uniform(delay / 2, delay))
        finally:
            self._attempted()
            self._stopped.set()

    async def _session(self, on_wait: Callable[[], None] | None) -> None:
        # A delayed peer must not hold the household restart that enables the clock.
        if (
            await self.peer.world.faults.apply("ha", "connect", ALL, on_wait=on_wait)
        ).blocked:
            raise ConnectionError("HA unavailable")
        client = self.peer.client()
        epoch = self.peer.epoch
        async with (
            client._connect() as socket,
            aclosing(client.watch_states()) as stream,
        ):
            async with asyncio.timeout(5):
                await client._authenticate(socket)
            if (
                await self.peer.world.faults.apply(
                    "ha", "subscribe", ALL, on_wait=on_wait
                )
            ).blocked:
                raise ConnectionError("HA subscription unavailable")
            async with asyncio.timeout(5):
                await socket.send(
                    json.dumps(
                        {
                            "id": 1,
                            "type": "subscribe_events",
                            "event_type": "tag_scanned",
                        }
                    )
                )
                subscribed = await _receive(socket)
                if (
                    subscribed.get("type") != "result"
                    or type(subscribed.get("id")) is not int
                    or subscribed["id"] != 1
                    or subscribed.get("success") is not True
                ):
                    raise HomeAssistantError("Unable to subscribe")
                snapshot = await anext(stream)
            fault = await self.peer.world.faults.apply(
                "ha", "snapshot", ALL, on_wait=on_wait
            )
            if (
                fault.blocked
                or not isinstance(snapshot, StateSnapshot)
                or self.peer.epoch != epoch
            ):
                raise ConnectionError("Lost HA snapshot")
            self._epoch = epoch
            self._socket = socket
            self._states.update(snapshot.states)
            self._seen = self._sent.copy()
            if snapshot.states != self.peer.states:
                raise ConnectionError("Stale HA snapshot")
            self._sessions += 1
            self._ready.set()
            if self.on_state:
                self.on_state(snapshot)
            self._attempted()
            consumers = [
                asyncio.create_task(self._frames(socket)),
                asyncio.create_task(self._changes(stream)),
                asyncio.create_task(self._lost.wait()),
            ]
            try:
                async with self.peer.world.clock.park("ha-listening") as wake:
                    self._wake = wake
                    done, _ = await asyncio.wait(
                        consumers, return_when=asyncio.FIRST_COMPLETED
                    )
                    for task in done:
                        task.result()
            finally:
                self.invalidate()
                for task in consumers:
                    task.cancel()
                await asyncio.gather(*consumers, return_exceptions=True)

    async def request(self, request: Subscription, message: dict[str, Any]) -> None:
        key = request.id
        if (
            message
            == {"id": 1, "type": "subscribe_events", "event_type": "tag_scanned"}
            and self._subscription is None
        ):
            self._subscription = request
            self.peer.tag_subscriptions += 1
            self.peer.world.emit(
                "ha", "ha", "subscribe", "accepted", revision=request.epoch
            )
            await result(request.socket, key)
            return
        pending = self._pending.get(key)
        if (
            not self.ready
            or not self._subscription
            or self._subscription.socket is not request.socket
            or not pending
            or pending.handled
            or pending.reply.done()
            or pending.service.frame(key) != message
        ):
            await result(request.socket, key, ok=False)
            return
        pending.handled = True
        accepted = False
        if self.peer.service:
            try:
                accepted = pending.context.run(self.peer.service, pending.service)
            except (ValueError, RuntimeError, OSError):
                pass
        self.peer.world.emit(
            "ha", "ha", "service", "accepted" if accepted else "rejected"
        )
        self.calls.append((self.peer.world.clock.now_ms, pending.service, accepted))
        await result(request.socket, key, ok=accepted)

    async def _service_fault(
        self, service: Service, phase: Phase | tuple[Phase, ...]
    ) -> None:
        rules = self.peer.world.faults
        if service.command == "cue":
            fault = await rules.apply(
                service.device, ("cue", "feedback", "service"), phase, also="ha"
            )
        else:
            fault = await rules.apply("ha", "service", phase)
        if fault.disconnect:
            await self.peer.disconnect()
        if fault.dropped:
            await self.peer.world.clock.sleep(5)
        if fault.blocked:
            raise ConnectionError("HA service failed")

    async def call(
        self, device: str, command: ServiceName, cue: Cue | None = None
    ) -> None:
        service = Service(device, command, cue)
        socket = self._socket
        await self._service_fault(service, "before")
        if (
            not self.ready
            or socket is None
            or socket is not self._socket
            or len(self._pending) >= MAX_PENDING
        ):
            raise ConnectionError("HA service unavailable")
        self._next_key += 1
        key = self._next_key
        frame = service.frame(key)
        pending = Pending(service, asyncio.get_running_loop().create_future())
        self._pending[key] = pending
        try:
            async with asyncio.timeout(5):
                await socket.send(json.dumps(frame))
                if not await pending.reply:
                    raise ConnectionError("HA service refused")
        except ConnectionClosed:
            raise ConnectionError("HA disconnected") from None
        finally:
            self._pending.pop(key, None)
        await self._service_fault(service, OBSERVED)
        if socket is not self._socket:
            raise ConnectionError("HA disconnected")

    def stamp(self, devices: tuple[str, ...]) -> Delivery:
        for device in devices:
            self._sent[device] += 1
        return Delivery(
            self._epoch,
            {device: self._sent[device] for device in devices},
            asyncio.get_running_loop().create_future(),
        )

    async def deliver(
        self,
        channel: Channel,
        stamp: Delivery,
        stream: Subscription,
        event: dict[str, Any],
    ) -> bool:
        if not self.ready or stream.epoch != self._epoch or stamp.epoch != self._epoch:
            return False
        queue = self._deliveries[channel]
        if len(queue) >= MAX_PENDING:
            await self.peer.disconnect()
            return False
        queue.append(stamp)
        try:
            async with asyncio.timeout(5):
                await stream.publish(event)
                return await stamp.accepted
        except (ConnectionClosed, TimeoutError):
            self.invalidate()
            return False

    async def tag(self, device: str, tag_id: str, delay_ms: int) -> bool:
        if device not in READERS or type(delay_ms) is not int or delay_ms < 0:
            raise ValueError("Invalid tag delivery")
        tag_id = normalise_tag_id(tag_id)
        stream = self._subscription
        if not stream or not self.ready:
            return False
        stamp = self.stamp((device,))
        fault = await self.peer.world.faults.apply(
            device, ("scan", "report"), ALL, also="ha"
        )
        if delay_ms:
            await self.peer.world.clock.sleep(delay_ms / 1000)
        if stream is not self._subscription:
            return False
        if fault.disconnect:
            await self.peer.disconnect()
            return False
        if fault.dropped or fault.failed:
            return False
        if fault.stale:
            stamp.serials[device] -= 1
        event = {
            "event_type": "tag_scanned",
            "data": {
                "device_id": "invalid" if fault.corrupt else device,
                "tag_id": tag_id,
            },
        }
        accepted = await self.deliver("tags", stamp, stream, event)
        if accepted and fault.duplicate and stream is self._subscription:
            # Re-deliver the exact frame, retaining the sender's sequence.
            duplicate = Delivery(
                stamp.epoch, stamp.serials, asyncio.get_running_loop().create_future()
            )
            await self.deliver("tags", duplicate, stream, event)
        return accepted

    def _take(self, channel: Channel) -> Delivery:
        queue = self._deliveries[channel]
        if not queue or not self.ready:
            raise ConnectionError("Unsolicited HA event")
        stamp = queue[0]
        if (
            stamp.epoch != self._epoch
            or stamp.accepted.done()
            or any(
                self._seen[device] + 1 != serial
                for device, serial in stamp.serials.items()
            )
        ):
            raise ConnectionError("Stale HA delivery")
        self._seen.update(stamp.serials)
        return stamp

    def _ack(self, channel: Channel, accepted: bool) -> None:
        self._deliveries[channel].popleft().accepted.set_result(accepted)

    async def _changes(
        self, stream: AsyncIterator[StateSnapshot | StateChanges | Disconnected]
    ) -> None:
        async for change in stream:
            if not isinstance(change, StateChanges):
                return
            stamp = self._take("entities")
            self._states.update(change.upserts)
            for entity in change.removed:
                self._states.pop(entity, None)
            if self.on_state:
                stamp.context.run(self.on_state, change)
            self._ack("entities", True)

    async def _frames(self, socket: ClientConnection) -> None:
        while self.ready:
            frame = await _receive(socket)
            key = frame.get("id")
            if not self.ready or type(key) is not int or key <= 0:
                raise ConnectionError("Invalid HA frame")
            if frame.get("type") == "result":
                pending = self._pending.get(key)
                if pending and pending.handled and not pending.reply.done():
                    pending.reply.set_result(frame.get("success") is True)
                else:
                    self.peer.world.emit("ha", "ha", "service", "stale")
                continue
            if key != 1 or frame.get("type") != "event":
                raise ConnectionError("Wrong subscription")
            stamp = self._take("tags")
            event = frame.get("event")
            data = (
                event.get("data")
                if isinstance(event, dict) and event.get("event_type") == "tag_scanned"
                else None
            )
            device = data.get("device_id") if isinstance(data, dict) else None
            if not isinstance(device, str) or device not in stamp.serials:
                raise ConnectionError("Unknown reader")
            accepted = self._states.get(PRESENCE[device]) == "on"
            if accepted:
                stamp.context.run(self.on_tag, frame)
            self._ack("tags", accepted)
