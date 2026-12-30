# SPDX-License-Identifier: AGPL-3.0-only

import random
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Protocol

from beepcorn.android_tv import AndroidTV, prepare_tv
from beepcorn.media_selector import (
    MediaProgress,
    PlaybackSelection,
    select_episode,
    select_film,
)
from beepcorn.playback_policy import PlaybackPolicy
from beepcorn.plex_playback import (
    PlaybackError,
    PlexPlayer,
    StreamRequest,
    start_verified,
)
from beepcorn.scan_dispatcher import (
    DestinationSnapshot,
    ObservedSession,
    PlaybackIntent,
)
from beepcorn.timing import REAL_TIME, Timing


class SeriesExhausted(PlaybackError): ...


class Destination(Protocol):
    @property
    def tv(self) -> AndroidTV: ...
    @property
    def player(self) -> PlexPlayer: ...
    async def snapshot(self) -> DestinationSnapshot: ...
    async def progress(self, intent: PlaybackIntent) -> tuple[MediaProgress, ...]:
        """Resolve the saved card on its server for the requested user only."""
        ...

    async def control(self, intent: PlaybackIntent) -> None:
        """Apply pause/resume/restart only if the expected stream is still current."""
        ...


@dataclass(frozen=True, slots=True)
class PlaybackResult:
    session: ObservedSession
    revision: int
    woke_tv: bool
    selection: PlaybackSelection | None


async def _check(destination: Destination, intent: PlaybackIntent):
    if not intent.expected.available or await destination.snapshot() != intent.expected:
        raise PlaybackError("destination_changed")


async def play(
    destination: Destination,
    intent: PlaybackIntent,
    request_id: str,
    policy: PlaybackPolicy,
    *,
    timing: Timing = REAL_TIME,
    after_key: str | None = None,
    choose: Callable[[tuple[str, ...]], str] = random.choice,
) -> PlaybackResult:
    """Called inside the dispatcher lock. Never retry ambiguous commands."""
    async with timing.timeout(50):
        await _check(destination, intent)
        current = intent.expected.session
        if intent.action in ("pause", "resume", "restart", "next_episode"):
            if (
                not current
                or current.profile_id != intent.profile_id
                or current.card_id != intent.card.id
            ):
                raise PlaybackError("session_mismatch")
            if intent.action != "next_episode":
                await destination.control(intent)
                after = await destination.snapshot()
                expected = replace(
                    current, status="paused" if intent.action == "pause" else "playing"
                )
                if (
                    not after.available
                    or after.revision <= intent.expected.revision
                    or after.session != expected
                ):
                    raise PlaybackError("unverified_control")
                return PlaybackResult(expected, after.revision, False, None)

        items = await destination.progress(intent)
        if intent.card.kind == "film":
            if len(items) != 1:
                raise PlaybackError("item_unavailable")
            selection = select_film(items[0], policy, intent.card.overrides)
        else:
            if intent.action == "next_episode" and current:
                after_key = current.media_key
            if after_key is not None:
                keys = [item.media_key for item in items]
                if after_key not in keys:
                    raise PlaybackError("session_mismatch")
                items = items[keys.index(after_key) + 1 :]
            selection = select_episode(
                items, policy, intent.card.overrides, choose=choose
            )
            if selection is None:
                raise SeriesExhausted("series_exhausted")
            if (
                selection.episode_budget is None
                or intent.episode_budget is None
                or not 0 < intent.episode_budget <= selection.episode_budget
            ):
                raise PlaybackError("invalid_budget")
            selection = replace(selection, episode_budget=intent.episode_budget)
        await _check(destination, intent)
        woke = await prepare_tv(
            destination.tv,
            before_command=lambda: _check(destination, intent),
            clock=timing.monotonic,
            sleep=timing.sleep,
            timeout_scope=timing.timeout,
        )
        await _check(destination, intent)
        request = StreamRequest(
            request_id,
            intent.destination_id,
            intent.profile_id,
            selection,
            intent.expected,
            card_id=intent.card.id,
        )
        snapshot = await start_verified(
            destination.player, request, timeout_scope=timing.timeout
        )
        assert snapshot.session
        return PlaybackResult(snapshot.session, snapshot.revision, woke, selection)
