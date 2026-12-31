# SPDX-License-Identifier: AGPL-3.0-only
"""Single-process pairing leases. Only trusted reader adapters supply evidence."""

import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from threading import Lock
from typing import Annotated, Literal, Protocol
from uuid import UUID, uuid4

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import Connection, Engine, select
from sqlalchemy.exc import SQLAlchemyError

from beepcorn.activity import (
    ActivityDetails,
    ActivityEvent,
    PositiveId,
    record_activity,
)
from beepcorn.cards import bindings, cards
from beepcorn.readers import readers
from beepcorn.tag_events import (
    TAG_URL_PREFIX,
    TagEvents,
    normalise_tag_id,
    parse_tag_event,
)

Method = Literal["phone", "writer"]
Action = Literal["cancel", "retry", "confirm"]
Status = Literal[
    "present",
    "confirm",
    "phone",
    "verify",
    "remove",
    "mismatch",
    "complete",
    "cancelled",
    "expired",
    "disconnected",
    "failed",
]
TERMINAL = {"complete", "cancelled", "expired", "disconnected", "failed"}
TIMEOUT = 300


class ReaderPort(Protocol):
    """A presence-aware adapter. Commands must be nonblocking and never replayed."""

    @property
    def methods(self) -> tuple[Method, ...]: ...

    def write(self, session_id: UUID, version: int, url: str) -> None:
        """Accept a write for the currently held tag, or raise OSError."""
        ...


