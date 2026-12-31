# SPDX-License-Identifier: AGPL-3.0-only

import random
from collections.abc import Awaitable, Callable, Iterator, Mapping
from contextlib import contextmanager, suppress
from dataclasses import replace
from typing import Literal, Protocol, runtime_checkable
from uuid import UUID, uuid4

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict
from sqlalchemy import Engine, select

from beepcorn.activity import (
    ActivityDetails,
    ActivityEvent,
    ActivityKind,
    ActivityOutcome,
    PositiveId,
    record_activity,
)
from beepcorn.cards import bindings, cards
from beepcorn.pairing import Pairing
from beepcorn.playback import Destination, SeriesExhausted, play
from beepcorn.playback_policy import PlaybackOverrides
from beepcorn.playback_session import EndPort, SessionOwner
from beepcorn.playback_settings import Preferences, load
from beepcorn.plex_playback import PlaybackError
from beepcorn.readers import ReaderView, readers
from beepcorn.scan_dispatcher import (
    DestinationSnapshot,
    PlaybackIntent,
    SameCardActions,
    ScanCard,
    ScanDispatcher,
    TagScan,
)
from beepcorn.tag_events import parse_tag_event
from beepcorn.timing import REAL_TIME, Timing


class PlayerPort(Destination, EndPort, Protocol): ...


@runtime_checkable
class Stoppable(Protocol):
    async def stop(self, intent: PlaybackIntent) -> None: ...


