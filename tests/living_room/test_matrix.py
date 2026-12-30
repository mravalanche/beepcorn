# SPDX-License-Identifier: AGPL-3.0-only
"""R1–R3. Audit effects and observations independently through the actual pipeline."""

from pathlib import Path

import pytest
from sqlalchemy import select
from test_host import isolated  # noqa: F401
from test_household import home
from test_interpreter import running, scenario

from beepcorn.cards import bindings
from dev.living_room import scenario as s
from dev.living_room.devices import operate
from dev.living_room.ha_peer import PRESENCE
from dev.living_room.host import Room
from dev.living_room.projection import project
from dev.living_room.world import Event

pytestmark = pytest.mark.anyio


def fault(room: Room, target: str, on: str, effect: str, **args: object) -> None:
    room.world.faults.arm(
        s.Fault.model_validate(
            {
                "at_ms": 0,
                "op": "fault",
                "target": target,
                "on": on,
                "effect": effect,
            }
            | args
        )
    )


def trace(room: Room) -> tuple[Event, ...]:
    return room.world.since(room.ready_sequence)


def starts(room: Room, alias: str = "lounge") -> list[str]:
    return [
        event.outcome
        for event in trace(room)
        if event.source == "plex" and event.target == alias and event.action == "start"
    ]


def effects(room: Room, alias: str = "lounge") -> int:
    return sum(
        event.target == alias
        and event.action == "playing"
        and event.outcome == "applied"
        for event in trace(room)
    )


def bound(room: Room) -> dict[str, int]:
    assert room.app
    with room.app.state.database.connect() as db:
        return {row.tag_id: row.card_id for row in db.execute(select(bindings))}


def expect(at: int, metric: str, value: object) -> dict:
    return {"at_ms": at, "op": "expect", "metric": metric, "equals": value}


@pytest.mark.parametrize(
    ("injection", "accepted", "verified"),
    [
        ({"effect": "drop", "phase": "before"}, False, False),
        ({"effect": "drop", "phase": "after"}, True, False),
        ({"effect": "delay", "ms": 14999}, True, True),
        ({"effect": "delay", "ms": 15000}, True, False),
        ({"effect": "delay", "ms": 15001}, True, False),
        ({"effect": "stale"}, True, False),
        ({"effect": "conflict", "conflict": "wrong_profile"}, True, False),
        ({"effect": "conflict", "conflict": "wrong_item"}, True, False),
        ({"effect": "conflict", "conflict": "wrong_player"}, True, False),
    ],
    ids=[
        "before",
        "accepted",
        "fresh",
        "deadline",
        "late",
        "stale",
        "profile",
        "item",
        "player",
    ],
)
@pytest.mark.parametrize("extra_grant", [False, True], ids=["default", "two-and-off"])
async def test_r1_start_evidence(
    tmp_path: Path, injection: dict, accepted: bool, verified: bool, extra_grant: bool
) -> None:
    # Only fresh evidence can earn the second episode or the final power-off.
    continuation = extra_grant and verified
    configuration = (
        [
            {
                "op": "defaults",
                "preferences": {
                    "policy": {"episode_limit": 2},
                    "end": {"action": "off", "delay_seconds": 10},
                },
            }
        ]
        if extra_grant
        else []
    )
    script = scenario(
        *configuration,
        {"op": "fault", "target": "lounge", "on": "start", "phase": "observation"}
        | injection,
        {"op": "present", "reader": "desk", "card": "series"},
        expect(0, "lounge.starts", int(accepted)),
        expect(14998, "lounge.owned", False),
        expect(14998, "desk.success_cues", 0),
        expect(15000, "lounge.owned", verified),
        expect(15000, "lounge.verified_profile", "alex" if verified else None),
        expect(15000, "desk.failure_cues", int(not verified)),
        expect(15000, "desk.success_cues", int(verified)),
        {"at_ms": 15001, "op": "report", "reader": "desk"},
        expect(50001, "alex.series-1-3.position_ms", 380001 if accepted else 330000),
        expect(50001, "sam.series-1-3.position_ms", 0),
        expect(50001, "account.series-1-3.position_ms", 0),
        expect(900000, "lounge.status", "playing" if continuation else "idle"),
        expect(900000, "lounge.start_attempts", 1 + int(continuation)),
        expect(900000, "lounge.starts", int(accepted) + int(continuation)),
        {"at_ms": 900000, "op": "forbid", "action": "off", "target": "lounge"},
        expect(2100000, "lounge.status", "idle"),
        expect(2100000, "lounge.starts", int(accepted) + int(continuation)),
        expect(2100000, "lounge.start_attempts", 1 + int(continuation)),
        expect(2100000, "alex.series-2-1.watched", continuation),
        expect(2100000, "lounge.power", not continuation),
    )
    async with running(tmp_path, script) as runner:
        room = runner.room
        while runner.index < 9 + len(configuration):
            await runner.step()
        scene = project(room).rooms[0]
        if accepted:
            assert (
                scene.stream
                and scene.stream.profile == "Alex"
                and scene.stream.item == "series-1-3"
            )
            assert scene.stream.source == ("beepcorn" if verified else "unknown")
        if injection.get("conflict") == "wrong_profile":
            assert (
                scene.observed_profile == "sam"
                and "observed_profile" in scene.discrepancies
            )
        if injection.get("conflict") == "wrong_item":
            assert scene.observed_item == "film" and "item" in scene.discrepancies
        if injection.get("conflict") == "wrong_player":
            assert "player" in scene.discrepancies
        recorded = await runner.run()
        terminals = [
            e
            for e in recorded.events
            if e.source == "app" and e.action == "scan" and e.outcome != "ignored"
        ]
        assert len(terminals) == 1
        if injection["effect"] in ("drop", "delay"):
            assert terminals[0].at_ms == (14999 if verified else 15000)
            assert terminals[0].outcome == ("success" if verified else "timeout")
        else:
            assert terminals[0].outcome == "mismatch"
        assert sum(
            e.action == "start" and e.outcome == "accepted" for e in recorded.events
        ) == int(accepted) + int(continuation)
        assert [
            (e.at_ms, e.outcome)
            for e in recorded.events
            if e.source == "tv" and e.action == "off"
        ] == ([(2080000, "attempt"), (2080000, "applied")] if continuation else [])


