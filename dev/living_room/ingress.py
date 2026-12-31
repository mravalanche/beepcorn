# SPDX-License-Identifier: AGPL-3.0-only
"""Deliver trusted physical evidence, keeping slow work off the HA receive loop."""

import asyncio
from collections import deque
from contextvars import ContextVar
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

from beepcorn.home_assistant import StateChanges, StateSnapshot
from beepcorn.playback_api import Cue
from dev.living_room.ha_bus import MAX_PENDING, Service
from dev.living_room.ha_peer import PRESENCE
from dev.living_room.readers import Observation

if TYPE_CHECKING:
    from dev.living_room.host import Room

Delivery = Literal["attempt", "delivered", "muted", "disabled", "failed"]


@dataclass(frozen=True, slots=True)
class CueEvent:
    device: str
    cue: Cue
    outcome: Delivery
    at_ms: int
    light: bool
    sound: bool
    volume: int


class Ingress:
    def __init__(self, room: "Room"):
        self.room = room
        self.cues: deque[CueEvent] = deque(maxlen=256)
        self._pending: set[asyncio.Task[None]] = set()
        self._epoch = dict.fromkeys(PRESENCE, 0)
        self._capture: ContextVar[tuple[str, int] | None] = ContextVar(
            "physical_capture", default=None
        )
        self._admission: ContextVar[tuple[str, int] | None] = ContextVar(
            "reader_admission", default=None
        )

    async def present(
        self, device: str, card: str, *, substitute: bool = False
    ) -> None:
        await self.deliver(self.room.readers.place(device, card, substitute=substitute))

    async def report(self, device: str) -> None:
        await self.deliver(self.room.readers.report(device))

    async def lift(self, device: str) -> None:
        await self.deliver(self.room.readers.lift(device))

    async def rescan(self, device: str) -> None:
        card = self.room.readers.slots[device].card
        if not card:
            raise ValueError("No card present")
        await self.lift(device)
        await self.present(device, card)

    async def connect(self, device: str, connected: bool) -> None:
        await self.deliver(self.room.readers.connect(device, connected))

    async def deliver(self, observation: Observation) -> None:
        room = self.room
        device = observation.device
        slot = room.readers.slots[device]
        if slot.generation != observation.generation:
            room.world.emit("reader", device, "report", "stale")
            return
        sensor = PRESENCE[device]
        if not slot.connected or not slot.capabilities.removal:
            await room.peer.update({sensor: None})
            return
        epoch = self._epoch[device]
        # The physical presence sensor works even when reading a tag fails.
        await room.peer.update({sensor: "on" if slot.card else "off"})
        if (
            not slot.card
            or epoch != self._epoch[device]
            or slot != room.readers.slots[device]
            or not room.bus.ready
            or not room.app
            or room.bus.states.get(sensor) != "on"
        ):
            return
        if slot.substituted:
            # The first read may have failed before TagEvents saw any report.
            room.app.state.pairing.disconnect(device)
        if observation.kind == "tag" and observation.content:
            # The presence stream itself may be delayed beyond a physical
            # lift. Carry the slot generation privately through HABus.
            token = self._capture.set((device, slot.generation))
            try:
                await room.peer.tag(device, observation.content)
            finally:
                self._capture.reset(token)
        elif observation.kind == "blank":
            room.app.state.pairing.present(device, None)

    def on_state(self, change: StateSnapshot | StateChanges) -> None:
        app = self.room.app
        if not app:
            return
        for device, sensor in PRESENCE.items():
            if isinstance(change, StateChanges) and (
                sensor not in change.upserts and sensor not in change.removed
            ):
                continue
            state = self.room.bus.states.get(sensor)
            slot = self.room.readers.slots[device]
            if (
                not slot.connected
                or not slot.capabilities.removal
                or state not in ("off", "on")
                or (state == "off" and slot.card is not None)
            ):
                self._epoch[device] += 1
                app.state.playback.disconnect(device)
            elif state == "off":
                app.state.pairing.removed(device)
                self.room.world.emit("reader", device, "removed", "observed")
            elif isinstance(change, StateSnapshot):
                app.state.pairing.disconnect(device)

    def on_tag(self, frame: dict[str, Any]) -> None:
        # HABus authenticates the connection and checks the subscription,
        # reader, serial and presence. Parsing belongs to Pipeline.scan.
        device = frame["event"]["data"]["device_id"]
        app = self.room.app
        if not app:
            return
        slot = self.room.readers.slots[device]
        if not slot.card or self._capture.get() != (device, slot.generation):
            self.room.world.emit("reader", device, "scan", "stale")
            return
        if len(self._pending) >= MAX_PENDING:
            self._epoch[device] += 1
            app.state.playback.disconnect(device)
            self.room.world.emit("reader", device, "scan", "blocked")
            return
        epoch = self._epoch[device]

        async def scan() -> None:
            if (
                app is not self.room.app
                or epoch != self._epoch[device]
                or slot != self.room.readers.slots[device]
            ):
                return
            self._admission.set((device, epoch))
            result = await app.state.playback.scan(frame)
            self.room.world.emit(
                "app",
                device,
                "scan",
                "success" if result.outcome == "submitted" else result.outcome,
            )

        task = self.room.world.clock.spawn(scan(), name="scan-" + device)
        self._pending.add(task)
        task.add_done_callback(self._pending.discard)

    def lost(self) -> None:
        for device in PRESENCE:
            self._epoch[device] += 1

    async def close(self) -> None:
        self.lost()
        for task in self._pending:
            task.cancel()
        await asyncio.gather(*self._pending, return_exceptions=True)

    def _cue(self, device: str, cue: Cue, outcome: Delivery) -> None:
        caps = self.room.readers.slots[device].capabilities
        self.cues.append(
            CueEvent(
                device,
                cue,
                outcome,
                self.room.world.clock.now_ms,
                caps.light and outcome in ("delivered", "muted"),
                caps.sound and outcome == "delivered" and caps.volume > 0,
                caps.volume,
            )
        )
        self.room.world.emit("reader", device, "cue", outcome)

    def disabled(self, device: str, cue: Cue) -> None:
        if device in PRESENCE:
            self._cue(device, cue, "disabled")

    async def feedback(self, device: str, cue: Cue) -> None:
        if device not in PRESENCE:
            raise ValueError("Unknown reader")
        self._cue(device, cue, "attempt")
        try:
            await self.room.bus.call(device, "cue", cue)
        except (asyncio.CancelledError, OSError, ValueError, RuntimeError):
            self._cue(device, cue, "failed")
            raise

    def accept(self, service: Service) -> bool:
        device = service.device
        slot = self.room.readers.slots.get(device)
        if (
            not slot
            or not slot.connected
            or not service.cue
            or service.command != "cue"
            or self._admission.get() != (device, self._epoch[device])
        ):
            return False
        caps = slot.capabilities
        if not caps.light and not caps.sound:
            self.disabled(device, service.cue)
        elif caps.sound and caps.volume == 0:
            self._cue(device, service.cue, "muted")
        else:
            self._cue(device, service.cue, "delivered")
        return True
