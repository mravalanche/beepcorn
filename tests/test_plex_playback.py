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

    profile: str | None = "child"
    blocked = False
    allowed = True
    switches = 0

    bounded = True

    async def single_item_supported(self):
        return self.bounded

    async def active_profile(self):
        return self.profile

    async def switch_profile(self, profile_id: str, expected: DestinationSnapshot):
        self.switches += 1
        if not self.blocked:
            self.profile = profile_id

    async def visible(self, profile_id: str, media_key: str):
        assert (profile_id, media_key) == ("child", "film")
        return self.allowed

    async def start(self, request: StreamRequest):
        self.starts.append(request)

    async def observe_start(self, request_id: str):
        assert request_id == self.starts[-1].request_id
        return self.evidence


def test_awake_player_requires_fresh_evidence():
    player = Player()
    assert asyncio.run(start_verified(player, REQUEST)) == SNAPSHOT
    assert player.starts == [REQUEST]


def test_rejects_another_card_for_the_same_media_and_profile():
    request = replace(REQUEST, card_id=1)
    snapshot = replace(SNAPSHOT, session=replace(SESSION, card_id=2))
    player = Player(StreamEvidence("player", snapshot))
    with pytest.raises(PlaybackError, match="unverified_stream"):
        asyncio.run(start_verified(player, request))
    assert player.starts == [request]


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


@pytest.mark.parametrize("initial", ["owner", "child"])
def test_select_once_and_leave_requested_profile_active(initial):
    player = Player()
    player.profile = initial
    session = asyncio.run(start_verified(player, REQUEST)).session
    assert session
    assert player.profile == session.profile_id == "child"
    assert player.switches == int(initial != "child")


@pytest.mark.parametrize(
    ("initial", "allowed", "reason"),
    [
        ("owner", True, "profile_mismatch"),
        (None, True, "profile_unknown"),
        ("owner", False, "item_unavailable"),
    ],
)
def test_fail_closed_before_playback(initial, allowed, reason):
    player = Player()
    player.profile = initial
    player.blocked = True
    player.allowed = allowed
    with pytest.raises(PlaybackError, match=reason):
        asyncio.run(start_verified(player, REQUEST))
    assert not player.starts
    assert player.switches == int(reason == "profile_mismatch")


@pytest.mark.parametrize(
    ("budget", "bounded"), [(0, True), (-1, True), (1, False), (2, False)]
)
def test_no_uncontrolled_autoplay(budget, bounded):
    player = Player()
    player.bounded = bounded
    with pytest.raises(PlaybackError, match="unbounded_queue"):
        asyncio.run(
            start_verified(
                player, replace(REQUEST, selection=PlaybackSelection("film", 0, budget))
            )
        )
    assert not player.starts