@pytest.mark.parametrize(
    "failure", ["offline", "pin", "restricted", "vanished", "intervention"]
)
async def test_r1_no_fallback_or_late_write(tmp_path: Path, failure: str) -> None:
    async with home(tmp_path) as (house, _):
        room = house.room
        clock = room.world.clock
        if failure == "restricted":
            await house.execute(
                s.Configure(
                    at_ms=0,
                    op="save_reader",
                    reader="desk",
                    role="both",
                    room="lounge",
                    profile="restricted",
                )
            )
        elif failure == "pin":
            room.clients["lounge"].blocked_profiles.add("701")
        elif failure == "offline":
            await operate(room, s.Connection(op="disconnect", target="plex"))
        else:
            fault(room, "lounge", "start", "delay", ms=1000)
        baseline = {
            profile: room.sessions.progress(profile, "42")
            for profile in ("700", "701", "702", "703")
        }
        await room.ingress.present("desk", "film")
        await clock.advance(999)
        if failure == "vanished":
            room.plex.library.set_available("42", False)
        elif failure == "intervention":
            room.lifecycle.profile("lounge", "702")
        await clock.advance(50001)
        if failure == "vanished":
            room.plex.library.set_available("42", True)
        elif failure == "offline":
            await operate(room, s.Connection(op="connect", target="plex"))
        await room.ingress.report("desk")
        await clock.advance(50001)
        room.world.faults.verify()
        assert starts(room) == (
            ["attempt", "rejected"] if failure in ("vanished", "intervention") else []
        )
        assert not effects(room) and not project(room).rooms[0].verified
        assert not any(cue.cue == "success" for cue in room.ingress.cues)
        assert any(cue.cue == "failure" for cue in room.ingress.cues)
        assert all(
            room.sessions.progress(profile, "42") == prior
            for profile, prior in baseline.items()
        )


