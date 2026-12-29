# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
from dataclasses import replace

import pytest

from beepcorn.media_selector import PlaybackSelection
from beepcorn.plex_playback import (
    PlaybackError,
    StreamEvidence,
    StreamRequest,
    start_verified,
)
from beepcorn.scan_dispatcher import DestinationSnapshot, ObservedSession

REQUEST = StreamRequest(
    "request", "player", "child", PlaybackSelection("film", 200), DestinationSnapshot(5)
)
SESSION = ObservedSession("stream", "child", "film", "playing")
SNAPSHOT = DestinationSnapshot(6, SESSION)


class Player:
    def __init__(self, evidence: StreamEvidence | None = None):
        self.evidence = evidence or StreamEvidence("player", SNAPSHOT)
        self.starts: list[StreamRequest] = []

    async def start(self, request: StreamRequest):
        self.starts.append(request)

    async def observe_start(self, request_id: str):
        assert request_id == self.starts[-1].request_id
        return self.evidence


def test_awake_player_requires_fresh_evidence():
    player = Player()
    assert asyncio.run(start_verified(player, REQUEST)) == SESSION
    assert player.starts == [REQUEST]


@pytest.mark.parametrize(
    "snapshot",
    [
        replace(SNAPSHOT, revision=5),
        replace(SNAPSHOT, available=False),
        DestinationSnapshot(6),
        DestinationSnapshot(6, replace(SESSION, profile_id="owner")),
        DestinationSnapshot(6, replace(SESSION, media_key="other")),
        DestinationSnapshot(6, replace(SESSION, status="paused")),
        DestinationSnapshot(6, replace(SESSION, id="")),
    ],
)
def test_command_acknowledgement_is_insufficient(snapshot):
    player = Player(StreamEvidence("player", snapshot))
    with pytest.raises(PlaybackError, match="unverified"):
        asyncio.run(start_verified(player, REQUEST))
    assert player.starts == [REQUEST]


def test_wrong_player():
    with pytest.raises(PlaybackError):
        asyncio.run(start_verified(Player(StreamEvidence("other", SNAPSHOT)), REQUEST))


def test_disconnected_before_command():
    player = Player()
    with pytest.raises(PlaybackError):
        asyncio.run(
            start_verified(
                player,
                replace(REQUEST, expected=DestinationSnapshot(5, available=False)),
            )
        )
    assert not player.starts
