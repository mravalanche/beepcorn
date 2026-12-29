# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
from dataclasses import dataclass
from typing import Protocol

from beepcorn.media_selector import PlaybackSelection
from beepcorn.scan_dispatcher import DestinationSnapshot, ObservedSession


class PlaybackError(Exception):
    """Only static, credential-free reasons may cross the adapter boundary."""


@dataclass(frozen=True, slots=True)
class StreamRequest:
    request_id: str
    destination_id: str
    profile_id: str
    selection: PlaybackSelection
    expected: DestinationSnapshot


@dataclass(frozen=True, slots=True)
class StreamEvidence:
    destination_id: str
    snapshot: DestinationSnapshot


class PlexPlayer(Protocol):
    """Bound to a server and player. Reject stale state at command time."""

    async def start(self, request: StreamRequest) -> None: ...
    async def observe_start(self, request_id: str) -> StreamEvidence:
        """Wait for a fresh server observation correlated to this request."""
        ...


async def start_verified(player: PlexPlayer, request: StreamRequest) -> ObservedSession:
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
    async with asyncio.timeout(15):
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
    ):
        raise PlaybackError("unverified_stream")
    return session
