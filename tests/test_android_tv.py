# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
from dataclasses import replace

import pytest

from beepcorn.android_tv import Command, TVState, prepare_tv

READY = TVState(True, True, True, True, True)


class TV:
    def __init__(self, *states: TVState):
        self.states = list(states)
        self.commands: list[Command] = []
        self.now = 0.0

    async def observe(self):
        return self.states.pop(0) if len(self.states) > 1 else self.states[0]

    async def send(self, command: Command):
        self.commands.append(command)

    async def sleep(self, seconds: float):
        self.now += seconds

    def run(self, timeout: float = 1):
        return asyncio.run(
            prepare_tv(self, clock=lambda: self.now, sleep=self.sleep, timeout=timeout)
        )


def test_cold_start_waits_for_each_transition():
    cold = TVState(False, False, False, False, False)
    tv = TV(
        cold,
        cold,
        replace(cold, player_on=True),
        TVState(True, True, False, False, False),
        replace(READY, plex_open=False, ready=False),
        replace(READY, ready=False),
        READY,
    )
    assert tv.run()
    assert tv.commands == ["wake_player", "wake_tv", "select_input", "launch_plex"]
    assert tv.now == 0.5


@pytest.mark.parametrize(
    ("initial", "commands"),
    [
        (READY, []),
        (replace(READY, input_selected=False), ["select_input"]),
        (replace(READY, player_on=False, tv_on=False), ["wake_player"]),
        (replace(READY, ready=False), []),
    ],
)
def test_skip_unneeded_commands_and_do_not_claim_automatic_wake(initial, commands):
    tv = TV(initial, READY)
    assert not tv.run()
    assert tv.commands == commands


def test_shared_deadline_no_retry_or_late_launch():
    off = replace(READY, tv_on=False)
    tv = TV(
        off,
        off,
        replace(READY, input_selected=False),
        replace(READY, input_selected=False),
        READY,
    )
    with pytest.raises(TimeoutError):
        tv.run(0.4)
    assert tv.now == 0.4
    assert tv.commands == ["wake_tv", "select_input"]


@pytest.mark.parametrize("timeout", [0, -1, float("inf"), float("nan")])
def test_bad_deadline(timeout):
    with pytest.raises(ValueError):
        TV(READY).run(timeout)


def test_disconnect_stops_sequence():
    class Disconnected(TV):
        async def send(self, command: Command):
            raise ConnectionError

    with pytest.raises(ConnectionError):
        Disconnected(replace(READY, player_on=False)).run()
