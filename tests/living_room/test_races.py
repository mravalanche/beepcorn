# SPDX-License-Identifier: AGPL-3.0-only
"""R4–R6. Exercise the real household with deterministic competing commands."""

import random
from dataclasses import replace
from pathlib import Path
from typing import Literal

import pytest
from test_host import isolated  # noqa: F401
from test_household import home
from test_interpreter import running, scenario
from test_matrix import bound, effects, expect, fault, starts, trace

from dev.living_room import scenario as s
from dev.living_room.household import Household
from dev.living_room.projection import project

pytestmark = pytest.mark.anyio


async def defaults(house: Household, **preferences: object) -> None:
    await house.execute(
        s.Defaults(
            at_ms=0,
            op="defaults",
            preferences=s.RecordedPreferences.model_validate(preferences),
        )
    )


@pytest.mark.parametrize("first", ["desk", "hall"])
@pytest.mark.parametrize("competitor", ["present", "play"])
async def test_r4_two_requests_one_player(
    tmp_path: Path, first: str, competitor: str
) -> None:
    second = "hall" if first == "desk" else "desk"
    script = scenario(
        {
            "op": "fault",
            "target": "shield",
            "on": "wake_player",
            "effect": "barrier",
            "barrier": "wake",
        },
        {
            "op": "group",
            "actions": [
                {
                    "barrier": "desk",
                    "action": {"op": "present", "reader": "desk", "card": "series"},
                },
                {
                    "barrier": "hall",
                    "action": {"op": competitor, "reader": "hall", "card": "film"},
                },
            ],
            "release": [first, second],
        },
        expect(0, "lounge.start_attempts", 0),
        {"at_ms": 10, "op": "release", "barrier": "wake"},
        expect(10, "lounge.starts", 1),
        expect(10, "lounge.verified_profile", "alex" if first == "desk" else "sam"),
        expect(10, "lounge.item", "series-1-3" if first == "desk" else "film"),
        {"at_ms": 11, "op": "report", "reader": "desk"},
        expect(50001, "lounge.start_attempts", 1),
    )
    async with running(tmp_path, script) as runner:
        while runner.index < 7:
            await runner.step()
        (pending,) = project(runner.room).rooms[0].pending
        assert pending.action == "confirm" and pending.reader == second
        result = await runner.run()
        outcomes = [
            (e.target, e.outcome)
            for e in result.events
            if e.source == "app"
            and e.action in ("scan", "outcome")
            and e.outcome != "ignored"
        ]
        assert sorted(outcomes) == sorted([(first, "success"), (second, "confirm")])
        assert not project(runner.room).rooms[0].pending


@pytest.mark.parametrize("order", ["film", "series"])
async def test_r4_substitution_during_scan_is_not_a_second_tap(
    tmp_path: Path, order: str
) -> None:
    async with home(tmp_path) as (house, _):
        room = house.room
        clock = room.world.clock
        previous = room.lifecycle.manual_start("lounge", "702", "42", "42")
        fault(room, "desk", "scan", "barrier", barrier="read")
        late = clock.spawn(room.ingress.present("desk", order), name="late")
        await clock.settle()
        assert not late.done()
        other = "film" if order == "series" else "series"
        await room.ingress.present("desk", other, substitute=True)
        room.world.faults.release("read")
        await clock.advance(100)
        await late
        await room.ingress.present("desk", order, substitute=True)
        await room.ingress.report("desk")
        await clock.advance(1000)
        room.world.faults.verify()
        assert not starts(room) and not project(room).rooms[0].pending
        current = room.sessions.current("lounge")
        assert current and current.id == previous.id