@pytest.mark.parametrize(
    "failure", ["failed", "corrupt", "late", "disconnect", "entity", "readback"]
)
async def test_r2_interrupted_replacement_keeps_saved_binding(
    tmp_path: Path, failure: str
) -> None:
    async with home(tmp_path) as (house, _):
        room = house.room
        clock = room.world.clock
        saved = bound(room)
        assert len(saved) == 2
        old = room.readers.props["film"]
        await house.execute(
            s.CreateCard(at_ms=0, op="create_card", card="other", title="boat")
        )
        await house.execute(
            s.Pair(at_ms=0, op="pair", reader="desk", method="writer", cards=("other",))
        )
        await room.ingress.present("desk", "film")
        await clock.settle()
        assert await house.pairing("desk") == "confirm"
        if failure == "failed":
            fault(room, "desk", "write", "fail")
        elif failure == "corrupt":
            fault(room, "desk", "write", "corrupt")
        elif failure == "late":
            fault(room, "desk", "readback", "delay", ms=2000)
        elif failure == "readback":
            fault(room, "desk", "readback", "drop")
        await house.execute(
            s.ReaderIntent(at_ms=0, op="confirm_pairing", reader="desk")
        )
        await clock.advance(500)
        assert (room.readers.props["film"] != old) == (failure != "failed")
        if failure == "disconnect":
            await room.peer.disconnect()
        elif failure == "entity":
            await room.peer.update({PRESENCE["desk"]: None})
            await room.peer.update({PRESENCE["desk"]: "on"})
        elif failure == "late":
            await clock.advance(501)
            await room.ingress.lift("desk")
            assert await house.pairing("desk") == "mismatch"
            await house.execute(
                s.ReaderIntent(at_ms=0, op="cancel_pairing", reader="desk")
            )
        await clock.advance(3000)
        if failure in ("disconnect", "entity"):
            assert await house.pairing("desk") == "disconnected"
            await room.ingress.report("desk")
        if failure == "disconnect":
            assert room.peer.entity_subscriptions == room.peer.tag_subscriptions == 2
        if failure == "late":
            assert any(
                e.action == "readback" and e.outcome == "stale" for e in trace(room)
            )
        if failure == "corrupt":
            assert await house.pairing("desk") == "mismatch"
        await clock.advance(300001)
        room.world.faults.verify()
        assert bound(room) == saved
        assert not effects(room) and not starts(room)
        assert not any(
            e.action == "binding" and e.outcome == "success" for e in trace(room)
        )
        assert not room.ingress.cues
        assert project(room).cards[0].binding == (
            "verified" if failure == "failed" else "unpaired"
        )


@pytest.mark.parametrize(
    "failure",
    [
        "duplicate-scan",
        "stale-scan",
        "reorder-scan",
        "duplicate-removed",
        "stale-removed",
        "reorder-removed",
        "old-snapshot",
        "sensor",
    ],
)
async def test_r2_missing_or_stale_presence_revokes_confirmation(
    tmp_path: Path, failure: str
) -> None:
    async with home(tmp_path) as (house, _):
        room = house.room
        clock = room.world.clock
        ingress = room.ingress
        prior = room.lifecycle.manual_start("lounge", "702", "42", "42")
        await ingress.present("desk", "series")
        await clock.settle()
        assert project(room).rooms[0].pending[0].action == "confirm"
        opened = room.peer.connections
        if failure == "old-snapshot":
            await ingress.lift("desk")
            fault(room, "ha", "snapshot", "delay", ms=1000)
            await room.peer.disconnect()
            await clock.advance(500)
            assert not room.bus.ready
            # The old empty snapshot must not rearm a now occupied slot.
            await ingress.present("desk", "series")
        elif failure == "sensor":
            await room.peer.update({PRESENCE["desk"]: None})
            await room.peer.update({PRESENCE["desk"]: "on"})
        else:
            effect, on = failure.split("-")
            command = ingress.report if on == "scan" else ingress.lift
            if effect == "reorder":
                fault(room, "desk", on, effect, ms=500)
                late = clock.spawn(command("desk"), name="delayed")
                await clock.advance(1)
                assert not late.done()
                if on == "scan":
                    await ingress.lift("desk")
                else:
                    await ingress.present("desk", "series")
            else:
                fault(room, "desk", on, effect)
                await command("desk")
        await clock.advance(3000)
        assert room.bus.ready and not project(room).rooms[0].pending
        attempts = {"sensor": 1, "old-snapshot": 3}.get(failure, 2)
        assert room.peer.tag_subscriptions == room.peer.entity_subscriptions == attempts
        assert room.peer.entities_connected and room.peer.connections - opened == 2 * (
            attempts - 1
        )
        if room.readers.slots["desk"].card:
            await ingress.report("desk")
            await clock.settle()
            assert not project(room).rooms[0].pending
            await ingress.lift("desk")
        await ingress.present("desk", "series")
        await clock.settle()
        assert project(room).rooms[0].pending[0].action == "confirm"
        assert not starts(room)
        assert effects(room) == 1
        current = room.sessions.current("lounge")
        assert current and current.id == prior.id
        await ingress.rescan("desk")
        await clock.advance(50001)
        room.world.faults.verify()
        assert starts(room) == ["attempt", "accepted"] and effects(room) == 2
        assert project(room).rooms[0].verified