class Start(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reader_id: UUID
    card_ids: Annotated[tuple[PositiveId, ...], Field(min_length=1, max_length=100)]
    method: Method

    @model_validator(mode="after")
    def unique_cards(self) -> "Start":
        if len(set(self.card_ids)) != len(self.card_ids):
            raise ValueError("Choose each card once.")
        return self


class Session(Start):
    id: UUID = Field(default_factory=uuid4)
    version: int = 1
    completed: int = 0
    status: Status = "present"
    tag_url: str | None = None
    replace_title: str | None = None


@dataclass
class Lease:
    session: Session
    device: str
    deadline: float
    previous: str | None = None
    owner: int | None = None
    expected: str | None = None

    @property
    def card_id(self) -> int:
        return self.session.card_ids[self.session.completed]

    def move(self, status: Status) -> None:
        state = self.session
        state.version += 1
        state.status = status
        if status != "confirm":
            state.replace_title = None
        if status != "phone":
            state.tag_url = None
        if status not in ("phone", "verify", "confirm"):
            self.previous = None
            self.owner = None
            self.expected = None


class Pairing:
    def __init__(
        self,
        engine: Engine,
        ports: Mapping[str, ReaderPort],
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.engine = engine
        self.ports = ports
        self.clock = clock
        self._events = TagEvents()
        self._last_scan: dict[str, str] = {}
        self._sessions: dict[UUID, Lease] = {}
        self._lock = Lock()

    def _active(self) -> list[Lease]:
        now = self.clock()
        active = []
        for key, lease in list(self._sessions.items()):
            if lease.session.status not in TERMINAL and now >= lease.deadline:
                lease.move("expired")
            if lease.session.status not in TERMINAL:
                active.append(lease)
            elif now >= lease.deadline + TIMEOUT:
                del self._sessions[key]
        return active

    def _get(self, key: UUID) -> Lease:
        self._active()
        lease = self._sessions.get(key)
        if lease is None:
            raise HTTPException(404, "Pairing session not found.")
        return lease

    def _available(self, db: Connection, lease: Lease) -> bool:
        state = lease.session
        port = self.ports.get(lease.device)
        return bool(
            port
            and state.method in port.methods
            and db.scalar(
                select(readers.c.id).where(
                    readers.c.id == str(state.reader_id),
                    readers.c.ha_device_id == lease.device,
                    readers.c.role != "playback",
                )
            )
            and db.scalar(select(cards.c.id).where(cards.c.id == lease.card_id))
        )

    def start(self, selection: Start) -> Session:
        with self._lock, self.engine.begin() as db:
            device = db.scalar(
                select(readers.c.ha_device_id).where(
                    readers.c.id == str(selection.reader_id),
                    readers.c.role != "playback",
                )
            )
            if not device:
                raise HTTPException(404, "Programming reader not found.")
            ids = set(
                db.scalars(select(cards.c.id).where(cards.c.id.in_(selection.card_ids)))
            )
            if len(ids) != len(selection.card_ids):
                raise HTTPException(404, "A selected card was not found.")
            port = self.ports.get(device)
            if not port or selection.method not in port.methods:
                raise HTTPException(409, "Reader method unavailable.")
            for lease in self._active():
                if (
                    device == lease.device
                    or selection.reader_id == lease.session.reader_id
                    or ids.intersection(lease.session.card_ids)
                    or lease.owner in ids
                ):
                    raise HTTPException(409, "Reader or card already in use.")
            # A presence update can precede the matching HA tag event.
            if self._events.held(device) or getattr(port, "occupied", False):
                raise HTTPException(409, "Remove the tag before starting.")
            state = Session(**selection.model_dump())
            lease = Lease(state, device, self.clock() + TIMEOUT)
            self._sessions[state.id] = lease
            return state.model_copy()

    def latest(self, reader_id: UUID) -> tuple[Session, float] | None:
        """Read-only status, including the final step during its retention window."""
        with self._lock:
            now = self.clock()
            for lease in reversed(self._sessions.values()):
                if (
                    lease.session.reader_id != reader_id
                    or now >= lease.deadline + TIMEOUT
                ):
                    continue
                session = lease.session.model_copy()
                if session.status not in TERMINAL and now >= lease.deadline:
                    session.status = "expired"
                    session.tag_url = session.replace_title = None
                return session, lease.deadline
        return None

    def current(self, reader_id: UUID) -> Session | None:
        """A detached view of the active lease for a trusted reader."""
        with self._lock:
            for lease in self._active():
                if lease.session.reader_id == reader_id:
                    return lease.session.model_copy()
        return None

    def status(self, key: UUID) -> Session:
        with self._lock:
            lease = self._get(key)
            if lease.session.status not in TERMINAL:
                with self.engine.connect() as db:
                    if not self._available(db, lease):
                        lease.move("disconnected")
            return lease.session.model_copy()

    def act(self, key: UUID, version: int, action: Action) -> Session:
        with self._lock:
            lease = self._get(key)
            state = lease.session
            if state.status in TERMINAL or version != state.version:
                raise HTTPException(409, "Pairing session has changed.")
            if action == "cancel":
                lease.move("cancelled")
            elif (
                action == "retry"
                and state.status == "mismatch"
                and not self._events.held(lease.device)
            ):
                lease.move("present")
            elif (
                action == "confirm"
                and state.status == "confirm"
                and self._events.held(lease.device)
            ):
                self._prepare(lease)
            else:
                raise HTTPException(
                    409, "Check the pairing step and remove the tag if needed."
                )
            return state.model_copy()

    def _prepare(self, lease: Lease) -> None:
        state = lease.session
        with self.engine.connect() as db:
            if not self._available(db, lease):
                lease.move("disconnected")
                return
            if (
                lease.previous
                and db.scalar(
                    select(bindings.c.card_id).where(
                        bindings.c.tag_id == lease.previous
                    )
                )
                != lease.owner
            ):
                lease.move("failed")
                return
        if self.clock() >= lease.deadline:
            lease.move("expired")
            return
        lease.expected = str(uuid4())
        url = TAG_URL_PREFIX + lease.expected
        if state.method == "phone":
            lease.move("phone")
            state.tag_url = url
        else:
            lease.move("verify")
            try:
                port = self.ports.get(lease.device)
                if not port:
                    lease.move("disconnected")
                    return
                port.write(state.id, state.version, url)
            except OSError:
                lease.move("failed")

    def _inspect(self, lease: Lease, tag: str | None, active: list[Lease]) -> None:
        if tag and any(
            other is not lease and tag in (other.previous, other.expected)
            for other in active
        ):
            lease.move("mismatch")
            return
        if tag:
            with self.engine.connect() as db:
                known = db.execute(
                    select(cards.c.id, cards.c.title)
                    .join(bindings)
                    .where(bindings.c.tag_id == tag)
                ).one_or_none()
            if known:
                # Reusing an earlier card's tag would invalidate a verified batch.
                if known.id != lease.card_id and any(
                    known.id in other.session.card_ids or known.id == other.owner
                    for other in active
                ):
                    lease.move("mismatch")
                    return
                lease.previous = tag
                lease.owner = known.id
                lease.session.replace_title = known.title
                lease.move("confirm")
                return
        self._prepare(lease)

    def _verify(self, lease: Lease, tag: str | None) -> None:
        if not tag or tag != lease.expected:
            lease.move("mismatch")
            return
        state = lease.session
        try:
            with self.engine.begin() as db:
                if not self._available(db, lease):
                    lease.move("disconnected")
                    return
                if self.clock() >= lease.deadline:
                    lease.move("expired")
                    return
                if lease.previous:
                    deleted = db.execute(
                        bindings.delete().where(
                            bindings.c.tag_id == lease.previous,
                            bindings.c.card_id == lease.owner,
                        )
                    )
                    if deleted.rowcount != 1:
                        lease.move("failed")
                        return
                db.execute(bindings.insert().values(tag_id=tag, card_id=lease.card_id))
                record_activity(
                    db,
                    ActivityEvent(
                        kind="pairing",
                        outcome="success",
                        card_id=lease.card_id,
                        reader_id=state.reader_id,
                        details=ActivityDetails(
                            operation="updated" if lease.previous else "created"
                        ),
                    ),
                )
        except SQLAlchemyError:
            lease.move("failed")
            return
        state.completed += 1
        lease.deadline = self.clock() + TIMEOUT
        lease.move("complete" if state.completed == len(state.card_ids) else "remove")

    def readback(self, key: UUID, version: int, tag_id: str | None) -> None:
        """Correlate a writer result to its exact command, never to a later card."""
        with self._lock:
            self._active()
            lease = self._sessions.get(key)
            if (
                not lease
                or lease.session.status != "verify"
                or lease.session.version != version
            ):
                return
            try:
                tag = normalise_tag_id(tag_id) if tag_id is not None else None
            except ValueError:
                tag = None
            self._verify(lease, tag)

    def scan(self, payload: object) -> bool:
        """Return true only for a fresh normal scan eligible for playback routing."""
        event = parse_tag_event(payload)
        return self.present(event.device_id, event.tag_id)

    def scan_only(self, device: str, tag_id: str) -> bool:
        """No occupancy or pairing claims from a Companion notification."""
        tag = normalise_tag_id(tag_id)
        with self._lock, self.engine.connect() as db:
            role = db.scalar(
                select(readers.c.role).where(readers.c.ha_device_id == device)
            )
            if role not in ("playback", "both") or self._last_scan.get(device) == tag:
                return False
            self._last_scan[device] = tag
            return not any(
                lease.device == device or tag in (lease.previous, lease.expected)
                for lease in self._active()
            )

    def present(self, device: str, tag_id: str | None) -> bool:
        """None means an adapter positively identified a blank tag."""
        tag = normalise_tag_id(tag_id) if tag_id is not None else None
        with self._lock:
            active = self._active()
            with self.engine.connect() as db:
                role = db.scalar(
                    select(readers.c.role).where(readers.c.ha_device_id == device)
                )
            if role is None or not self._events.present(device, tag or "blank"):
                return False
            for lease in active:
                if lease.device != device:
                    continue
                state = lease.session
                if state.status == "present":
                    self._inspect(lease, tag, active)
                elif state.status == "phone":
                    self._verify(lease, tag)
                return False
            return (
                tag is not None
                and role in ("playback", "both")
                and not any(tag in (lease.previous, lease.expected) for lease in active)
            )

    def removed(self, device: str) -> None:
        with self._lock:
            if not self._events.removed(device):
                return
            for lease in self._active():
                if lease.device != device:
                    continue
                if lease.session.status in ("remove", "confirm"):
                    lease.move("present")
                elif lease.session.status == "verify":
                    lease.move("mismatch")

    def disconnect(self, device: str) -> None:
        with self._lock:
            self._events.disconnect(device)
            for lease in self._active():
                if lease.device == device:
                    lease.move("disconnected")
