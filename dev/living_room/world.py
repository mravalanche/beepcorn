# SPDX-License-Identifier: AGPL-3.0-only
"""Single-writer admission and public evidence. Never store transport payloads here."""

import asyncio
from collections import OrderedDict, deque
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from functools import cached_property
from typing import Annotated, Literal
from uuid import UUID, uuid4

from pydantic import Field

from dev.living_room import scenario as scripts
from dev.living_room.clock import Clock
from dev.living_room.vocabulary import Alias, Operation, Outcome, Record, Source


class Actor(Record):
    alias: Alias
    kind: Source
    version: int = Field(default=0, ge=0)


class Physical(Record):
    op: Literal["present", "substitute", "phone"]
    card: Alias


class Button(Record):
    op: Literal[
        "report",
        "lift",
        "rescan",
        "pause",
        "buffer",
        "resume",
        "stop",
        "connect",
        "disconnect",
        "step",
        "restart",
        "restart_app",
    ]


class Advance(Record):
    op: Literal["advance"]
    ms: int = Field(gt=0, le=604800000)


class Speed(Record):
    op: Literal["speed"]
    value: Literal[0, 1, 10, 60, 600]


class Seek(Record):
    op: Literal["seek"]
    position_ms: scripts.Milliseconds


class Profile(Record):
    op: Literal["profile"]
    profile: scripts.Profile


class Manual(Record):
    op: Literal["manual_start"]
    profile: scripts.Profile
    item: scripts.Playable
    position_ms: scripts.Milliseconds = 0


class Television(Record):
    op: Literal["television"]
    control: Literal["power", "player", "network", "input", "app", "ready"]
    value: bool | Literal["HDMI 1", "HDMI 2", "home", "plex"]


class Inventory(Record):
    op: Literal["inventory"]
    item: scripts.Item
    change: Literal[
        "remove", "restore", "rename", "original", "replaced", "missing", "malformed"
    ]


class Reset(Record):
    op: Literal["reset"]
    fixture: Literal["clean", "family"]


class Fault(Record):
    op: Literal["fault"]
    on: Operation
    phase: Literal["before", "after", "observation"] = "before"
    effect: Literal[
        "delay",
        "fail",
        "drop",
        "duplicate",
        "reorder",
        "disconnect",
        "stale",
        "corrupt",
        "conflict",
        "barrier",
    ]
    occurrence: scripts.Occurrences = 1
    hits: scripts.Occurrences = 1
    ttl_ms: scripts.Duration | None = None
    ms: scripts.Duration | None = None
    barrier: Alias | None = None
    conflict: (
        Literal["wrong_player", "wrong_profile", "wrong_item", "wrong_input"] | None
    ) = None


class Clear(Record):
    op: Literal["clear"]
    on: Operation | None = None


class Release(Record):
    op: Literal["release"]
    barrier: Alias


class Action(Record):
    generation: UUID
    action_id: UUID
    target: Alias
    version: int = Field(ge=0)
    command: Annotated[
        Physical
        | Button
        | Advance
        | Speed
        | Seek
        | Profile
        | Manual
        | Television
        | Inventory
        | Reset
        | Fault
        | Clear
        | Release,
        Field(discriminator="op"),
    ]


class Receipt(Record):
    generation: UUID
    sequence: int
    version: int


Reason = Literal[
    "held_or_provisioning",
    "continuation",
    "unavailable",
    "unrecognized_card",
    "confirmation_required",
    "session_mismatch",
    "timeout",
    "disconnected",
]


class Event(Record):
    sequence: int = Field(gt=0)
    at_ms: int = Field(ge=0)
    source: Source
    target: Alias
    action: Operation
    outcome: Outcome
    parent: int | None = Field(default=None, gt=0)
    request: int | None = Field(default=None, gt=0)
    revision: int | None = Field(default=None, ge=0)
    reason: Reason | None = None


class Snapshot(Record):
    generation: UUID
    sequence: int
    now_ms: int
    actors: tuple[Actor, ...]


class Conflict(Exception):
    """Stale generation, version or conflicting duplicate."""


class Gap(Exception):
    """Fetch a new snapshot before processing more events."""


