# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

from beepcorn.episode_queue import EpisodeQueue
from beepcorn.playback import PlaybackResult, SeriesExhausted
from beepcorn.plex_playback import PlaybackError
from beepcorn.scan_dispatcher import DestinationSnapshot, PlaybackIntent
from beepcorn.timing import Deadline


class EndPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    action: Literal["leave", "home", "off"] = "leave"
    delay_seconds: int = Field(default=0, strict=True, ge=0, le=86400)


class EndPort(Protocol):
    async def snapshot(self) -> DestinationSnapshot: ...
    async def end_action(
        self, action: Literal["home", "off"], expected: DestinationSnapshot
    ) -> None:
        """Recheck the idle revision atomically before acting."""
        ...


@dataclass(frozen=True, slots=True)
class Owned:
    intent: PlaybackIntent
    observed: DestinationSnapshot
    queue: EpisodeQueue | None
    woke_tv: bool
    policy: EndPolicy


class SessionOwner:
    """One per destination. Discard ownership on restart or uncertainty."""

    def __init__(self):
        self.current: Owned | None = None
        self._generation = 0
        self.pending: tuple[str, float] | None = None

    def cancel(self):
        self.pending = None
        self.current = None
        self._generation += 1

    def accept(
        self,
        intent: PlaybackIntent,
        result: PlaybackResult,
        observed: DestinationSnapshot,
        policy: EndPolicy,
    ):
        previous = self.current
        self.cancel()
        if observed != DestinationSnapshot(result.revision, result.session):
            raise PlaybackError("session_mismatch")
        if result.selection is None:
            if previous and previous.observed == intent.expected:
                self.current = replace(previous, observed=observed)
            return
        budget = result.selection.episode_budget
        queue = EpisodeQueue(budget).start() if budget is not None else None
        self.current = Owned(intent, observed, queue, result.woke_tv, policy)

    async def finish(
        self,
        port: EndPort,
        prior: DestinationSnapshot,
        idle: DestinationSnapshot,
        reason: Literal["completed", "stopped", "unknown"],
        advance: Callable[[PlaybackIntent, str], Awaitable[PlaybackResult]],
        *,
        lock: asyncio.Lock | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        monotonic: Callable[[], float] = time.monotonic,
        timeout_scope: Deadline = asyncio.timeout,
    ):
        async def observe() -> DestinationSnapshot:
            async with timeout_scope(5):
                return await port.snapshot()

        owned = self.current
        if not owned or owned.observed != prior or not prior.session:
            return
        self.cancel()
        generation = self._generation
        if reason != "completed" or idle != DestinationSnapshot(prior.revision + 1):
            return
        if await observe() != idle or self._generation != generation:
            return
        if owned.queue:
            queue = owned.queue.finish(reason)
            if not queue.closed:
                intent = replace(
                    owned.intent,
                    action="start",
                    expected=idle,
                    episode_budget=queue.remaining,
                )
                async with lock or asyncio.Lock():
                    if self._generation != generation:
                        return
                    try:
                        result = await advance(intent, prior.session.media_key)
                    except SeriesExhausted:
                        pass
                    else:
                        observed = await observe()
                        if self._generation == generation:
                            self.accept(
                                intent,
                                replace(
                                    result, woke_tv=owned.woke_tv or result.woke_tv
                                ),
                                observed,
                                owned.policy,
                            )
                        return
        action = owned.policy.action
        if action == "leave" or (action == "off" and not owned.woke_tv):
            return
        if owned.policy.delay_seconds:
            if self._generation != generation:
                return
            self.pending = (action, monotonic() + owned.policy.delay_seconds)
            try:
                await sleep(owned.policy.delay_seconds)
            finally:
                if self._generation == generation:
                    self.pending = None
        async with lock or asyncio.Lock():
            if await observe() == idle and self._generation == generation:
                async with timeout_scope(5):
                    await port.end_action(action, idle)