@pytest.mark.parametrize("edit", ["reader", "binding", "defaults"])
async def test_r4_committed_edits_fence_a_queued_scan(
    tmp_path: Path, edit: str
) -> None:
    async with home(tmp_path) as (house, _):
        room = house.room
        clock = room.world.clock
        assert room.app
        lock = room.app.state.playback.dispatcher.lock(house.destinations["lounge"])
        saved = bound(room)
        async with lock:
            await room.ingress.present("desk", "series")
            await clock.settle()
            assert "scan-desk" in clock.task_names and not starts(room)
            if edit == "defaults":
                # A tap admitted for one episode cannot inherit a larger grant.
                await defaults(house, policy={"episode_limit": 3})
            elif edit == "reader":
                await house.execute(
                    s.Configure(
                        at_ms=0,
                        op="save_reader",
                        reader="desk",
                        role="both",
                        room="lounge",
                        profile="sam",
                    )
                )
            else:
                # Move the sticker to another writer and reassign it while
                # both the original card and the reader configuration survive.
                await room.ingress.lift("desk")
                await house.execute(
                    s.Pair(
                        at_ms=0,
                        op="pair",
                        reader="hall",
                        method="writer",
                        cards=("film",),
                    )
                )
                await room.ingress.present("hall", "series")
                await clock.settle()
                assert await house.pairing("hall") == "confirm"
                await house.execute(
                    s.ReaderIntent(at_ms=0, op="confirm_pairing", reader="hall")
                )
                await clock.advance(2000)
                assert await house.pairing("hall") == "complete"
                assert bound(room) != saved and set(bound(room).values()) == {
                    house.cards["film"]
                }
        await clock.advance(50001)
        assert not starts(room) and not effects(room)
        assert any(
            e.action == "scan" and e.outcome in ("mismatch", "unavailable")
            for e in trace(room)
        )
        assert not project(room).rooms[0].pending


@pytest.mark.parametrize("disconnect_first", [True, False])
async def test_r4_disconnect_during_accepted_reply(
    tmp_path: Path, disconnect_first: bool
) -> None:
    async with home(tmp_path) as (house, _):
        room = house.room
        clock = room.world.clock
        fault(room, "lounge", "start", "barrier", phase="after", barrier="reply")
        await room.ingress.present("desk", "series")
        await clock.settle()
        assert effects(room) == 1 and not project(room).rooms[0].verified
        if disconnect_first:
            await room.ingress.connect("desk", False)
        room.world.faults.release("reply")
        await clock.settle()
        assert project(room).rooms[0].verified != disconnect_first
        if not disconnect_first:
            await room.ingress.connect("desk", False)
        await room.ingress.connect("desk", True)
        await room.ingress.report("desk")
        await clock.advance(50001)
        room.world.faults.verify()
        assert not project(room).rooms[0].verified
        assert starts(room) == ["attempt", "accepted"] and effects(room) == 1
        assert sum(
            c.cue == "success" and c.outcome == "delivered" for c in room.ingress.cues
        ) == int(not disconnect_first)


@pytest.mark.parametrize("window", [1, 5, 300])
@pytest.mark.parametrize("offset", [-1, 0, 1])
async def test_r4_web_confirmation_deadline(
    tmp_path: Path, window: int, offset: int
) -> None:
    async with home(tmp_path) as (house, _):
        room = house.room
        clock = room.world.clock
        if window != 5:
            await defaults(house, confirmation_seconds=window)
        prior = room.lifecycle.manual_start("lounge", "702", "42", "42")
        play = s.WebPlay(op="play", reader="desk", card="series")
        assert await house.execute(play) == "confirm"
        (pending,) = project(room).rooms[0].pending
        assert pending.deadline_ms == clock.now_ms + window * 1000
        await clock.advance(window * 1000 + offset)
        assert bool(project(room).rooms[0].pending) == (offset < 0)
        outcome = await house.execute(
            s.WebPlay(op="approve_switch", reader="desk", card="series")
        )
        assert outcome == ("submitted" if offset < 0 else "unavailable")
        assert starts(room).count("attempt") == int(offset < 0)
        current = room.sessions.current("lounge")
        assert current and (current.id == prior.id) == (offset >= 0)


@pytest.mark.parametrize("offset", [-1, 0, 1])
async def test_r4_each_verified_step_renews_the_lease(
    tmp_path: Path, offset: int
) -> None:
    async with home(tmp_path) as (house, _):
        room = house.room
        clock = room.world.clock
        await house.execute(
            s.Pair(
                at_ms=0,
                op="pair",
                reader="desk",
                method="writer",
                cards=("film", "series"),
            )
        )
        await clock.advance(298999)
        await room.ingress.present("desk", "blank")
        await clock.advance(1000)
        assert await house.pairing("desk") == "remove"
        saved = bound(room)
        assert len(saved) == 3
        await room.ingress.lift("desk")
        await clock.advance(299000 + offset)
        await room.ingress.present("desk", "spare")
        await clock.advance(1000)
        assert await house.pairing("desk") == ("complete" if offset < 0 else "expired")
        assert len(bound(room)) == len(saved) + int(offset < 0)
        assert saved.items() <= bound(room).items()
        await room.ingress.report("desk")
        await clock.advance(5000)
        assert not starts(room)