class World:
    def __init__(
        self,
        clock: Clock,
        actors: Sequence[Actor],
        *,
        capacity: int = 4096,
        window: int = 1024,
    ):
        self.clock = clock
        self.generation = uuid4()
        self.sequence = 0
        self._actors = {a.alias: a for a in actors}
        if len(self._actors) != len(actors) or capacity < 1 or window < 1:
            raise ValueError("Invalid world configuration")
        self._events: deque[Event] = deque(maxlen=capacity)
        self._receipts: OrderedDict[UUID, tuple[Action, Receipt]] = OrderedDict()
        self._window = window
        self._chain: ContextVar[tuple[int | None, int | None]] = ContextVar(
            "chain", default=(None, None)
        )
        self._changed = asyncio.Event()
        self._listeners: list[Callable[[Event], None]] = []

    def listen(self, callback: Callable[[Event], None]) -> Callable[[], None]:
        self._listeners.append(callback)

        def remove() -> None:
            if callback in self._listeners:
                self._listeners.remove(callback)

        return remove

    @cached_property
    def faults(self):
        from dev.living_room.faults import Faults

        return Faults(self)

    def snapshot(self) -> Snapshot:
        return Snapshot(
            generation=self.generation,
            sequence=self.sequence,
            now_ms=self.clock.now_ms,
            actors=tuple(self._actors.values()),
        )

    def actor(self, alias: str) -> Actor:
        try:
            return self._actors[alias]
        except KeyError:
            raise ValueError("Unknown actor") from None

    def changed(self, alias: str) -> int:
        actor = self.actor(alias)
        self._actors[alias] = actor.model_copy(update={"version": actor.version + 1})
        return actor.version + 1

    def request(self, reader: str, continuation: bool) -> Callable[[], None]:
        alias = self.sequence + 1
        token = self._chain.set((self._chain.get()[0], alias))
        self.emit(
            "app",
            reader,
            "request",
            "pending",
            reason="continuation" if continuation else None,
        )
        self._chain.set((alias, alias))
        return lambda: self._chain.reset(token)

    @contextmanager
    def chain(self, parent: int, request: int | None = None) -> Iterator[None]:
        if not 0 < parent <= self.sequence:
            raise ValueError("Unknown parent")
        token = self._chain.set((parent, request or self._chain.get()[1]))
        try:
            yield
        finally:
            self._chain.reset(token)

    def emit(
        self,
        source: Source,
        target: str,
        action: Operation,
        outcome: Outcome,
        *,
        revision: int | None = None,
        reason: Reason | None = None,
    ) -> Event:
        parent, request = self._chain.get()
        event = Event(
            sequence=self.sequence + 1,
            at_ms=self.clock.now_ms,
            source=source,
            target=self.actor(target).alias,
            action=action,
            outcome=outcome,
            parent=parent,
            request=request,
            revision=revision,
            reason=reason,
        )
        self.sequence = event.sequence
        self._events.append(event)
        for listener in tuple(self._listeners):
            try:
                listener(event)
            except Exception:  # noqa: BLE001 - evidence cannot change the device outcome
                self._listeners.remove(listener)
        self._changed.set()
        self._changed = asyncio.Event()
        return event

    def recent(self, limit: int) -> tuple[Event, ...]:
        if limit < 0:
            raise ValueError("Invalid event limit")
        return tuple(self._events)[-limit:] if limit else ()

    def since(self, cursor: int) -> tuple[Event, ...]:
        if cursor < self.sequence - len(self._events) or cursor > self.sequence:
            raise Gap()
        return tuple(event for event in self._events if event.sequence > cursor)

    async def wait(self, cursor: int) -> tuple[Event, ...]:
        while cursor == self.sequence:
            await self._changed.wait()
        return self.since(cursor)

    def admit(self, action: Action, enqueue: Callable[[Action], None]) -> Receipt:
        """Enqueue synchronously or raise before any effect on rejection.

        Queue members inherit the causal chain. No I/O or await until committed.
        """
        if action.generation != self.generation:
            raise Conflict()
        if prior := self._receipts.get(action.action_id):
            if prior[0] != action:
                raise Conflict()
            return prior[1]
        actor = self.actor(action.target)
        if action.version != actor.version:
            raise Conflict()
        command = action.command
        if isinstance(command, Physical) and (
            actor.kind != "reader" or self.actor(command.card).kind != "card"
        ):
            raise ValueError("Expected a reader and a card")
        if command.op in ("advance", "speed", "step") and actor.kind != "clock":
            raise ValueError("Expected the clock")
        # Reserve the next sequence so scheduled work inherits the admission.
        token = self._chain.set((self.sequence + 1, None))
        try:
            enqueue(action)
        finally:
            self._chain.reset(token)
        version = self.changed(actor.alias)
        event = self.emit(
            "control", actor.alias, action.command.op, "accepted", revision=version
        )
        receipt = Receipt(
            generation=self.generation, sequence=event.sequence, version=version
        )
        self._receipts[action.action_id] = (action, receipt)
        if len(self._receipts) > self._window:
            self._receipts.popitem(last=False)
        return receipt
