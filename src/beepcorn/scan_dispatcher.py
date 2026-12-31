# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
import math
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Literal
from uuid import UUID, uuid4

from beepcorn.playback_policy import (
    PlaybackOverrides,
    PlaybackPolicy,
    resolve_playback_policy,
)

FilmRescan = Literal["pause_resume", "ignore", "restart"]
SeriesRescan = Literal["pause_resume", "ignore", "restart", "next_episode"]
PlaybackAction = Literal[
    "start", "switch", "pause", "resume", "restart", "next_episode"
]
ScanOutcome = Literal[
    "held", "released", "unknown_tag", "unavailable", "ignored", "confirm", "submitted"
]


@dataclass(frozen=True, slots=True)
class SameCardActions:
    film: FilmRescan = "pause_resume"
    series: SeriesRescan = "pause_resume"


@dataclass(frozen=True, slots=True)
class ScanCard:
    id: int
    kind: Literal["film", "series"]
    overrides: PlaybackOverrides | None = None


@dataclass(frozen=True, slots=True)
class TagScan:
    reader_id: str
    destination_id: str
    profile_id: str
    tag_id: str
    present: bool
    card: ScanCard | None = None
    scan_only: bool = False


@dataclass(frozen=True, slots=True)
class ObservedSession:
    """A card ID is supplied only for a session the caller has matched to that card."""

    id: str
    profile_id: str
    media_key: str
    status: Literal["playing", "paused"]
    card_id: int | None = None
    remaining_episodes: int | None = None


@dataclass(frozen=True, slots=True)
class DestinationSnapshot:
    """The observer advances revision on every material transition, including loss of state."""

    revision: int
    session: ObservedSession | None = None
    available: bool = True


@dataclass(frozen=True, slots=True)
class PlaybackIntent:
    action: PlaybackAction
    reader_id: str
    destination_id: str
    profile_id: str
    card: ScanCard
    expected: DestinationSnapshot
    # A missing budget for same-item actions preserves the existing session budget.
    episode_budget: int | None = None
    # Recheck admission at delayed device effects without exposing a physical tag.
    binding_current: Callable[[], bool] | None = field(
        default=None, repr=False, compare=False
    )


@dataclass(frozen=True, slots=True)
class DispatchResult:
    outcome: ScanOutcome
    intent: PlaybackIntent | None = None
    confirmation_deadline: float | None = None
    confirmation: UUID | None = None


@dataclass(frozen=True, slots=True)
class _Confirmation:
    reader_id: str
    tag_id: str
    profile_id: str
    card_id: int
    snapshot: DestinationSnapshot
    deadline: float
    token: UUID | None