@pytest.mark.parametrize("limit", [0, -1])
def test_r5_invalid_budget_at_defaults_and_card_override(limit: int) -> None:
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="episode_limit"):
        s.RecordedPreferences.model_validate({"policy": {"episode_limit": limit}})
    with pytest.raises(ValidationError, match="episode_limit"):
        s.Overrides.model_validate(
            {
                "op": "overrides",
                "at_ms": 0,
                "card": "series",
                "overrides": {"episode_limit": limit},
            }
        )


@pytest.mark.parametrize("event", ["stop", "paused", "autoplay", "duplicate", "lost"])
async def test_r5_one_grant_per_verified_completion(tmp_path: Path, event: str) -> None:
    async with home(tmp_path) as (house, _):
        room = house.room
        clock = room.world.clock
        await defaults(
            house,
            policy={"episode_limit": 2},
            end={"action": "off", "delay_seconds": 10},
        )
        await room.ingress.present("desk", "series")
        await clock.advance(869999)
        assert project(room).rooms[0].remaining_episodes == 1
        if event == "duplicate":
            fault(room, "lounge", "end", "duplicate")
        elif event == "lost":
            await room.ingress.connect("desk", False)
        elif event == "autoplay":
            fault(room, "lounge", "autoplay", "fail")
        elif event == "paused":
            room.lifecycle.control("lounge", "pause")
            room.lifecycle.control("lounge", "resume")
        else:
            room.lifecycle.control("lounge", "stop")
        await clock.advance(1)
        scene = project(room).rooms[0]
        assert scene.verified == (event == "duplicate")
        assert scene.remaining_episodes == (0 if event == "duplicate" else None)
        if event == "autoplay":
            assert scene.breached and scene.stream and scene.stream.item == "series-2-1"
            room.lifecycle.control("lounge", "stop")
            await room.ingress.rescan("desk")
            await clock.settle()
            assert not room.sessions.current("lounge")
            port = room.registry.by_room("lounge")
            assert port and not await port.player.single_item_supported()
        await clock.advance(1210001)
        room.world.faults.verify()
        assert starts(room) == ["attempt", "accepted"] * (
            2 if event == "duplicate" else 1
        )
        assert effects(room) == (2 if event in ("duplicate", "autoplay") else 1)
        assert not room.sessions.current("lounge")
        assert sum(
            e.action == "off" and e.outcome == "attempt" for e in trace(room)
        ) == int(event == "duplicate")
        assert not room.sessions.progress("701", "50")[3].watched


@pytest.mark.parametrize("action", ["off", "home"])
@pytest.mark.parametrize("intervention", ["play", "input", "defaults"])
async def test_r5_intervention_after_end_command_admission(
    tmp_path: Path, action: Literal["off", "home"], intervention: str
) -> None:
    async with home(tmp_path) as (house, _):
        room = house.room
        clock = room.world.clock
        await defaults(house, end={"action": action, "delay_seconds": 3})
        await room.ingress.present("desk", "series")
        await clock.advance(870000)
        assert project(room).rooms[0].pending[0].action == action
        tv = room.televisions["lounge"]
        tv.delay_ms[action] = 500
        await clock.advance(3499)
        assert any(e.action == action and e.outcome == "attempt" for e in trace(room))
        if intervention == "play":
            room.lifecycle.manual_start("lounge", "702", "42", "42")
        elif intervention == "defaults":
            await defaults(house)
        else:
            await tv.manual("input", "HDMI 2")
        await clock.advance(10001)
        assert not any(
            e.action == action and e.outcome == "applied" for e in trace(room)
        )
        assert tv.tv.power and starts(room) == ["attempt", "accepted"]
        if intervention == "play":
            stream = room.sessions.current("lounge")
            assert (
                stream
                and stream.profile_id == "702"
                and stream.position(clock.now_ms) == 10001
            )
        elif intervention == "input":
            assert project(room).rooms[0].input == "HDMI 2"


