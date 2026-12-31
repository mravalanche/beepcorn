# SPDX-License-Identifier: AGPL-3.0-only
"""Destination-bound Plex client and independent server observation.

A client survives replacement of a Beepcorn adapter. Request correlation and
card associations belong to the adapter and never survive its replacement.
"""

import asyncio
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from typing import Literal

from beepcorn.plex_playback import PlaybackError, StreamEvidence, StreamRequest
from beepcorn.scan_dispatcher import DestinationSnapshot, ObservedSession
from dev.living_room.faults import ALL, OBSERVED, Effects
from dev.living_room.library import PROFILES
from dev.living_room.sessions import Sessions, Stream, Transition
from dev.living_room.world import Operation, Outcome

Evidence = Literal[
    "fresh", "missing", "wrong_profile", "wrong_player", "wrong_item", "stale"
]


@dataclass(slots=True)
class Client:
    profile_id: str | None = PROFILES["account"].id
    single_item: bool = True
    breached: bool = False
    unavailable_profiles: set[str] = field(default_factory=set)
    blocked_profiles: set[str] = field(default_factory=set)
    denied_items: set[str] = field(default_factory=set)
    start_ms: int = 0
    observation_ms: int = 0
    reply: Literal["ok", "rejected", "lost"] = "ok"
    evidence: Evidence = "fresh"


@dataclass(frozen=True, slots=True)
class _Pending:
    request_id: str
    card_id: int
    stream: Stream
    revision: int


