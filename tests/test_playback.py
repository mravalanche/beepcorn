# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
from dataclasses import replace

import pytest

from beepcorn.android_tv import Command, TVState
from beepcorn.media_selector import MediaProgress, PlaybackSelection
from beepcorn.playback import play
from beepcorn.playback_policy import PlaybackPolicy
from beepcorn.plex_playback import PlaybackError, StreamEvidence, StreamRequest
from beepcorn.scan_dispatcher import (
    DestinationSnapshot,
    ObservedSession,
    PlaybackIntent,
    ScanCard,
)

IDLE = DestinationSnapshot(0)
INTENT = PlaybackIntent(
    "start", "reader", "screen", "child", ScanCard(1, "series"), IDLE, 1
)


class Screen:
    def __init__(self):
        self.state = IDLE
        self.commands: list[str] = []
        self.profile = "owner"
        self.items: tuple[MediaProgress, ...] = (
            MediaProgress("one", 300),
            MediaProgress("two"),
        )
        self.wrong = False
        self.timeout = False
        self.ready = False

    @property
    def player(self):
        return self

    @property
    def tv(self):
        return self

    async def snapshot(self):
        return self.state

    async def progress(self, intent: PlaybackIntent):
        assert intent.profile_id == "child"
        return self.items

    async def control(self, intent: PlaybackIntent):
        self.commands.append(intent.action)
        assert self.state.session
        self.state = DestinationSnapshot(
            self.state.revision + 1,
            replace(
                self.state.session,
                status="paused" if intent.action == "pause" else "playing",
            ),
        )

    async def observe(self):
        if self.timeout:
            raise TimeoutError
        return TVState(
            self.ready or "wake_player" in self.commands,
            self.ready or "wake_tv" in self.commands,
            self.ready or "select_input" in self.commands,
            self.ready,
            self.ready,
        )

    async def send(self, command: Command):
        self.commands.append(command)
        if command == "launch_plex":
            self.ready = True

    async def single_item_supported(self):
        return True

    async def active_profile(self):
        return self.profile

    async def switch_profile(self, profile_id: str, expected: DestinationSnapshot):
        self.commands.append("switch")
        self.profile = profile_id

    async def visible(self, profile_id: str, media_key: str):
        return True

    async def start(self, request: StreamRequest):
        self.commands.append(request.selection.media_key)
        session = ObservedSession(
            "id",
            "owner" if self.wrong else self.profile,
            request.selection.media_key,
            "playing",
            1,
            request.selection.episode_budget,
        )
        self.state = DestinationSnapshot(self.state.revision + 1, session)

    async def observe_start(self, request_id: str):
        return StreamEvidence("screen", self.state)


def run(screen: Screen, intent: PlaybackIntent = INTENT):
    return asyncio.run(play(screen, intent, "id", PlaybackPolicy()))


def test_sleep_to_verified_episode():
    screen = Screen()
    result = run(screen)
    assert screen.commands == [
        "wake_player",
        "wake_tv",
        "select_input",
        "launch_plex",
        "switch",
        "one",
    ]
    assert result.selection == PlaybackSelection("one", 300, 1)
    assert result.session == screen.state.session
    assert result.woke_tv


def test_awake_film():
    screen = Screen()
    screen.ready = True
    screen.items = screen.items[:1]
    result = run(screen, replace(INTENT, card=ScanCard(1, "film"), episode_budget=None))
    assert result.selection == PlaybackSelection("one", 0)
    assert not result.woke_tv


def test_wrong_user_never_replayed():
    screen = Screen()
    screen.wrong = True
    with pytest.raises(PlaybackError, match="unverified"):
        run(screen)
    with pytest.raises(PlaybackError, match="changed"):
        run(screen)
    assert screen.commands.count("one") == 1


def test_timeout_then_fresh_request():
    screen = Screen()
    screen.timeout = True
    with pytest.raises(TimeoutError):
        run(screen)
    assert not screen.commands
    screen.timeout = False
    assert run(screen).session.profile_id == "child"


def test_intervention_during_wake():
    class Busy(Screen):
        async def send(self, command: Command):
            await super().send(command)
            self.state = DestinationSnapshot(1)

    screen = Busy()
    with pytest.raises(PlaybackError, match="changed"):
        run(screen)
    assert screen.commands == ["wake_player"]


def test_same_card_actions_do_not_reset_budget():
    screen = Screen()
    run(screen)
    for action in ("pause", "resume", "restart"):
        result = run(
            screen,
            replace(INTENT, action=action, expected=screen.state, episode_budget=None),
        )
        assert result.session.remaining_episodes == 1
    assert (
        run(
            screen, replace(INTENT, action="next_episode", expected=screen.state)
        ).session.media_key
        == "two"
    )
    assert screen.commands[-4:] == ["pause", "resume", "restart", "two"]


@pytest.mark.parametrize("budget", [0, None, 2])
def test_cannot_increase_limit_or_escape_it(budget):
    with pytest.raises(PlaybackError, match="budget"):
        run(Screen(), replace(INTENT, episode_budget=budget))