class ScanDispatcher:
    """Serialize scans for each destination, including the observation and submission."""

    def __init__(
        self,
        *,
        clock: Callable[[], float] = time.monotonic,
        lock_factory: Callable[[], asyncio.Lock] = asyncio.Lock,
        confirmation_seconds: float = 5,
        same_card: SameCardActions = SameCardActions(),
        policy: PlaybackPolicy | None = None,
    ) -> None:
        if not math.isfinite(confirmation_seconds) or confirmation_seconds <= 0:
            raise ValueError("Confirmation window must be positive and finite.")
        self._clock = clock
        self._confirmation_seconds = confirmation_seconds
        self._same_card = same_card
        self._policy = policy if policy is not None else PlaybackPolicy()
        self._lock_factory = lock_factory
        self._locks: dict[str, asyncio.Lock] = {}
        self._held_tags: dict[str, tuple[str, str]] = {}
        self._pending: dict[str, _Confirmation] = {}

    def configure(
        self,
        policy: PlaybackPolicy,
        same_card: SameCardActions,
        confirmation_seconds: int,
    ):
        if confirmation_seconds <= 0:
            raise ValueError("Invalid confirmation window.")
        self._policy = policy
        self._same_card = same_card
        self._confirmation_seconds = confirmation_seconds
        self._pending.clear()

    def pending(self, destination_id: str) -> tuple[str, float] | None:
        confirmation = self._pending.get(destination_id)
        if confirmation and confirmation.deadline > self._clock():
            return confirmation.reader_id, confirmation.deadline
        return None

    def invalidate(self, destination_id: str):
        self._pending.pop(destination_id, None)

    def lock(self, destination_id: str) -> asyncio.Lock:
        if destination_id not in self._locks:
            self._locks[destination_id] = self._lock_factory()
        return self._locks[destination_id]

    async def tap(
        self,
        scan: TagScan,
        observe: Callable[[str], Awaitable[DestinationSnapshot]],
        submit: Callable[[PlaybackIntent], Awaitable[None]],
        *,
        web: bool = False,
        confirmation: UUID | None = None,
        acknowledge: Callable[[], Awaitable[None]] | None = None,
    ) -> DispatchResult:
        """One discrete UI action or a fresh presentation gated by Pairing."""
        # A presentation already in flight cannot approve a later prompt.
        offered = self._pending.get(scan.destination_id)
        if acknowledge:
            await acknowledge()
        async with self.lock(scan.destination_id):
            return await self._tap_locked(
                scan, observe, submit, web, confirmation, offered
            )

    async def dispatch(
        self,
        scan: TagScan,
        observe: Callable[[str], Awaitable[DestinationSnapshot]],
        submit: Callable[[PlaybackIntent], Awaitable[None]],
    ) -> DispatchResult:
        """Submit within the lock. The callback must make the next observation current."""
        offered = self._pending.get(scan.destination_id)
        lock = self.lock(scan.destination_id)
        async with lock:
            return await self._dispatch_locked(scan, observe, submit, offered)

    async def _dispatch_locked(
        self,
        scan: TagScan,
        observe: Callable[[str], Awaitable[DestinationSnapshot]],
        submit: Callable[[PlaybackIntent], Awaitable[None]],
        offered: _Confirmation | None,
    ) -> DispatchResult:
        presence = (scan.destination_id, scan.tag_id)
        if not scan.present:
            if self._held_tags.get(scan.reader_id) == presence:
                del self._held_tags[scan.reader_id]
            return DispatchResult("released")
        if scan.reader_id in self._held_tags:
            return DispatchResult("held")
        self._held_tags[scan.reader_id] = presence

        return await self._tap_locked(scan, observe, submit, False, None, offered)

    async def _tap_locked(
        self,
        scan: TagScan,
        observe: Callable[[str], Awaitable[DestinationSnapshot]],
        submit: Callable[[PlaybackIntent], Awaitable[None]],
        web: bool,
        confirmation: UUID | None,
        offered: _Confirmation | None,
    ) -> DispatchResult:
        card = scan.card
        if card is None:
            pending = self._pending.get(scan.destination_id)
            if pending is not None and pending.reader_id == scan.reader_id:
                del self._pending[scan.destination_id]
            return DispatchResult("unknown_tag")

        try:
            snapshot = await observe(scan.destination_id)
        finally:
            # A failed observation consumes the pending switch too.
            pending = self._pending.pop(scan.destination_id, None)
        if not snapshot.available:
            return DispatchResult("unavailable")
        if confirmation is not None and (
            not web
            or not pending
            or pending is not offered
            or pending.token != confirmation
            or pending.snapshot != snapshot
            or pending.card_id != card.id
            or pending.reader_id != scan.reader_id
            or pending.profile_id != scan.profile_id
            or pending.deadline <= self._clock()
        ):
            return DispatchResult("unavailable")
        session = snapshot.session
        if session is None:
            action: PlaybackAction = "start"
        elif scan.scan_only:
            # No positive lift evidence. Even a different NFC event cannot
            # authorise a switch, pause or repeat action on an active stream.
            return DispatchResult("ignored")
        elif session.card_id == card.id and session.profile_id == scan.profile_id:
            same = (
                self._same_card.film if card.kind == "film" else self._same_card.series
            )
            if same == "ignore":
                return DispatchResult("ignored")
            if same == "pause_resume":
                action = "pause" if session.status == "playing" else "resume"
            else:
                action = same
        else:
            now = self._clock()
            if (
                pending is None
                or pending is not offered
                or pending.token != confirmation
                or (web and confirmation is None)
                or pending.deadline <= now
                or pending.reader_id != scan.reader_id
                or pending.tag_id != scan.tag_id
                or pending.profile_id != scan.profile_id
                or pending.card_id != card.id
                or pending.snapshot != snapshot
            ):
                deadline = now + self._confirmation_seconds
                token = uuid4() if web else None
                self._pending[scan.destination_id] = _Confirmation(
                    scan.reader_id,
                    scan.tag_id,
                    scan.profile_id,
                    card.id,
                    snapshot,
                    deadline,
                    token,
                )
                return DispatchResult(
                    "confirm", confirmation_deadline=deadline, confirmation=token
                )
            action = "switch"

        budget = None
        if card.kind == "series" and action in {"start", "switch", "next_episode"}:
            budget = resolve_playback_policy(self._policy, card.overrides).episode_limit
        intent = PlaybackIntent(
            action,
            scan.reader_id,
            scan.destination_id,
            scan.profile_id,
            card,
            snapshot,
            budget,
        )
        await submit(intent)
        return DispatchResult("submitted", intent)
