# SPDX-License-Identifier: AGPL-3.0-only
"""Bridge synchronous Pairing writes to later physical effects and observations."""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from threading import BoundedSemaphore
from typing import Literal
from uuid import UUID, uuid4

from fastapi import HTTPException

from beepcorn.pairing import Method, Pairing
from beepcorn.tag_events import TAG_URL_PREFIX
from dev.living_room.faults import ALL, OBSERVED
from dev.living_room.readers import Readers


@dataclass(frozen=True, slots=True)
class Write:
    session: UUID
    version: int
    card: str
    generation: int
    content: str = field(repr=False)


def _validated(url: str) -> str:
    try:
        value = UUID(url.removeprefix(TAG_URL_PREFIX))
    except ValueError:
        raise OSError("Invalid write") from None
    if value.version != 4 or url != TAG_URL_PREFIX + str(value):
        raise OSError("Invalid write")
    return url


class Writer:
    """One adapter per saved reader. Retire before replacing a registry entry."""

    def __init__(
        self,
        readers: Readers,
        device: str,
        reader_id: UUID,
        pairing: Pairing,
        *,
        available: Callable[[], bool],
        capacity: int = 8,
    ):
        self.readers = readers
        self.device = device
        self.reader_id = reader_id
        self.pairing = pairing
        self.available = available
        self._loop = asyncio.get_running_loop()
        self._space = BoundedSemaphore(capacity)
        self._tasks: set[asyncio.Task[None]] = set()
        self.retired = False
        self.write_ms = 500
        self.readback_ms = 500
        self.effect: Literal["write", "unchanged", "corrupt"] = "write"
        self.verification: Literal["read", "lost", "duplicate"] = "read"

    @property
    def methods(self) -> tuple[Method, ...]:
        slot = self.readers.slots[self.device]
        if self.retired or not slot.connected or not self.available():
            return ()
        return slot.capabilities.methods

    def write(self, session_id: UUID, version: int, url: str) -> None:
        # Called with Pairing's lock held, including from a FastAPI worker.
        # Capture the immutable slot and defer *all* callbacks to the owner loop.
        slot = self.readers.slots[self.device]
        if not slot.card or slot.substituted or "writer" not in self.methods:
            raise OSError("Writer unavailable")
        command = Write(
            session_id, version, slot.card, slot.generation, _validated(url)
        )
        if not self._space.acquire(blocking=False):
            raise OSError("Writer busy")
        try:
            local = asyncio.get_running_loop() is self._loop
        except RuntimeError:
            local = False
        if local:
            self._enqueue(command)
            return
        try:
            self._loop.call_soon_threadsafe(self._enqueue, command)
        except RuntimeError:
            self._space.release()
            raise OSError("Writer closed") from None

    def _enqueue(self, command: Write) -> None:
        world = self.readers.world
        if self.retired:
            self._space.release()
            return
        try:
            task = world.clock.spawn(
                self._perform(command), name="write-" + self.device
            )
        except RuntimeError:
            self._space.release()
            self.retired = True
            self._loop.call_soon(self.pairing.disconnect, self.device)
            return
        self._tasks.add(task)
        task.add_done_callback(self._done)

    def _done(self, task: asyncio.Task[None]) -> None:
        self._tasks.discard(task)
        self._space.release()

    def retire(self) -> tuple[asyncio.Task[None], ...]:
        """Stop admission and release waits even if virtual time is paused."""
        self.retired = True
        self.pairing.disconnect(self.device)
        pending = tuple(self._tasks)
        for task in pending:
            task.cancel()
        return pending

    def _current(self, command: Write) -> bool:
        slot = self.readers.slots[self.device]
        if (
            slot.card != command.card
            or slot.generation != command.generation
            or "writer" not in self.methods
        ):
            return False
        try:
            status = self.pairing.status(command.session)
        except HTTPException:
            return False
        return (
            status.reader_id == self.reader_id
            and status.version == command.version
            and status.status == "verify"
        )

    async def _perform(self, command: Write) -> None:
        world = self.readers.world
        fault = await world.faults.apply(self.device, "write")
        if not self._current(command):
            world.emit("reader", self.device, "write", "stale")
            return
        if fault.disconnect:
            self.pairing.disconnect(self.device)
        if fault.failed or fault.disconnect or fault.dropped or fault.stale:
            world.emit("reader", self.device, "write", "rejected")
            return
        effect = "corrupt" if fault.corrupt or fault.conflict else self.effect
        world.emit("reader", self.device, "write", "accepted")
        await world.clock.sleep(self.write_ms / 1000)
        if not self._current(command):
            world.emit("reader", self.device, "write", "stale")
            return
        sticker = self.readers.props[command.card]
        if effect != "unchanged":
            content = (
                command.content if effect == "write" else TAG_URL_PREFIX + str(uuid4())
            )
            self.readers.props[command.card] = replace(sticker, content=content)
            world.changed(command.card)
        world.emit(
            "reader",
            self.device,
            "write",
            "applied" if effect == "write" else "failed",
        )
        after = await world.faults.apply(self.device, "write", OBSERVED)
        if after.blocked:
            if after.disconnect and self._current(command):
                self.pairing.disconnect(self.device)
            world.emit("reader", self.device, "readback", "lost")
            return
        await world.clock.sleep(self.readback_ms / 1000)
        read = await world.faults.apply(self.device, "readback", ALL)
        if read.disconnect and self._current(command):
            self.pairing.disconnect(self.device)
        if (
            self.verification == "lost"
            or read.dropped
            or read.disconnect
            or read.failed
            or read.stale
        ):
            world.emit("reader", self.device, "readback", "lost")
            return
        if not self._current(command):
            world.emit("reader", self.device, "readback", "stale")
            return
        observed = self.readers.report(self.device)
        if observed.kind not in ("tag", "blank"):
            world.emit("reader", self.device, "readback", "failed")
            return
        content = (
            TAG_URL_PREFIX + str(uuid4())
            if read.corrupt or read.conflict
            else observed.content
        )
        duplicate = (
            self.verification == "duplicate" or read.duplicate or after.duplicate
        )
        for _ in range(2 if duplicate else 1):
            self.pairing.readback(command.session, command.version, content)
            world.emit("reader", self.device, "readback", "observed")

    def phone(self, session_id: UUID, version: int, card: str) -> None:
        """Copy only the active pairing URL after lifting, without navigation."""
        if (
            "phone" not in self.methods
            or self.readers.slots[self.device].card is not None
        ):
            raise ValueError("Lift the card first")
        sticker = self.readers.props[card]
        if (
            not sticker.enabled
            or not sticker.readable
            or any(slot.card == card for slot in self.readers.slots.values())
        ):
            raise ValueError("Card unavailable")
        session = self.pairing.status(session_id)
        if (
            session.reader_id != self.reader_id
            or session.version != version
            or session.status != "phone"
            or not session.tag_url
            or self.pairing.ports.get(self.device) is not self
        ):
            raise ValueError("No matching phone step")
        self.readers.props[card] = replace(sticker, content=_validated(session.tag_url))
        self.readers.world.changed(card)
        self.readers.world.emit("reader", self.device, "phone", "applied")