class Player:
    def __init__(
        self,
        sessions: Sessions,
        alias: str,
        destination_id: str,
        *,
        current: Callable[[], bool],
        online: Callable[[], bool],
        resolve: Callable[[int], str],
        client: Client,
        on_loss: Callable[[], None],
        check_profile: Callable[[str], None] | None = None,
    ):
        self.sessions = sessions
        self.alias = alias
        self.destination_id = destination_id
        self.world = sessions.world
        self.current = current
        self.online = online
        self.resolve = resolve
        self.client = client
        self.on_loss = on_loss
        self.check_profile = check_profile
        # Keep the visibility precondition local to this launch, including when
        # concurrent callers select different episodes of the same series.
        self._visible: ContextVar[tuple[str, str] | None] = ContextVar(
            "visible", default=None
        )
        self.last_observation: StreamEvidence | None = None
        self.uncertain = False
        self._pending: _Pending | None = None
        self._matched: DestinationSnapshot | None = None

    def _emit(self, action: Operation, outcome: Outcome) -> None:
        self.world.emit(
            "plex",
            self.alias,
            action,
            outcome,
            revision=self.sessions.revision(self.alias),
        )

    def _available(self) -> bool:
        if self.current() and self.online():
            return True
        # Even a transiently failed read severs the in-process association.
        # The lifecycle owner separately invalidates the destination epoch.
        self._matched = None
        if self._pending:
            self._ambiguous(self._pending)
        return False

    def _snapshot(self, revision: int, stream: Stream | None) -> DestinationSnapshot:
        if not stream:
            return DestinationSnapshot(revision)
        if stream.status == "buffering":
            return DestinationSnapshot(revision, available=False)
        card = None
        match = self._matched
        if (
            match
            and match.revision == revision
            and match.session
            and match.session.id == stream.id
        ):
            card = match.session.card_id
        return DestinationSnapshot(
            revision,
            ObservedSession(
                stream.id, stream.profile_id, stream.media_key, stream.status, card
            ),
        )

    def snapshot(self) -> DestinationSnapshot:
        revision = self.sessions.revision(self.alias)
        if not self._available() or self.uncertain or self._pending:
            return DestinationSnapshot(revision, available=False)
        snapshot = self._snapshot(revision, self.sessions.current(self.alias))
        server = snapshot
        if snapshot.session and snapshot.session.card_id is not None:
            server = replace(snapshot, session=replace(snapshot.session, card_id=None))
        self.last_observation = StreamEvidence(self.destination_id, server)
        return snapshot

    def _check(self, expected: DestinationSnapshot) -> None:
        if not expected.available or self.snapshot() != expected:
            raise PlaybackError("destination_changed")

    def invalidate(self) -> None:
        """Lose authority on restart, intervention, disconnection or retirement."""
        self.sessions.intervene(self.alias)
        self.disown()

    def disown(self) -> None:
        """Sever all grants and pending associations after a material transition."""
        self._pending = None
        self._matched = None
        self.last_observation = None
        self.on_loss()

    def _ambiguous(self, pending: _Pending) -> None:
        if self._pending is pending:
            self._pending = None
            self.uncertain = True
            self.on_loss()

    def reconcile(self) -> DestinationSnapshot:
        """A later read can restore visibility, never ownership of an ambiguous start."""
        if self._pending or not self._available() or self.client.evidence != "fresh":
            raise PlaybackError("unverified_stream")
        self.uncertain = False
        snapshot = self.snapshot()
        self._emit("observe", "observed")
        return snapshot

    def _profile_exists(self, profile_id: str) -> bool:
        return profile_id not in self.client.unavailable_profiles and any(
            profile.id == profile_id for profile in PROFILES.values()
        )

    async def active_profile(self) -> str | None:
        profile = self.client.profile_id
        if not self._available() or not profile or not self._profile_exists(profile):
            return None
        return profile

    async def switch_profile(
        self, profile_id: str, expected: DestinationSnapshot
    ) -> None:
        injected = await self.world.faults.apply(self.alias, "profile", also="plex")
        self._check(expected)
        if (
            injected.blocked
            or not self._profile_exists(profile_id)
            or profile_id in self.client.blocked_profiles
        ):
            self._emit("profile", "blocked")
            raise PlaybackError("profile_blocked")
        visible = self._visible.get()
        if not visible or visible[0] != profile_id or self._title_key(*visible) is None:
            raise PlaybackError("item_unavailable")
        if self.check_profile:
            self.check_profile(profile_id)
        self.client.profile_id = profile_id
        self.world.changed(self.alias)
        self._emit("profile", "applied")
        after = await self.world.faults.apply(
            self.alias, "profile", OBSERVED, also="plex"
        )
        if after.dropped:
            self._emit("profile", "lost")
            await self._missing_reply()
        if after.blocked:
            raise PlaybackError("profile_blocked")

    async def single_item_supported(self) -> bool:
        return (
            self._available() and self.client.single_item and not self.client.breached
        )

    def _title_key(self, profile_id: str, media_key: str) -> str | None:
        if (
            not self._profile_exists(profile_id)
            or media_key in self.client.denied_items
        ):
            return None
        library = self.sessions.library
        try:
            title = library.title(media_key)
        except KeyError:
            for series in library.page("2", 0):
                for season in series.seasons or ():
                    if any(
                        episode.rating_key == media_key for episode in season.episodes
                    ):
                        return series.rating_key
        else:
            if title.kind == "film" and profile_id != PROFILES["restricted"].id:
                return title.rating_key
        return None

    async def visible(self, profile_id: str, media_key: str) -> bool:
        injected = await self.world.faults.apply(
            self.alias, "visibility", ALL, also="plex"
        )
        visible = (
            not injected.blocked
            and self._available()
            and self._title_key(profile_id, media_key) is not None
        )
        self._visible.set((profile_id, media_key) if visible else None)
        self._emit("visibility", "observed" if visible else "blocked")
        return visible

    async def _missing_reply(self) -> None:
        # The enclosing application deadline owns cancellation. There is no
        # server response to deliver and no device command to retry.
        async with self.world.clock.park(f"{self.alias}-plex-reply"):
            await asyncio.Future[None]()

    async def start(self, request: StreamRequest) -> None:
        self._emit("start", "attempt")
        try:
            before = await self.world.faults.apply(self.alias, "start", also="plex")
            if before.dropped:
                self._emit("start", "lost")
                await self._missing_reply()
            if before.blocked:
                if before.disconnect:
                    self.invalidate()
                raise PlaybackError("command_rejected")
            if self.client.start_ms:
                await self.world.clock.sleep(self.client.start_ms / 1000)
            self._check(request.expected)
            if request.destination_id != self.destination_id or request.card_id is None:
                raise PlaybackError("invalid_request")
            if self.client.reply == "rejected":
                raise PlaybackError("command_rejected")
            profile = await self.active_profile()
            if profile is None or profile != request.profile_id:
                raise PlaybackError("profile_mismatch")
            item = request.selection
            title_key = self._title_key(profile, item.media_key)
            if title_key is None or self.resolve(request.card_id) != title_key:
                raise PlaybackError("item_unavailable")
            if item.media_key != title_key and (
                item.episode_budget is None or not await self.single_item_supported()
            ):
                raise PlaybackError("unbounded_queue")
        except PlaybackError:
            self._emit("start", "rejected")
            raise
        self._emit("start", "accepted")
        try:
            stream = self.sessions.start(
                self.alias,
                request.expected.revision,
                profile,
                title_key,
                item.media_key,
                item.offset_ms,
            )
        except PlaybackError:
            self._emit("playing", "failed")
            raise
        self._matched = None
        pending = _Pending(
            request.request_id,
            request.card_id,
            stream,
            self.sessions.revision(self.alias),
        )
        self._pending = pending
        try:
            after = await self.world.faults.apply(
                self.alias, "start", "after", also="plex"
            )
            if self.client.reply == "lost" or after.dropped:
                self._emit("start", "lost")
                await self._missing_reply()
            if after.blocked:
                raise PlaybackError("unverified_stream")
        except BaseException:
            self._ambiguous(pending)
            raise

    def _evidence(self, pending: _Pending, injected: Effects) -> StreamEvidence:
        actual = self.sessions.current(self.alias)
        revision = self.sessions.revision(self.alias)
        if (
            self._pending is not pending
            or not self._available()
            or actual is None
            or actual.status != "playing"
            or actual.id != pending.stream.id
            or revision != pending.revision
            or self.client.profile_id != actual.profile_id
            or self._title_key(actual.profile_id, actual.media_key) != actual.title_key
            or self.resolve(pending.card_id) != actual.title_key
        ):
            raise PlaybackError("unverified_stream")
        observation = self._snapshot(revision, actual)
        destination = self.destination_id
        session = observation.session
        assert session
        mode = "stale" if injected.stale else injected.conflict or self.client.evidence
        match mode:
            case "wrong_player":
                destination = "unrelated-player"
            case "wrong_profile":
                other = "701" if session.profile_id != "701" else "702"
                observation = replace(
                    observation, session=replace(session, profile_id=other)
                )
            case "wrong_item":
                other = "42" if session.media_key != "42" else "43"
                observation = replace(
                    observation, session=replace(session, media_key=other)
                )
            case "stale":
                observation = replace(observation, revision=revision - 1)
        return StreamEvidence(destination, observation)

    async def observe_start(self, request_id: str) -> StreamEvidence:
        pending = self._pending
        if not pending or pending.request_id != request_id:
            raise PlaybackError("unmatched_request")
        try:
            if self.client.observation_ms:
                await self.world.clock.sleep(self.client.observation_ms / 1000)
            start = await self.world.faults.apply(
                self.alias, "start", "observation", also="plex"
            )
            observation = await self.world.faults.apply(
                self.alias, "observe", ALL, also="plex"
            )
            if (
                self.client.evidence == "missing"
                or start.dropped
                or observation.dropped
            ):
                self._emit("observe", "lost")
                await self._missing_reply()
            for effect in (start, observation):
                if (
                    effect.failed
                    or effect.disconnect
                    or effect.corrupt
                    or effect.conflict == "wrong_input"
                ):
                    self._emit("observe", "failed")
                    raise PlaybackError("unverified_stream")
            evidence = self._evidence(pending, start if start.blocked else observation)
            if start.duplicate or observation.duplicate:
                self._emit("observe", "ignored")
            self.last_observation = evidence
            snapshot = evidence.snapshot
            session = snapshot.session
            if (
                evidence.destination_id != self.destination_id
                or snapshot.revision != pending.revision
                or not session
                or session.id != pending.stream.id
                or session.media_key != pending.stream.media_key
                or session.profile_id != pending.stream.profile_id
                or session.status != "playing"
            ):
                self._emit("observe", "mismatch")
                return evidence
            self._matched = replace(
                snapshot, session=replace(session, card_id=pending.card_id)
            )
            self._pending = None
            self._emit("observe", "observed")
            return StreamEvidence(evidence.destination_id, self._matched)
        finally:
            self._ambiguous(pending)

    def control(
        self,
        expected: DestinationSnapshot,
        action: Literal["pause", "resume", "restart"],
    ) -> None:
        self._check(expected)
        if (
            not expected.session
            or not expected.session.card_id
            or self.client.profile_id != expected.session.profile_id
            or not self._profile_exists(expected.session.profile_id)
            or self.resolve(expected.session.card_id)
            != self._title_key(expected.session.profile_id, expected.session.media_key)
        ):
            raise PlaybackError("session_mismatch")
        self.sessions.control(self.alias, expected.revision, action)
        self._matched = DestinationSnapshot(
            self.sessions.revision(self.alias),
            replace(
                expected.session, status="paused" if action == "pause" else "playing"
            ),
        )

    def ended(
        self, transition: Transition
    ) -> tuple[DestinationSnapshot, DestinationSnapshot]:
        if transition.destination != self.alias:
            raise PlaybackError("destination_changed")
        prior = self._snapshot(transition.revision - 1, transition.prior)
        if self._matched == prior:
            self._matched = None
        return prior, self.snapshot()

    def autoplay_possible(self, transition: Transition) -> bool:
        return (
            transition.destination == self.alias
            and transition.reason == "completed"
            and self.sessions.current(self.alias) is None
            and self.sessions.revision(self.alias) == transition.revision
            and self.client.single_item
            and self._matched is not None
            and self._matched
            == self._snapshot(transition.revision - 1, transition.prior)
            and transition.prior.title_key != transition.prior.media_key
        )

    def inject_autoplay(self, transition: Transition, media_key: str) -> None:
        """An external breach after a purported guarantee, never an app command."""
        if not self.autoplay_possible(transition):
            raise PlaybackError("invalid_autoplay")
        prior = transition.prior
        self.sessions.start(
            self.alias,
            transition.revision,
            prior.profile_id,
            prior.title_key,
            media_key,
            0,
        )
        self.client.breached = True
        self._matched = None
        self._emit("autoplay", "failed")
        self.on_loss()
