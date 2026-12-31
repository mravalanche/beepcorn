# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
from dataclasses import dataclass
from typing import Protocol

from beepcorn.media_selector import PlaybackSelection
from beepcorn.scan_dispatcher import DestinationSnapshot
from beepcorn.timing import Deadline


class PlaybackError(Exception):
    """Only static, credential-free reasons may cross the adapter boundary."""


@dataclass(frozen=True, slots=True)
class StreamRequest:
    request_id: str
    destination_id: str
    profile_id: str
    selection: PlaybackSelection
    expected: DestinationSnapshot
    card_id: int | None = None


@dataclass(frozen=True, slots=True)
class StreamEvidence:
    destination_id: str
    snapshot: DestinationSnapshot


class PlexPlayer(Protocol):
    """Bound to a server and player. Reject stale state at command time."""

    async def single_item_supported(self) -> bool: ...
    async def active_profile(self) -> str | None: ...
    async def switch_profile(
        self, profile_id: str, expected: DestinationSnapshot
    ) -> None: ...
    async def visible(self, profile_id: str, media_key: str) -> bool: ...
    async def start(self, request: StreamRequest) -> None: ...
    async def observe_start(self, request_id: str) -> StreamEvidence:
        """Wait for a fresh server observation correlated to this request."""
        ...


async def start_verified(
    player: PlexPlayer,
    request: StreamRequest,
    *,
    timeout_scope: Deadline = asyncio.timeout,
) -> DestinationSnapshot:
    if not request.expected.available or not all(
        value.strip()
        for value in (
            request.request_id,
            request.destination_id,
            request.profile_id,
            request.selection.media_key,
        )
    ):
        raise PlaybackError("invalid_request")
    async with timeout_scope(15):
        budget = request.selection.episode_budget
        if budget is not None and (
            type(budget) is not int
            or budget <= 0
            or not await player.single_item_supported()
        ):
            raise PlaybackError("unbounded_queue")
        if not await player.visible(request.profile_id, request.selection.media_key):
            raise PlaybackError("item_unavailable")
        active = await player.active_profile()
        if not active:
            raise PlaybackError("profile_unknown")
        if active != request.profile_id:
            await player.switch_profile(request.profile_id, request.expected)
            if await player.active_profile() != request.profile_id:
                raise PlaybackError("profile_mismatch")
        await player.start(request)
        evidence = await player.observe_start(request.request_id)
    snapshot = evidence.snapshot
    session = snapshot.session
    if (
        evidence.destination_id != request.destination_id
        or not snapshot.available
        or snapshot.revision <= request.expected.revision
        or session is None
        or not session.id.strip()
        or session.status != "playing"
        or session.profile_id != request.profile_id
        or session.media_key != request.selection.media_key
        or (
            request.card_id is not None
            and session.card_id not in (None, request.card_id)
        )
    ):
        raise PlaybackError("unverified_stream")
    return snapshot
