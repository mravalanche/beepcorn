# SPDX-License-Identifier: AGPL-3.0-only
"""Physical NFC slots. Only observations, never physical moves, rearm the app."""

from dataclasses import dataclass, field, replace
from typing import Literal
from uuid import uuid4

from beepcorn.pairing import Method
from beepcorn.tag_events import TAG_URL_PREFIX
from dev.living_room.world import World


@dataclass(frozen=True, slots=True)
class Capabilities:
    read: bool = True
    removal: bool = True
    write: bool = False
    readback: bool = False
    phone: bool = False
    light: bool = True
    sound: bool = True
    volume: int = 50

    def __post_init__(self) -> None:
        if type(self.volume) is not int or not 0 <= self.volume <= 100:
            raise ValueError("Invalid volume")

    @property
    def methods(self) -> tuple[Method, ...]:
        if not self.read or not self.removal:
            return ()
        available: list[Method] = []
        if self.write and self.readback:
            available.append("writer")
        if self.phone:
            available.append("phone")
        return tuple(available)


CAPABILITIES = {
    "desk": Capabilities(write=True, readback=True),
    "hall": Capabilities(write=True, readback=True, phone=True),
    "phone": Capabilities(phone=True, light=False, sound=False),
    "den": Capabilities(),
}
PROPS = ("film", "series", "blank", "spare", "unknown", "disabled", "unreadable")


@dataclass(frozen=True, slots=True)
class Sticker:
    alias: str
    content: str | None = field(default=None, repr=False)
    enabled: bool = True
    readable: bool = True


@dataclass(frozen=True, slots=True)
class Slot:
    capabilities: Capabilities
    card: str | None = None
    generation: int = 0
    connected: bool = True
    substituted: bool = False


@dataclass(frozen=True, slots=True)
class Observation:
    device: str
    generation: int
    kind: Literal["tag", "blank", "empty", "failed", "unavailable", "lost"]
    content: str | None = field(default=None, repr=False)


class Readers:
    def __init__(self, world: World):
        self.world = world
        self.last_card: dict[str, str] = {}
        self.slots = {key: Slot(value) for key, value in CAPABILITIES.items()}
        self.props = {
            alias: Sticker(
                alias,
                TAG_URL_PREFIX + str(uuid4())
                if alias in ("unknown", "disabled")
                else None,
                enabled=alias != "disabled",
                readable=alias != "unreadable",
            )
            for alias in PROPS
        }
        for alias in (*self.slots, *self.props):
            world.actor(alias)

    def _move(self, device: str, **kwargs) -> Slot:
        current = self.slots[device]
        updated = replace(current, generation=current.generation + 1, **kwargs)
        self.slots[device] = updated
        self.world.changed(device)
        if updated.card != current.card:
            for card in (current.card, updated.card):
                if card:
                    self.world.changed(card)
        return updated

    def place(self, device: str, card: str, *, substitute: bool = False) -> Observation:
        if (self.slots[device].card is not None) != substitute:
            raise ValueError("Check reader occupancy")
        if card not in self.props or any(
            slot.card == card for slot in self.slots.values()
        ):
            raise ValueError("Card unavailable")
        self._move(device, card=card, substituted=substitute)
        self.last_card[device] = card
        self.world.emit(
            "reader", device, "substitute" if substitute else "present", "applied"
        )
        return self.report(device)

    def report(self, device: str) -> Observation:
        slot = self.slots[device]
        if not slot.card:
            raise ValueError("No card present")
        card = self.props[slot.card]
        if (
            not slot.connected
            or not slot.capabilities.read
            or not slot.capabilities.removal
        ):
            self.world.emit("reader", device, "read", "unavailable")
            return Observation(device, slot.generation, "unavailable")
        if (
            not card.enabled
            or not card.readable
            or self.world.faults.capture_failed(device, "read")
        ):
            self.world.emit(
                "reader", device, "read", "failed" if card.enabled else "disabled"
            )
            return Observation(device, slot.generation, "failed")
        self.world.emit("reader", device, "read", "observed")
        return Observation(
            device,
            slot.generation,
            "tag" if card.content is not None else "blank",
            card.content,
        )

    def lift(self, device: str) -> Observation:
        if not self.slots[device].card:
            raise ValueError("No card present")
        slot = self._move(device, card=None, substituted=False)
        self.world.emit("reader", device, "lift", "applied")
        return Observation(
            device,
            slot.generation,
            "empty" if slot.connected and slot.capabilities.removal else "unavailable",
        )

    def connect(self, device: str, connected: bool) -> Observation:
        if connected and self.world.faults.capture_failed(device, "connect"):
            connected = False
        slot = self._move(device, connected=connected)
        self.world.emit(
            "reader", device, "connect" if connected else "disconnect", "applied"
        )
        # A reconnect never generates a new scan, even for a readable tag.
        if not connected:
            return Observation(device, slot.generation, "lost")
        return Observation(
            device,
            slot.generation,
            "empty" if not slot.card and slot.capabilities.removal else "unavailable",
        )

    def configure(self, device: str, capabilities: Capabilities) -> None:
        self._move(device, capabilities=capabilities)
        self.world.emit("reader", device, "availability", "applied")
