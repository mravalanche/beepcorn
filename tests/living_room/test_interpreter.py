# SPDX-License-Identifier: AGPL-3.0-only

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from test_host import isolated  # noqa: F401
from test_plex_transport import ATLAS

from dev.living_room import RoomConfig
from dev.living_room.clock import Clock
from dev.living_room.host import Room, create_host
from dev.living_room.interpreter import Interpreter, ReplayError
from dev.living_room.scenario import Scenario, parse_scenario
from dev.living_room.trace import Evidence, Frame, Trace
from dev.living_room.world import Actor, Gap, World

pytestmark = pytest.mark.anyio
PRESETS = Path(__file__).parents[2] / "dev/living_room/presets"


def scenario(*steps: dict, fixture: str = "family@1") -> Scenario:
    return parse_scenario(
        json.dumps(
            {
                "name": "test-scene",
                "version": 1,
                "fixture": fixture,
                "seed": 27,
                "steps": [{"at_ms": 0} | step for step in steps],
            }
        )
    )


@asynccontextmanager
async def running(path: Path, script: Scenario) -> AsyncIterator[Interpreter]:
    fixture = "family" if script.fixture == "family@1" else "clean"
    room = Room(RoomConfig(path, fixture=fixture, seed=script.seed), ATLAS)
    host = create_host(room)
    async with host.router.lifespan_context(host):
        interpreter = Interpreter(room, script)
        try:
            yield interpreter
        finally:
            await interpreter.close()
    assert not room.world.clock.task_names and not room.peer.entities_connected


ATTEMPTS = {
    "film-night": 1,
    "changing-cards": 1,
    "shared-tv": 2,
    "slow-wake": 1,
    "lost-plex-reply": 1,
    "parent-remote": 1,
    "held-reconnect": 1,
    "interrupted-write": 0,
    "episode-evening": 2,
    "overnight": 1,
    "interrupted-off": 1,
    "wrong-profile": 1,
    "two-rooms": 2,
}


def test_all_reviewed_presets_are_available() -> None:
    assert {file.stem for file in PRESETS.glob("*.json")} == ATTEMPTS.keys()


@pytest.mark.parametrize(("name", "attempts"), ATTEMPTS.items())
async def test_preset_replay_and_single_step_agree(
    tmp_path: Path, name: str, attempts: int
) -> None:
    script = parse_scenario((PRESETS / f"{name}.json").read_bytes())
    async with running(tmp_path / "first", script) as first:
        trace = await first.run()
        assert first.index == len(script.steps)
        assert not first.world.faults.active
        assert not await first.step()
        assert trace.events[0].sequence == 1 and trace.events[0].at_ms == 0
        starts = [
            e for e in trace.events if e.action == "start" and e.outcome == "attempt"
        ]
        assert len(starts) == attempts and all(event.parent for event in starts)
        encoded = trace.model_dump_json()
        house = first.house
        assert house.password and house.password.get_secret_value() not in encoded
        assert all(value not in encoded for value in house.readers.values())
        assert not any(
            prop.content and prop.content in encoded
            for prop in first.room.readers.props.values()
        )
    async with running(tmp_path / "second", script) as second:
        while await second.step():
            assert len(second.trace.steps) == second.index
        assert trace.diff(second.trace) is None
        if not any(step.op == "group" for step in script.steps):
            assert trace == second.trace


async def test_early_wait_and_grouped_commands_leave_one_room_blocked(
    tmp_path: Path,
) -> None:
    script = scenario(
        {
            "op": "fault",
            "target": "shield",
            "on": "wake_player",
            "effect": "barrier",
            "barrier": "hold",
        },
        {
            "op": "group",
            "actions": [
                {
                    "barrier": "other",
                    "action": {"op": "present", "reader": "den", "card": "series"},
                },
                {
                    "barrier": "first",
                    "action": {"op": "present", "reader": "desk", "card": "film"},
                },
            ],
            "release": ["first", "other"],
        },
        {"op": "expect", "metric": "lounge.start_attempts", "equals": 0},
        {"op": "expect", "metric": "study.verified_profile", "equals": "alex"},
        {"op": "release", "barrier": "hold"},
        {
            "op": "wait",
            "metric": "lounge.position_ms",
            "equals": 1234,
            "deadline_ms": 2000,
        },
        {
            "at_ms": 2000,
            "op": "expect",
            "metric": "alex.series-1-3.position_ms",
            "equals": 332000,
        },
        {
            "at_ms": 2000,
            "op": "forbid",
            "target": "lounge",
            "action": "start",
            "since_ms": 1,
        },
    )
    async with running(tmp_path, script) as runner:
        trace = await runner.run()
        assert trace.steps[5].at_ms == 1234 and trace.steps[-1].at_ms == 2000
        assert [e.target for e in trace.events if e.action == "present"] == [
            "desk",
            "den",
        ]
        assert [e.target for e in trace.events if e.action == "playing"] == [
            "study",
            "lounge",
        ]