@pytest.mark.parametrize("delay", [0, 1, 86400])
async def test_r5_end_deadline_with_a_cancelled_tie(tmp_path: Path, delay: int) -> None:
    async with home(tmp_path) as (house, _):
        room = house.room
        clock = room.world.clock
        await defaults(house, end={"action": "off", "delay_seconds": delay})
        due = 870000 + delay * 1000
        cancelled = clock.call_later(
            due, lambda: room.lifecycle.profile("lounge", "702")
        )
        await room.ingress.present("desk", "series")
        await clock.advance(due - 1)
        assert room.televisions["lounge"].tv.power
        assert not any(e.action == "off" for e in trace(room))
        cancelled.cancel()
        await clock.advance(1)
        assert not room.televisions["lounge"].tv.power
        await clock.advance(1)
        assert [
            e.at_ms for e in trace(room) if e.action == "off" and e.outcome == "applied"
        ] == [room.ready_ms + due]


@pytest.mark.parametrize("stage", ["playing", "confirm", "pair", "continuation", "off"])
async def test_r6_repeated_restart_never_recovers_authority(
    tmp_path: Path, stage: str
) -> None:
    async with home(tmp_path) as (house, _):
        room = house.room
        clock = room.world.clock
        saved = bound(room)
        await defaults(
            house,
            policy={"episode_limit": 1 if stage == "off" else 2},
            end={"action": "off", "delay_seconds": 30},
        )
        if stage == "confirm":
            room.lifecycle.manual_start("lounge", "702", "42", "42")
        if stage == "pair":
            await house.execute(
                s.Pair(
                    at_ms=0, op="pair", reader="desk", method="writer", cards=("film",)
                )
            )
        if stage == "continuation":
            fault(room, "lounge", "start", "delay", ms=5000, occurrence=2)
        await room.ingress.present("desk", "spare" if stage == "pair" else "series")
        await clock.advance(501)
        if stage == "confirm":
            assert project(room).rooms[0].pending[0].action == "confirm"
        elif stage == "pair":
            assert await house.pairing("desk") == "verify"
            assert room.readers.props["spare"].content
        else:
            assert project(room).rooms[0].verified
            if stage in ("continuation", "off"):
                await clock.advance(870000)
                if stage == "off":
                    assert project(room).rooms[0].pending[0].action == "off"
                else:
                    assert starts(room) == ["attempt", "accepted", "attempt"]
        initial = room.sessions.current("lounge")
        attempts = starts(room)
        count = effects(room)
        initial_subscriptions = room.peer.tag_subscriptions
        for iteration in range(1, 4):
            await room.restart_app()
            await room.ingress.report("desk")
            await clock.advance(1001)
            assert room.bus.ready and room.peer.entities_connected
            assert (
                room.peer.entity_subscriptions
                == room.peer.tag_subscriptions
                == initial_subscriptions + iteration
            )
            assert clock.task_names == ("catalogue", "ha-bus")
            assert bound(room) == saved
            scene = project(room)
            assert scene.readers[0].pairing is None
            lounge = scene.rooms[0]
            assert not lounge.pending and not lounge.verified
            assert lounge.owned_by is None and lounge.remaining_episodes is None
            current = room.sessions.current("lounge")
            if initial:
                # Restart checkpoints a running session without changing its timeline.
                assert current and current == replace(
                    initial,
                    since_ms=current.since_ms,
                    offset_ms=initial.position(current.since_ms),
                )
                assert current.position(clock.now_ms) == initial.position(clock.now_ms)
            else:
                assert current is None
            assert starts(room) == attempts and effects(room) == count
        for hour in range(12):
            await clock.advance(3600000)
            await room.ingress.report("desk")
            await clock.settle()
            assert clock.task_names == ("catalogue", "ha-bus"), hour
            assert starts(room) == attempts and effects(room) == count
        room.world.faults.verify()
        assert not room.sessions.current("lounge")
        assert not any(e.action in ("off", "home") for e in trace(room))
        assert not any(
            e.action == "binding" and e.outcome == "success" for e in trace(room)
        )
        assert bound(room) == saved


