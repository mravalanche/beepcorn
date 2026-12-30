# SPDX-License-Identifier: AGPL-3.0-only

import json
from pathlib import Path
from typing import get_args

import pytest

from dev.living_room.ha_peer import READERS, ROOMS
from dev.living_room.library import PROFILES, Library
from dev.living_room.readers import CAPABILITIES, PROPS
from dev.living_room.scenario import (
    MAX_BYTES,
    MAX_MS,
    MAX_STEPS,
    Defaults,
    Episode,
    Expect,
    Fault,
    Film,
    Group,
    Profile,
    Prop,
    Reader,
    Room,
    Scenario,
    ScenarioError,
    Series,
    parse_scenario,
)

ROOT = Path(__file__).parents[2]
BASE = {"name": "clock-test", "fixture": "family@1", "seed": 27, "version": 1}
PRESENT = {"at_ms": 0, "op": "present", "reader": "desk", "card": "film"}
BARRIER = {
    "at_ms": 0,
    "op": "fault",
    "target": "lounge",
    "on": "start",
    "effect": "barrier",
    "barrier": "hold",
}
GROUP: dict = {
    "op": "group",
    "at_ms": 0,
    "actions": [
        {
            "barrier": "first",
            "action": {"op": "present", "reader": "desk", "card": "film"},
        },
        {
            "barrier": "second",
            "action": {"op": "play", "reader": "hall", "card": "series"},
        },
    ],
    "release": ["second", "first"],
}


def script(*steps: dict, **options: object) -> str:
    return json.dumps(BASE | options | {"steps": steps})


def test_checked_in_schema_and_documented_example() -> None:
    schema = ROOT / "dev/living_room/scenario-v1.schema.json"
    assert json.loads(schema.read_text()) == Scenario.model_json_schema()
    plan = (ROOT / "docs/development/virtual-living-room.md").read_text()
    example = (
        plan.split("## 9. Scenario format", 1)[1]
        .split("```json\n", 1)[1]
        .split("```", 1)[0]
    )
    scenario = parse_scenario(example)
    assert scenario.name == "slow-wake" and scenario.seed == 27
    rule = scenario.steps[0]
    assert (
        isinstance(rule, Fault)
        and rule.phase == "before"
        and rule.ms == 3000
        and rule.required
    )
    final = scenario.steps[-1]
    assert isinstance(final, Expect) and final.equals == 1
    assert parse_scenario(scenario.model_dump_json().encode()) == scenario


def test_alias_contract_matches_versioned_actors() -> None:
    assert set(get_args(Reader)) == set(READERS) == set(CAPABILITIES)
    assert set(get_args(Prop)) == set(PROPS)
    assert set(get_args(Room)) == set(ROOMS)
    assert set(get_args(Profile)) == set(PROFILES)
    library = Library()
    for alias in get_args(Film):
        assert library.by_alias(alias).kind == "film"
    series = library.page("2", 0)
    assert {item.alias for item in series} == set(get_args(Series))
    assert {
        f"{item.alias}-{season.number}-{episode.number}"
        for item in series
        for season in item.seasons or ()
        for episode in season.episodes
    } == set(get_args(Episode))


def test_setup_intents_and_ordered_batch_round_trip_without_tokens() -> None:
    steps = [
        {"op": "claim", "mode": "password"},
        {"op": "connect_ha"},
        {"op": "connect_plex"},
        {"op": "refresh"},
        {"op": "create_card", "title": "film", "card": "first"},
        {"op": "create_card", "title": "series", "card": "second"},
        {"op": "save_poster", "card": "first"},
        {"op": "save_reader", "role": "programming", "reader": "desk"},
        {
            "op": "pair",
            "reader": "desk",
            "method": "writer",
            "cards": ["second", "first"],
        },
        {"op": "present", "reader": "desk", "card": "blank"},
        {"op": "confirm_pairing", "reader": "desk"},
        {"op": "retry_pairing", "reader": "desk"},
        {"op": "cancel_pairing", "reader": "desk"},
        {"op": "phone", "reader": "phone", "card": "spare"},
        {"op": "save_destination", "room": "lounge"},
        {
            "op": "save_reader",
            "reader": "desk",
            "room": "lounge",
            "role": "both",
            "profile": "alex",
        },
        {
            "op": "defaults",
            "preferences": {
                "policy": {"episode_limit": 2},
                "end": {"action": "off", "delay_seconds": 120},
            },
        },
        {"op": "overrides", "card": "second", "overrides": {"film_start": "resume"}},
        {"op": "play", "card": "second", "reader": "desk"},
        {"op": "approve_switch", "card": "second", "reader": "desk"},
        {"op": "delete_card", "card": "second"},
        {"op": "restart_app"},
    ]
    raw = script(
        *[step | {"at_ms": i * 1000} for i, step in enumerate(steps)], fixture="clean@1"
    )
    scenario = parse_scenario(raw)
    assert len(scenario.steps) == len(steps)
    defaults = next(step for step in scenario.steps if isinstance(step, Defaults))
    with pytest.raises(ValueError):
        defaults.preferences.feedback = False
    assert parse_scenario(scenario.model_dump_json()) == scenario