@pytest.mark.parametrize("phase", ["before", "after"])
async def test_r2_lost_feedback_never_replays_playback(
    tmp_path: Path, phase: str
) -> None:
    async with home(tmp_path) as (house, _):
        room = house.room
        clock = room.world.clock
        fault(room, "desk", "cue", "drop", phase=phase, occurrence=2)
        await room.ingress.present("desk", "series")
        await clock.advance(1999)
        assert project(room).rooms[0].verified
        assert not any(cue.outcome == "failed" for cue in room.ingress.cues)
        await clock.advance(1)
        assert [
            (cue.cue, cue.outcome) for cue in room.ingress.cues if cue.cue == "success"
        ] == (
            [("success", "attempt")]
            + ([("success", "delivered")] if phase == "after" else [])
            + [("success", "failed")]
        )
        await room.ingress.report("desk")
        await clock.advance(900000)
        room.world.faults.verify()
        assert starts(room) == ["attempt", "accepted"] and effects(room) == 1
        assert room.sessions.current("lounge") is None


_PREPARE = ["wake_player", "wake_tv", "select_input", "launch_plex"]


@pytest.mark.parametrize(
    ("failure", "expected", "applied"),
    [
        ("slow", 4, 4),
        ("shared-deadline", 2, 1),
        ("past-deadline", 2, 1),
        ("failed", 1, 0),
        ("input", 3, 2),
        ("not-ready", 4, 4),
        ("network", 1, 0),
        ("conflict", 3, 3),
        ("unavailable", 0, 0),
    ],
)
async def test_r3_one_preparation_deadline_and_independent_study(
    tmp_path: Path, failure: str, expected: int, applied: int
) -> None:
    async with home(tmp_path) as (house, _):
        room = house.room
        tv = room.televisions["lounge"]
        clock = room.world.clock
        delays = {"slow": 14999, "shared-deadline": 15000, "past-deadline": 15001}
        if failure in delays:
            fault(room, "shield", "wake_player", "delay", ms=15000)
            fault(
                room,
                "lounge",
                "wake_tv",
                "delay",
                ms=delays[failure],
            )
        elif failure == "failed":
            fault(room, "shield", "wake_player", "fail")
        elif failure == "input":
            tv.ignored.add("select_input")
        elif failure == "not-ready":
            tv.automatic_ready = False
        elif failure == "network":
            tv.delay_ms["wake_player"] = 500
        elif failure == "conflict":
            fault(
                room,
                "lounge",
                "select_input",
                "conflict",
                phase="observation",
                conflict="wrong_input",
            )
        elif failure == "unavailable":
            await tv.set_online("tv", False)
        start = clock.now_ms
        await room.ingress.present("desk", "series")
        await clock.advance(100)
        if failure == "network":
            await tv.manual("network", False)
        await room.ingress.present("den", "film")
        await clock.settle()
        assert effects(room, "study") == 1 and not effects(room)
        assert project(room).rooms[1].verified
        await clock.advance(29898)
        if failure in delays or failure in ("input", "not-ready"):
            assert not any(
                e.target == "desk" and e.action == "scan" and e.source == "app"
                for e in trace(room)
            )
        await clock.advance(1)
        assert effects(room) == int(failure == "slow")
        await clock.advance(1)
        if failure in ("shared-deadline", "past-deadline", "input", "not-ready"):
            assert any(
                e.target == "desk"
                and e.action == "scan"
                and e.outcome == "timeout"
                and e.at_ms == start + 30000
                for e in trace(room)
            )
        await clock.advance(50001)
        room.world.faults.verify()
        commands = [
            event
            for event in trace(room)
            if event.target in ("shield", "lounge")
            and event.source in ("tv", "shield")
            and event.action in _PREPARE
        ]
        assert [e.action for e in commands if e.outcome == "attempt"] == _PREPARE[
            :expected
        ]
        assert [e.action for e in commands if e.outcome == "applied"] == _PREPARE[
            :applied
        ]
        assert starts(room) == (["attempt", "accepted"] if failure == "slow" else [])
        assert starts(room, "study") == ["attempt", "accepted"]
        lounge, study = project(room).rooms
        assert study.verified and (lounge.verified == (failure == "slow"))
        assert not any(e.action in ("home", "off") for e in trace(room))
        assert (
            not any(
                cue.device == "desk" and cue.cue == "success"
                for cue in room.ingress.cues
            )
            or failure == "slow"
        )