class WebPlay(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reader_id: UUID
    card_id: PositiveId
    confirmation: UUID | None = None
    action: Literal["play", "stop"] = "play"


class Outcome(BaseModel):
    outcome: Literal[
        "submitted",
        "confirm",
        "unknown_tag",
        "ignored",
        "unavailable",
        "failed",
        "timeout",
        "mismatch",
    ]
    confirmation: UUID | None = None


Cue = Literal["read", "success", "confirm", "unknown_tag", "failure"]
Feedback = Callable[[str, Cue], Awaitable[None]]


class PlaybackObserver(Protocol):
    def begin(self, reader_id: UUID, continuation: bool) -> Callable[[], None]: ...
    def committed(self, request_id: UUID, entry: int) -> None: ...
    def suppressed(self, device: str) -> None: ...


class Pipeline:
    def __init__(
        self,
        engine: Engine,
        pairing: Pairing,
        ports: Mapping[str, PlayerPort],
        feedback: Feedback | None,
        *,
        timing: Timing = REAL_TIME,
        observer: PlaybackObserver | None = None,
        disabled_feedback: Callable[[str, Cue], None] | None = None,
        reader_allowed: Callable[[str, str], bool] | None = None,
        choose: Callable[[tuple[str, ...]], str] = random.choice,
    ):
        self.engine = engine
        self.pairing = pairing
        self.ports = ports
        self.feedback = feedback
        self.observer = observer
        self.disabled_feedback = disabled_feedback
        self.reader_allowed = reader_allowed
        self.timing = timing
        self.choose = choose
        self.dispatcher = ScanDispatcher(
            clock=timing.monotonic, lock_factory=timing.lock
        )
        self.owners: dict[str, SessionOwner] = {}
        self._epochs: dict[str, int] = {}
        self.configure(load(engine))

    def configure(self, preferences: Preferences):
        self.preferences = preferences
        self.dispatcher.configure(
            preferences.policy,
            SameCardActions(preferences.film_rescan, preferences.series_rescan),
            preferences.confirmation_seconds,
        )
        for owner in self.owners.values():
            owner.cancel()

    def destination_lost(self, key: str):
        self._epochs[key] = self._epochs.get(key, 0) + 1
        self.dispatcher.invalidate(key)
        if owner := self.owners.get(key):
            owner.cancel()

    def disconnect(self, device: str):
        self.pairing.disconnect(device)
        with self.engine.begin() as db:
            row = (
                db.execute(select(readers).where(readers.c.ha_device_id == device))
                .mappings()
                .one_or_none()
            )
            if not row:
                return
            reader = ReaderView.model_validate(row)
            if reader.destination_id:
                self.destination_lost(str(reader.destination_id))
            record_activity(
                db,
                ActivityEvent(
                    kind="connection",
                    outcome="failure",
                    reader_id=reader.id,
                    destination_id=reader.destination_id,
                    details=ActivityDetails(
                        integration="home_assistant", reason="disconnected"
                    ),
                ),
            )

    @contextmanager
    def _observe(
        self, reader_id: UUID, *, continuation: bool = False
    ) -> Iterator[None]:
        # Observability is best effort. Never suppress an error from playback.
        finish = None
        if self.observer:
            with suppress(Exception):
                finish = self.observer.begin(reader_id, continuation)
        try:
            yield
        finally:
            if finish:
                with suppress(Exception):
                    finish()

    def _committed(self, request_id: UUID, entry: int) -> None:
        if self.observer:
            with suppress(Exception):
                self.observer.committed(request_id, entry)

    async def scan(self, payload: object, *, scan_only: bool = False) -> Outcome:
        event = parse_tag_event(payload)
        admit = self.pairing.scan_only if scan_only else self.pairing.present
        if not admit(event.device_id, event.tag_id):
            if self.observer:
                with suppress(Exception):
                    self.observer.suppressed(event.device_id)
            return Outcome(outcome="ignored")
        with self.engine.connect() as db:
            reader = db.scalar(
                select(readers.c.id).where(readers.c.ha_device_id == event.device_id)
            )
            card_id = db.scalar(
                select(bindings.c.card_id).where(bindings.c.tag_id == event.tag_id)
            )
        if not reader:
            return Outcome(outcome="ignored")
        return await self.route(
            UUID(reader), card_id, tag=event.tag_id, scan_only=scan_only
        )

    async def route(
        self,
        reader_id: UUID,
        card_id: int | None,
        *,
        tag: str | None = None,
        scan_only: bool = False,
        confirmation: UUID | None = None,
    ) -> Outcome:
        with self._observe(reader_id):
            return await self._route(
                reader_id,
                card_id,
                tag=tag,
                confirmation=confirmation,
                scan_only=scan_only,
            )

    async def _route(
        self,
        reader_id: UUID,
        card_id: int | None,
        *,
        tag: str | None = None,
        scan_only: bool = False,
        confirmation: UUID | None = None,
    ) -> Outcome:
        with self.engine.connect() as db:
            row = (
                db.execute(select(readers).where(readers.c.id == str(reader_id)))
                .mappings()
                .one_or_none()
            )
            if not row:
                return Outcome(outcome="unavailable")
            reader = ReaderView.model_validate(row)
            if not reader.destination_id or not reader.plex_profile_id:
                return Outcome(outcome="unavailable")
            item = (
                db.execute(select(cards).where(cards.c.id == card_id))
                .mappings()
                .one_or_none()
            )
        card = (
            ScanCard(
                item["id"],
                item["kind"],
                PlaybackOverrides.model_validate(item["playback_overrides"]),
            )
            if item
            else None
        )
        key = str(reader.destination_id)
        if self.reader_allowed and not self.reader_allowed(str(reader_id), key):
            return Outcome(outcome="unavailable")
        epoch = self._epochs.get(key, 0)
        admitted = self.preferences
        port = self.ports.get(key)
        request_id = uuid4()
        owner = self.owners.setdefault(key, SessionOwner())
        scan = TagScan(
            str(reader.id),
            key,
            reader.plex_profile_id,
            tag or f"web:{card_id}",
            True,
            card,
            scan_only=scan_only,
        )

        def log(
            kind: ActivityKind,
            outcome: ActivityOutcome,
            details: ActivityDetails | None = None,
        ):
            with self.engine.begin() as db:
                entry = record_activity(
                    db,
                    ActivityEvent(
                        kind=kind,
                        outcome=outcome,
                        reader_id=reader.id,
                        destination_id=reader.destination_id,
                        card_id=card_id,
                        request_id=request_id,
                        details=details or ActivityDetails(),
                    ),
                )
            self._committed(request_id, entry)

        async def cue(value: Cue):
            if tag and not self.preferences.feedback and self.disabled_feedback:
                self.disabled_feedback(reader.ha_device_id, value)
            if self.feedback and tag and self.preferences.feedback:
                try:
                    async with self.timing.timeout(2):
                        await self.feedback(reader.ha_device_id, value)
                except (OSError, ValueError, RuntimeError):
                    log(
                        "connection",
                        "failure",
                        ActivityDetails(
                            integration="home_assistant", reason="unavailable"
                        ),
                    )

        async def observe(destination_id: str):
            if (
                admitted is not self.preferences
                or epoch != self._epochs.get(key, 0)
                or not port
            ):
                return DestinationSnapshot(0, available=False)
            try:
                async with self.timing.timeout(5):
                    state = await port.snapshot()
            except (OSError, ValueError, RuntimeError, PlaybackError):
                self.destination_lost(key)
                raise
            if not state.available:
                self.destination_lost(key)
            if admitted is not self.preferences or epoch != self._epochs.get(key, 0):
                return DestinationSnapshot(0, available=False)
            return state

        def still_bound() -> bool:
            if (
                admitted is not self.preferences
                or epoch != self._epochs.get(key, 0)
                or self.ports.get(key) is not port
                or (
                    self.reader_allowed and not self.reader_allowed(str(reader_id), key)
                )
            ):
                return False
            with self.engine.connect() as db:
                saved = (
                    db.execute(select(readers).where(readers.c.id == str(reader_id)))
                    .mappings()
                    .one_or_none()
                )
                target = (
                    db.execute(select(cards).where(cards.c.id == card_id))
                    .mappings()
                    .one_or_none()
                )
                return (
                    saved == row
                    and target == item
                    and (
                        not tag
                        or db.scalar(
                            select(bindings.c.card_id).where(bindings.c.tag_id == tag)
                        )
                        == card_id
                    )
                )

        async def submit(intent: PlaybackIntent):
            assert port
            if not still_bound():
                raise PlaybackError("configuration_changed")
            intent = replace(intent, binding_current=still_bound)
            log("playback_request", "pending")
            if intent.action in ("start", "switch", "next_episode"):
                owner.cancel()
            try:
                prefs = self.preferences
                result = await play(
                    port,
                    intent,
                    str(request_id),
                    prefs.policy,
                    timing=self.timing,
                    choose=self.choose,
                )
                observed = await observe(key)
                if prefs is self.preferences:
                    owner.accept(intent, result, observed, prefs.end)
                elif observed != DestinationSnapshot(result.revision, result.session):
                    raise PlaybackError("session_mismatch")
            except BaseException:
                owner.cancel()
                raise

        async def acknowledge() -> None:
            log("scan", "pending")
            await cue("read")

        try:
            result = await self.dispatcher.tap(
                scan,
                observe,
                submit,
                web=tag is None,
                confirmation=confirmation,
                acknowledge=acknowledge if tag else None,
            )
        except TimeoutError:
            response = Outcome(outcome="timeout")
        except PlaybackError:
            response = Outcome(outcome="mismatch")
        except (OSError, ValueError, RuntimeError):
            response = Outcome(outcome="failed")
        else:
            response = Outcome.model_validate(
                {"outcome": result.outcome, "confirmation": result.confirmation}
            )
        match response.outcome:
            case "submitted":
                log("playback_outcome", "success")
                await cue("success")
            case "ignored":
                log("playback_outcome", "ignored")
            case "confirm":
                log(
                    "playback_outcome",
                    "pending",
                    ActivityDetails(reason="confirmation_required"),
                )
                await cue("confirm")
            case "unknown_tag":
                log(
                    "playback_outcome",
                    "ignored",
                    ActivityDetails(reason="unrecognized_card"),
                )
                await cue("unknown_tag")
            case _:
                reason = {"timeout": "timeout", "mismatch": "session_mismatch"}.get(
                    response.outcome, "unavailable"
                )
                log(
                    "playback_outcome",
                    "failure",
                    ActivityDetails.model_validate({"reason": reason}),
                )
                await cue("failure")
        return response

    async def stop(self, body: WebPlay) -> Outcome:
        """A stop can never fall through to selection, preparation or start."""
        with self.engine.connect() as db:
            key = db.scalar(
                select(readers.c.destination_id).where(
                    readers.c.id == str(body.reader_id)
                )
            )
        owner = self.owners.get(key) if key else None
        owned = owner.current if owner else None
        port = self.ports.get(key) if key else None
        if (
            not key
            or not owner
            or not owned
            or not isinstance(port, Stoppable)
            or body.confirmation
            or owned.intent.reader_id != str(body.reader_id)
            or owned.intent.card.id != body.card_id
        ):
            return Outcome(outcome="unavailable")
        request_id = uuid4()

        def log(kind: ActivityKind, outcome: ActivityOutcome):
            with self.engine.begin() as db:
                record_activity(
                    db,
                    ActivityEvent(
                        kind=kind,
                        outcome=outcome,
                        request_id=request_id,
                        destination_id=UUID(key),
                        reader_id=body.reader_id,
                        card_id=body.card_id,
                    ),
                )

        async with self.dispatcher.lock(key):
            if owner.current is not owned or self.ports.get(key) is not port:
                return Outcome(outcome="unavailable")
            log("playback_request", "pending")
            owner.cancel()
            self.dispatcher.invalidate(key)
            try:
                async with self.timing.timeout(15):
                    if await port.snapshot() != owned.observed:
                        raise PlaybackError("session_mismatch")
                    await port.stop(replace(owned.intent, expected=owned.observed))
                    after = await port.snapshot()
                    if (
                        not after.available
                        or after.session
                        or after.revision <= owned.observed.revision
                    ):
                        raise PlaybackError("unverified_stop")
            except TimeoutError:
                response = Outcome(outcome="timeout")
            except (PlaybackError, OSError, ValueError, RuntimeError):
                response = Outcome(outcome="failed")
            else:
                response = Outcome(outcome="submitted")
            log(
                "playback_outcome",
                "success" if response.outcome == "submitted" else "failure",
            )
            return response

    async def ended(
        self,
        key: str,
        prior: DestinationSnapshot,
        idle: DestinationSnapshot,
        reason: Literal["completed", "stopped", "unknown"],
    ):
        owner = self.owners.get(key)
        if not owner:
            return
        port = self.ports.get(key)
        if not port:
            owner.cancel()
            return

        async def advance(intent: PlaybackIntent, after_key: str):
            with self._observe(UUID(intent.reader_id), continuation=True):
                return await continue_series(intent, after_key)

        async def continue_series(intent: PlaybackIntent, after_key: str):
            request_id = uuid4()

            def record(kind: ActivityKind, outcome: ActivityOutcome):
                with self.engine.begin() as db:
                    entry = record_activity(
                        db,
                        ActivityEvent(
                            kind=kind,
                            outcome=outcome,
                            reader_id=UUID(intent.reader_id),
                            destination_id=UUID(key),
                            card_id=intent.card.id,
                            request_id=request_id,
                        ),
                    )
                self._committed(request_id, entry)

            record("playback_request", "pending")
            try:
                result = await play(
                    port,
                    intent,
                    str(request_id),
                    self.preferences.policy,
                    after_key=after_key,
                    timing=self.timing,
                    choose=self.choose,
                )
                async with self.timing.timeout(5):
                    observed = await port.snapshot()
                if observed != DestinationSnapshot(result.revision, result.session):
                    raise PlaybackError("session_mismatch")
            except SeriesExhausted:
                record("playback_outcome", "ignored")
                raise
            except (PlaybackError, ValueError, OSError, RuntimeError):
                record("playback_outcome", "failure")
                raise
            record("playback_outcome", "success")
            return result

        await owner.finish(
            port,
            prior,
            idle,
            reason,
            advance,
            lock=self.dispatcher.lock(key),
            sleep=self.timing.sleep,
            monotonic=self.timing.monotonic,
            timeout_scope=self.timing.timeout,
        )


router = APIRouter(prefix="/api/v1")


@router.post("/play")
async def web_play(body: WebPlay, request: Request) -> Outcome:
    pipeline: Pipeline = request.app.state.playback
    if body.action == "stop":
        return await pipeline.stop(body)
    return await pipeline.route(
        body.reader_id, body.card_id, confirmation=body.confirmation
    )