@pytest.mark.parametrize("seed", [11, 27, 103])
async def test_r6_seeded_evening_invariants(tmp_path: Path, seed: int) -> None:
    # Each cycle starts at idle. Shuffle whether the user intervenes, removes
    # the sticker or loses the reader before the credits roll. Keep the prefix
    # in assertion failures so an offending order can be replayed directly.
    async with home(tmp_path) as (house, _):
        rng = random.Random(seed)
        room = house.room
        clock = room.world.clock
        order: list[str] = []
        for cycle in range(1, 5):
            reader = rng.choice(("desk", "hall"))
            expected_profile = "701" if reader == "desk" else "702"
            events = ["repeat", "disconnect", "remote", "lift", "end"]
            rng.shuffle(events)
            events.insert(0, "present")
            held = owned = False
            for event in events:
                order.append(f"{reader}-{event}")
                cursor = room.world.sequence
                prior = room.sessions.current("lounge")
                if event == "present":
                    assert not prior
                    await room.ingress.present(reader, "film")
                    held = owned = True
                elif event == "lift":
                    await room.ingress.lift(reader)
                    held = False
                elif event == "repeat" and held:
                    await room.ingress.report(reader)
                elif event == "disconnect":
                    await room.ingress.connect(reader, False)
                    await room.ingress.connect(reader, True)
                    owned = False
                    if held:
                        await room.ingress.report(reader)
                elif event == "remote" and prior:
                    room.lifecycle.control(
                        "lounge", "seek", position_ms=prior.duration_ms - 10000
                    )
                    owned = False
                elif event == "end":
                    assert prior
                    await clock.advance(
                        prior.duration_ms - prior.position(clock.now_ms)
                    )
                    owned = False
                await clock.advance(rng.randrange(1, 100))
                commands = [
                    e.action
                    for e in room.world.since(cursor)
                    if e.source == "plex"
                    and e.outcome == "attempt"
                    and e.action in ("start", "pause", "resume", "restart", "stop")
                ]
                assert commands == (["start"] if event == "present" else []), order
                assert starts(room) == ["attempt", "accepted"] * cycle, order
                assert effects(room) == cycle, order
                current = room.sessions.current("lounge")
                if event == "end":
                    assert not current, order
                elif event == "present":
                    assert current and current.profile_id == expected_profile, order
                else:
                    assert (current.id if current else None) == (
                        prior.id if prior else None
                    ), order
                scene = project(room).rooms[0]
                assert scene.verified == owned and not scene.pending, order
                assert clock.task_names == ("catalogue", "ha-bus"), order


@pytest.mark.parametrize("phase", ["write", "readback"])
async def test_r6_restart_joins_parked_writer(tmp_path: Path, phase: str) -> None:
    async with home(tmp_path) as (house, _):
        room = house.room
        clock = room.world.clock
        saved = bound(room)
        fault(room, "desk", phase, "barrier", barrier="held")
        await house.execute(
            s.Pair(at_ms=0, op="pair", reader="desk", method="writer", cards=("film",))
        )
        await room.ingress.present("desk", "spare")
        await clock.advance(1000)
        assert "write-desk" in clock.task_names and "fault-held" in clock.parked
        before = room.readers.props["spare"]
        assert bool(before.content) == (phase == "readback")
        await room.restart_app()
        # No clock tick or explicit release should be required to retire a writer.
        assert clock.task_names == ("catalogue", "ha-bus")
        assert "fault-held" not in clock.parked
        room.world.faults.verify()
        await room.ingress.report("desk")
        await clock.advance(300001)
        assert room.readers.props["spare"] == before
        assert bound(room) == saved and not starts(room)


@pytest.mark.parametrize("wait", ["cue", "snapshot"])
async def test_r4_presentations_before_prompt_cannot_confirm_each_other(
    tmp_path: Path, wait: str
):
    async with home(tmp_path) as (house, _):
        room = house.room
        clock = room.world.clock
        prior = room.lifecycle.manual_start("lounge", "702", "42", "42")
        fault(room, "desk" if wait == "cue" else "lounge", wait, "delay", ms=1000)
        await room.ingress.present("desk", "series")
        await clock.advance(100)
        assert not project(room).rooms[0].pending
        await room.ingress.rescan("desk")
        await clock.advance(1001)
        room.world.faults.verify()
        current = room.sessions.current("lounge")
        assert current and current.id == prior.id and not starts(room)
        assert project(room).rooms[0].pending[0].action == "confirm"
        await room.ingress.rescan("desk")
        await clock.settle()
        assert starts(room) == ["attempt", "accepted"]