@pytest.mark.parametrize("automatic", [True, False])
async def test_r3_only_explicit_tv_wake_qualifies_for_off(
    tmp_path: Path, automatic: bool
) -> None:
    async with home(tmp_path) as (house, _):
        room = house.room
        tv = room.televisions["lounge"]
        tv.automatic_wake = automatic
        await house.execute(
            s.Defaults(
                at_ms=0,
                op="defaults",
                preferences=s.RecordedPreferences.model_validate(
                    {"end": {"action": "off", "delay_seconds": 5}}
                ),
            )
        )
        await room.ingress.present("desk", "series")
        await room.world.clock.advance(874999)
        assert (
            effects(room) == 1 and tv.tv.power and not room.sessions.current("lounge")
        )
        await room.world.clock.advance(60001)
        assert tv.tv.power == automatic
        for command in ("wake_tv", "off"):
            assert [
                e.outcome
                for e in trace(room)
                if e.source == "tv"
                and e.action == command
                and e.outcome in ("attempt", "applied")
            ] == ([] if automatic else ["attempt", "applied"])


@pytest.mark.parametrize("delay", [49999, 50000, 50001])
async def test_r1_outer_play_deadline_includes_progress(
    tmp_path: Path, delay: int
) -> None:
    async with home(tmp_path) as (house, _):
        room = house.room
        clock = room.world.clock
        fault(room, "lounge", "progress", "delay", ms=delay)
        start = clock.now_ms
        await room.ingress.present("desk", "series")
        await clock.advance(49998)
        assert not starts(room)
        assert not any(e.source == "app" and e.action == "scan" for e in trace(room))
        await clock.advance(1)
        success = delay < 50000
        assert project(room).rooms[0].verified == success
        await clock.advance(2)
        assert [
            (e.at_ms - start, e.outcome)
            for e in trace(room)
            if e.source == "app" and e.action == "scan"
        ] == ([(49999, "success")] if success else [(50000, "timeout")])
        await room.ingress.report("desk")
        await clock.advance(900000)
        room.world.faults.verify()
        assert starts(room) == (["attempt", "accepted"] if success else [])
        assert effects(room) == int(success)
        assert room.sessions.progress("701", "50")[1].watched == success
        assert [
            e.action
            for e in trace(room)
            if e.source in ("shield", "tv") and e.outcome == "attempt"
        ] == (_PREPARE if success else [])


@pytest.mark.parametrize("delay", [4999, 5000, 5001])
async def test_r3_end_command_deadline_after_service_ack(
    tmp_path: Path, delay: int
) -> None:
    async with home(tmp_path) as (house, _):
        room = house.room
        clock = room.world.clock
        tv = room.televisions["lounge"]
        tv.delay_ms["off"] = delay
        await house.execute(
            s.Defaults(
                at_ms=0,
                op="defaults",
                preferences=s.RecordedPreferences.model_validate(
                    {"end": {"action": "off"}}
                ),
            )
        )
        await room.ingress.present("desk", "series")
        await clock.advance(870000)
        admitted = clock.now_ms
        assert not room.sessions.current("lounge")
        assert any(
            service.command == "off" and accepted
            for _, service, accepted in room.bus.calls
        )
        await clock.advance(4998)
        assert tv.tv.power
        await clock.advance(1)
        success = delay < 5000
        assert tv.tv.power != success
        await clock.advance(50002)
        assert tv.tv.power != success
        assert [
            (e.at_ms - admitted, e.outcome)
            for e in trace(room)
            if e.source == "tv" and e.action == "off"
        ] == [(0, "attempt")] + ([(4999, "applied")] if success else [])
        assert [
            e.at_ms - admitted
            for e in trace(room)
            if e.source == "app" and e.action == "end" and e.outcome == "failed"
        ] == ([] if success else [5000])
        assert not project(room).rooms[0].pending and effects(room) == 1