def test_concurrency_barriers_timing_and_bounded_evidence() -> None:
    scenario = parse_scenario(
        script(
            BARRIER,
            GROUP,
            {"at_ms": 200, "op": "disconnect", "target": "ha"},
            {"at_ms": 210, "op": "release", "barrier": "hold"},
            {"at_ms": 300, "op": "connect", "target": "ha"},
            {
                "at_ms": 350,
                "op": "wait",
                "metric": "ha.connected",
                "equals": True,
                "deadline_ms": 4000,
            },
            {
                "at_ms": 4000,
                "op": "forbid",
                "target": "desk",
                "action": "cue",
                "outcome": "success",
                "since_ms": 200,
            },
            {
                "at_ms": 4000,
                "op": "count",
                "target": "ha",
                "source": "ha",
                "action": "subscribe",
                "equals": 2,
            },
            {"at_ms": 4000, "op": "expect", "metric": "lounge.owned", "equals": False},
            {
                "at_ms": 4000,
                "op": "expect",
                "metric": "alex.series-1-3.position_ms",
                "equals": 330000,
            },
            {"at_ms": 4000, "op": "expect", "metric": "film.written", "equals": True},
            {
                "at_ms": 4000,
                "op": "expect",
                "metric": "desk.pairing",
                "equals": "expired",
            },
            {
                "at_ms": 4000,
                "op": "inventory",
                "item": "series-1-3",
                "change": "remove",
            },
            {"at_ms": 4000, "op": "profile", "room": "study", "profile": "sam"},
            {
                "at_ms": 4000,
                "op": "manual_start",
                "room": "study",
                "profile": "sam",
                "item": "boat",
            },
            {"at_ms": 4000, "op": "seek", "room": "study", "position_ms": 5200000},
            {
                "at_ms": 4000,
                "op": "television",
                "room": "lounge",
                "control": "input",
                "value": "HDMI 2",
            },
            {"at_ms": 4000, "op": "advance", "ms": MAX_MS - 4000},
        )
    )
    grouped = scenario.steps[1]
    assert isinstance(grouped, Group) and grouped.release == ("second", "first")


@pytest.mark.parametrize(
    "fault",
    [
        {"effect": "drop", "phase": "after"},
        {"effect": "delay", "ms": 15000},
        {"effect": "duplicate", "hits": 3},
        {"effect": "fail", "expires_ms": 100},
        {"effect": "reorder", "ms": 100},
        {"effect": "disconnect", "occurrence": 2},
        {"effect": "stale", "phase": "observation"},
        {"effect": "corrupt", "target": "desk", "on": "write"},
        {"effect": "conflict", "phase": "observation", "conflict": "wrong_profile"},
    ],
)
def test_fault_parameters(fault: dict) -> None:
    rule = {"op": "fault", "at_ms": 0, "target": "lounge", "on": "observe"} | fault
    parsed = parse_scenario(
        script(rule, {"at_ms": 10, "op": "clear", "target": rule["target"]})
    )
    assert parsed.steps[0].model_dump(exclude_unset=True) == rule