async def test_authenticated_intents_pairing_expiry_and_restart(tmp_path: Path) -> None:
    script = scenario(
        {"op": "claim", "mode": "password"},
        {"op": "connect_ha"},
        {"op": "connect_plex"},
        {"op": "refresh"},
        {"op": "save_reader", "reader": "desk", "role": "programming"},
        {"op": "create_card", "title": "film", "card": "favourite"},
        {"op": "pair", "reader": "desk", "method": "writer", "cards": ["favourite"]},
        {
            "op": "wait",
            "metric": "desk.pairing",
            "equals": "expired",
            "deadline_ms": 300001,
        },
        {
            "op": "pair",
            "at_ms": 300001,
            "reader": "desk",
            "method": "writer",
            "cards": ["favourite"],
        },
        {"op": "present", "at_ms": 300001, "reader": "desk", "card": "spare"},
        {"op": "expect", "at_ms": 300501, "metric": "spare.written", "equals": True},
        {"op": "expect", "at_ms": 300501, "metric": "spare.bound", "equals": False},
        {"op": "expect", "at_ms": 301001, "metric": "spare.bound", "equals": True},
        {"op": "restart_app", "at_ms": 301001},
        {"op": "expect", "at_ms": 301001, "metric": "spare.bound", "equals": True},
        {"op": "expect", "at_ms": 301001, "metric": "desk.card", "equals": "spare"},
        fixture="clean@1",
    )
    async with running(tmp_path, script) as runner:
        trace = await runner.run()
        assert trace.steps[7].at_ms == 300000
        assert runner.room.peer.tag_subscriptions == 2


@pytest.mark.parametrize(
    "step, message",
    [
        (
            {"op": "expect", "metric": "study.starts", "equals": 2},
            "expected 2, observed 0",
        ),
        (
            {
                "op": "wait",
                "metric": "desk.connected",
                "equals": False,
                "deadline_ms": 55,
            },
            "observed True",
        ),
        (
            {"op": "count", "action": "start", "target": "study", "equals": 1},
            "observed 0",
        ),
        (
            {"op": "fault", "on": "observe", "target": "study", "effect": "fail"},
            "Unconsumed",
        ),
        ({"op": "lift", "reader": "den"}, "lift failed"),
    ],
)
async def test_safe_divergence_and_cleanup(
    tmp_path: Path, step: dict, message: str
) -> None:
    async with running(tmp_path, scenario(step, fixture="clean@1")) as runner:
        with pytest.raises(ReplayError, match=message) as error:
            await runner.run()
        assert error.value.step == 1 and error.value.seed == 27
        assert (
            error.value.command
            == "./scripts/living-room run --stdin --seed 27 < beepcorn-scenario.json"
        )
        assert not runner.world.faults.active
        assert not runner.trace.steps


@pytest.mark.parametrize("source", ["preset", "custom", "collision", "fixture"])
def test_reproduction_uses_complete_scenario(source: str) -> None:
    script = parse_scenario((PRESETS / "film-night.json").read_bytes())
    update: dict = {"seed": 41}
    if source == "custom":
        update["name"] = "recorded-film"
    elif source == "collision":
        update["steps"] = script.steps[:-1]
    elif source == "fixture":
        update["fixture"] = "clean@1"
    script = script.model_copy(update=update)
    command = "./scripts/living-room run "
    command += "film-night" if source == "preset" else "--stdin"
    command += " --seed 41"
    redirect = "" if source == "preset" else " < beepcorn-scenario.json"
    assert ReplayError(script, 1, "Failure").command == command + redirect
    trace = Trace.capture(script, (), ())
    delta = trace.diff(trace.model_copy(update={"seed": 42}))
    assert delta and delta.command == command + " --repeat 2" + redirect


def test_independent_order_and_causal_diff_ignore_ring_truncation() -> None:
    def capture(order: tuple[str, str], *, changed: bool = False) -> Trace:
        world = World(
            Clock(now_ms=500),
            [Actor(alias=key, kind="tv") for key in order],
            capacity=1,
        )
        world.emit("tv", "study", "power", "applied")
        evidence = Evidence(world)
        for key in order:
            admitted = world.emit("tv", key, "power", "attempt")
            with world.chain(admitted.sequence, request=admitted.sequence):
                world.emit(
                    "tv",
                    key,
                    "power",
                    "failed" if changed and key == "study" else "applied",
                )
        with pytest.raises(Gap):
            world.since(evidence.base)
        evidence.check()
        evidence.close()
        assert len(evidence.events) == 4 and evidence.events[1].parent == 1
        return Trace(
            name="two-rooms",
            fixture="family@1",
            seed=27,
            steps=(
                Frame(step=1, op="group", at_ms=0, cursor=4, changes=(), measured=None),
            ),
            events=tuple(evidence.events),
        )

    first = capture(("study", "lounge"))
    assert first.diff(capture(("lounge", "study"))) is None
    delta = first.diff(capture(("lounge", "study"), changed=True))
    assert (
        delta
        and delta.step == 1
        and "failed" in delta.actual
        and "applied" in delta.expected
    )


def test_limit_is_strict_even_with_one_event_ring(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("dev.living_room.trace.MAX_EVENTS", 2)
    world = World(Clock(), [Actor(alias="clock", kind="clock")], capacity=1)
    evidence = Evidence(world)
    for _ in range(2):
        world.emit("clock", "clock", "step", "applied")
    evidence.check()
    world.emit("clock", "clock", "step", "applied")
    with pytest.raises(OverflowError):
        evidence.check()
    assert len(evidence.events) == 2
    evidence.close()