@pytest.mark.parametrize(
    "step",
    [
        {"op": "present", "reader": "lounge", "card": "film"},
        {"op": "present", "reader": "desk", "card": "alex"},
        {"op": "play", "reader": "desk", "card": "missing"},
        {"op": "claim", "mode": "password", "password": "canary"},
        {"op": "connect_plex", "token": "canary"},
        {"op": "connect_ha", "url": "https://canary.example.test"},
        {"op": "create_card", "title": "film", "card": "../canary"},
        {
            "op": "pair",
            "method": "phone",
            "reader": "phone",
            "cards": ["series", "series"],
        },
        {
            "op": "save_reader",
            "reader": "desk",
            "role": "programming",
            "profile": "sam",
        },
        {"op": "profile", "room": "study", "profile": "owner"},
        {
            "op": "manual_start",
            "room": "lounge",
            "profile": "alex",
            "item": "series-1-2",
        },
        {"op": "television", "room": "study", "control": "power", "value": "plex"},
        {"op": "inventory", "item": "series-2-1", "change": "rename"},
        {"op": "restart_app", "at_ms": True},
        {"op": "advance", "ms": 1.5},
        {"op": "advance", "ms": 0},
        {"op": "advance", "ms": MAX_MS, "at_ms": 1},
        {"op": "defaults", "preferences": {"policy": {"episode_limit": 0}}},
        {"op": "defaults", "preferences": {"feedback": "true"}},
        {
            "op": "defaults",
            "preferences": {"end": {"action": "off", "delay_seconds": 86401}},
        },
        {"op": "fault", "target": "shield", "on": "read", "effect": "drop"},
        {"op": "fault", "target": "ha", "on": "state", "effect": "delay"},
        {"op": "fault", "target": "ha", "on": "state", "effect": "fail", "ms": 1000},
        {"op": "fault", "target": "plex", "on": "start", "effect": "fail", "hits": 0},
        {
            "op": "fault",
            "target": "plex",
            "on": "start",
            "effect": "fail",
            "expires_ms": 0,
        },
        {"op": "fault", "target": "plex", "on": "start", "effect": "conflict"},
        {"op": "release", "barrier": "unbound"},
        {"op": "forbid", "action": "start", "target": "lounge", "equals": 1},
        {"op": "count", "target": "desk", "action": "cue", "since_ms": 1},
        {"op": "expect", "metric": "ha.subscriptions", "equals": True},
        {"op": "expect", "metric": "alex.__class__", "equals": "canary"},
        {"op": "expect", "metric": "alex.series-1-2.position_ms", "equals": 1},
        {"op": "expect", "metric": "lounge.verified_profile", "equals": "canary"},
        {"op": "wait", "metric": "ha.connected", "equals": True, "deadline_ms": 0},
        {"op": "wait", "metric": "ha.connected", "equals": True},
        {"op": "eval", "expression": "canary"},
        GROUP | {"release": ["first", "first"]},
        GROUP | {"actions": [*GROUP["actions"]] * 9},
    ],
)
def test_reject_invalid_or_untrusted_step_without_reflection(step: dict) -> None:
    with pytest.raises(ScenarioError) as caught:
        parse_scenario(script({"at_ms": 0} | step))
    assert "canary" not in str(caught.value)


def test_reject_backwards_overlaps_and_unresolvable_barriers() -> None:
    release = {"op": "release", "barrier": "hold", "at_ms": 2}
    for steps in (
        [PRESENT | {"at_ms": 1}, PRESENT],
        [{"op": "advance", "at_ms": 0, "ms": 1}, PRESENT],
        [BARRIER, BARRIER, release],
        [BARRIER],
        [
            BARRIER,
            {
                "op": "wait",
                "at_ms": 0,
                "metric": "ha.connected",
                "equals": True,
                "deadline_ms": 1,
            },
            release,
        ],
        [BARRIER, release, release],
        [{"op": "delete_card", "card": "series", "at_ms": 0}, GROUP],
    ):
        with pytest.raises(ScenarioError):
            parse_scenario(script(*steps))


def test_wire_limits_and_redaction() -> None:
    valid = script(PRESENT)
    assert parse_scenario(valid.ljust(MAX_BYTES)).version == 1
    assert len(parse_scenario(script(*[PRESENT] * MAX_STEPS)).steps) == MAX_STEPS
    for invalid in (
        script(PRESENT, seed=-1),
        script(PRESENT, seed=2**32),
        script(PRESENT, name="canary/../../file"),
        script(PRESENT, fixture="family@2"),
        script(),
        script(*[PRESENT] * (MAX_STEPS + 1)),
        script(*[PRESENT] * (MAX_STEPS - 1), GROUP),
        valid.ljust(MAX_BYTES + 1),
        "é" * (MAX_BYTES // 2 + 1),
        b"\xff",
        b"{}",
        b"{",
        "[" * 20 + "]" * 20,
        "[" * 2000 + "]" * 2000,
        valid.replace('"op":', '"op":"canary","op":'),
        valid.replace('"version":', '"version":1,"version":'),
    ):
        with pytest.raises(ScenarioError) as caught:
            parse_scenario(invalid)
        assert "canary" not in str(caught.value)
    for version in (True, 1.0, 2, "1"):
        with pytest.raises(ScenarioError, match="Unsupported scenario version"):
            parse_scenario(script(PRESENT, version=version))
