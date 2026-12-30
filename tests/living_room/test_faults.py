# SPDX-License-Identifier: AGPL-3.0-only

from pathlib import Path

import pytest
from test_ha_bus import Household
from test_pairing import stored
from test_player import Room
from test_plex_transport import ATLAS, catalogue
from test_slots import readers as reader_slots
from test_television import household
from test_writer import setup

from beepcorn.pairing import Start
from beepcorn.plex import PlexProbeError
from beepcorn.plex_playback import PlaybackError
from dev.living_room.clock import Clock
from dev.living_room.ha_peer import PRESENCE
from dev.living_room.library import Library
from dev.living_room.plex_transport import PlexTransport
from dev.living_room.scenario import Fault
from dev.living_room.world import Actor, World

pytestmark = pytest.mark.anyio


def injection(**kwargs: object) -> Fault:
    return Fault.model_validate(
        {"at_ms": 0, "op": "fault", "target": "lounge", "on": "start", "effect": "fail"}
        | kwargs
    )


async def test_occurrence_and_hit_window_are_scoped_to_phase_and_actor() -> None:
    room = Room()
    world = room.sessions.world
    faults = world.faults
    faults.arm(injection(phase="after", occurrence=2, hits=2))
    assert not (await faults.apply("study", "start", "after")).blocked
    assert not (await faults.apply("lounge", "start")).blocked
    assert not (await faults.apply("lounge", "observe", "after")).blocked
    assert not (await faults.apply("lounge", "start", "after")).failed
    assert faults.active[0].seen == 1 and faults.active[0].remaining == 2
    assert (await faults.apply("lounge", "start", "after")).failed
    assert faults.active[0].remaining == 1
    assert (await faults.apply("lounge", "start", "after")).failed
    assert not (await faults.apply("lounge", "start", "after")).blocked
    assert not faults.active
    faults.verify()
    assert [event.action for event in world.since(0)] == ["arm", "trigger", "trigger"]


async def test_expiry_clear_and_missing_injections() -> None:
    room = Room()
    clock = room.clock
    faults = room.sessions.world.faults
    await clock.advance(300)
    faults.arm(injection(at_ms=50, expires_ms=100, required=False))
    faults.arm(injection(target="study", expires_ms=200))
    await clock.advance(49)
    assert len(faults.active) == 2
    await clock.advance(1)
    assert not (await faults.apply("lounge", "start")).failed
    assert [state.rule.target for state in faults.active] == ["study"]
    faults.clear("study", "observe")
    assert len(faults.active) == 1
    faults.clear("study")
    assert not faults.active and clock.next_ms is None
    with pytest.raises(AssertionError, match="Unconsumed required hits: 1"):
        faults.verify()
    assert [
        event.outcome
        for event in room.sessions.world.since(0)
        if event.action == "clear"
    ] == ["expired", "cancelled"]


async def test_barriers_preserve_declaration_order_and_reserve_one_shots() -> None:
    room = Room()
    clock = room.clock
    world = room.sessions.world
    faults = world.faults
    faults.arm(injection(effect="delay", ms=2007))
    faults.arm(injection(effect="barrier", barrier="private-marker"))
    with pytest.raises(ValueError):
        faults.arm(injection(effect="barrier", barrier="private-marker"))
    task = clock.spawn(faults.apply("lounge", "start"), name="delayed")
    await clock.advance(2006)
    with pytest.raises(ValueError):
        faults.release("private-marker")
    assert not (await faults.apply("lounge", "start")).blocked
    await clock.advance(1)
    assert not task.done() and "fault-private-marker" in clock.parked
    with pytest.raises(AssertionError):
        faults.verify()
    faults.release("private-marker")
    await clock.settle()
    assert task.done() and not task.result().blocked
    assert "private-marker" not in str(world.since(0))
    faults.verify()
    faults.arm(injection(effect="barrier", barrier="cancelled"))
    second = clock.spawn(faults.apply("lounge", "start"), name="cleared")
    await clock.settle()
    faults.release("cancelled")
    faults.clear()
    await clock.settle()
    assert second.done() and second.result().failed and not clock.parked


@pytest.mark.parametrize("phase", ["before", "after", "observation"])
async def test_missing_response_never_retries_and_only_after_effect_needs_reconciliation(
    phase: str,
) -> None:
    room = Room()
    world = room.sessions.world
    world.faults.arm(injection(effect="drop", phase=phase))

    async def command():
        with pytest.raises(TimeoutError):
            await room.play(room.request(3))

    task = room.clock.spawn(command(), name="lost")
    await room.clock.advance(14_999)
    assert not task.done()
    await room.clock.advance(1)
    assert task.done() and not room.clock.parked
    accepted = phase != "before"
    assert room.player.uncertain is accepted
    assert (room.sessions.current("lounge") is not None) is accepted
    await room.clock.advance(30_000)
    trace = world.since(0)
    assert (
        sum(event.action == "start" and event.outcome == "attempt" for event in trace)
        == 1
    )
    assert sum(event.action == "playing" for event in trace) == int(accepted)
    assert not any(
        event.action == "observe" and event.outcome == "observed" for event in trace
    )
    world.faults.verify()


async def test_failure_before_start_and_conflict_after_are_independent() -> None:
    room = Room()
    world = room.sessions.world
    faults = world.faults
    faults.arm(injection())
    faults.arm(
        injection(
            on="observe",
            effect="conflict",
            phase="observation",
            conflict="wrong_profile",
        )
    )
    with pytest.raises(PlaybackError, match="command_rejected"):
        await room.play(room.request())
    assert not room.sessions.current("lounge") and not room.player.uncertain
    assert len(faults.active) == 1
    with pytest.raises(PlaybackError, match="unverified_stream"):
        await room.play(room.request())
    actual = room.sessions.current("lounge")
    evidence = room.player.last_observation
    assert actual and actual.profile_id == "701"
    assert (
        evidence
        and evidence.snapshot.session
        and evidence.snapshot.session.profile_id == "702"
    )
    assert room.player.uncertain and not room.player.snapshot().available
    room.player.reconcile()
    result = await room.play(room.request())
    assert result.session and result.session.profile_id == "701"
    faults.verify()


async def test_delayed_start_rechecks_intervention_at_effect() -> None:
    room = Room()
    world = room.sessions.world
    world.faults.arm(injection(effect="delay", ms=500))

    async def command():
        with pytest.raises(PlaybackError, match="destination_changed"):
            await room.play(room.request())

    task = room.clock.spawn(command(), name="delayed-start")
    await room.clock.advance(499)
    room.sessions.intervene("lounge")
    await room.clock.advance(1)
    assert task.done() and room.sessions.current("lounge") is None
    world.faults.verify()


async def test_transport_loss_timeout_and_one_corrupt_page() -> None:
    world = World(Clock(), [Actor(alias="plex", kind="plex")])
    transport = PlexTransport(world, Library(), ATLAS)
    world.faults.arm(
        injection(
            target="plex",
            on="catalogue",
            effect="corrupt",
            occurrence=2,
            phase="observation",
        )
    )
    with pytest.raises(PlexProbeError):
        await catalogue(transport)
    world.faults.arm(
        injection(target="plex", on="discover", effect="drop", phase="after")
    )

    async def refresh():
        with pytest.raises(PlexProbeError):
            await catalogue(transport)

    task = world.clock.spawn(refresh(), name="sync")
    await world.clock.advance(9999)
    assert not task.done()
    await world.clock.advance(1)
    assert task.done() and world.since(0)[-1].outcome == "timeout"
    assert len(await catalogue(transport)) == 105
    assert world.clock.next_ms is None
    world.faults.verify()


async def test_socket_slow_wake_one_shot_and_independent_study() -> None:
    async with household() as house:
        rules = house.world.faults
        rules.arm(injection(target="shield", on="wake_player", effect="delay", ms=3000))
        lounge = house.clock.spawn(house.prepare(), name="lounge-standby")
        await house.clock.advance(2999)
        assert not lounge.done() and not house.lounge.shield.power
        assert await house.prepare(house.study)
        assert house.study.prepared
        await house.clock.advance(1)
        assert lounge.done() and lounge.result() and house.lounge.prepared
        assert house.attempts().count("wake_player") == 2
        rules.verify()


async def test_socket_reordered_empty_quarantines_ha_and_cue_loss_has_no_replay() -> (
    None
):
    house = Household()
    peer, clock, bus = house.peer, house.clock, house.bus
    rules = peer.world.faults
    async with peer.serve(), bus.listen():
        rules.arm(injection(target="ha", on="cue", effect="fail", phase="after"))
        with pytest.raises(ConnectionError):
            await bus.call("desk", "cue", "read")
        assert len(house.services) == 1
        await peer.update({PRESENCE["desk"]: "on"})
        rules.arm(injection(target="ha", on="removed", effect="reorder", ms=1000))
        delayed = clock.spawn(peer.update({PRESENCE["desk"]: "off"}), name="late-empty")
        await clock.settle()
        assert not await peer.tag("desk", "stale")
        assert not bus.ready and not house.tags
        await peer.update({PRESENCE["desk"]: "on"})
        await clock.advance(1500)
        assert (
            delayed.done() and bus.ready and not house.tags and len(house.services) == 1
        )
        rules.verify()
    await clock.close()


@pytest.mark.parametrize(
    "effect", ["corrupt", "drop", "duplicate", "stale", "read-fail"]
)
async def test_writer_fault_changes_only_evidence_or_physical_content(
    tmp_path: Path, effect: str
) -> None:
    async with setup(tmp_path) as (readers, pair, writer, _):
        rules = readers.world.faults
        if effect == "read-fail":
            rules.arm(injection(target="desk", on="read", effect="fail"))
            assert readers.place("desk", "blank").kind == "failed"
            assert readers.slots["desk"].card == "blank" and not stored(pair)
            rules.verify()
            return
        session = pair.start(
            Start(reader_id=writer.reader_id, card_ids=(1,), method="writer")
        )
        rules.arm(
            injection(
                target="desk",
                on="write" if effect == "corrupt" else "readback",
                effect=effect,
            )
        )
        pair.present("desk", readers.place("desk", "blank").content)
        await readers.world.clock.advance(1000)
        assert readers.props["blank"].content
        assert len(stored(pair)) == int(effect == "duplicate")
        assert pair.status(session.id).completed == int(effect == "duplicate")
        rules.verify()


def test_reader_connection_fault_retains_card_and_requires_explicit_reconnect() -> None:
    slots = reader_slots()
    slots.place("desk", "unknown")
    slots.connect("desk", False)
    slots.world.faults.arm(injection(target="desk", on="connect"))
    assert slots.connect("desk", True).kind == "lost"
    assert slots.slots["desk"].card == "unknown"
    assert slots.report("desk").kind == "unavailable"
    assert slots.connect("desk", True).kind == "unavailable"
    assert slots.report("desk").kind == "tag"
    slots.world.faults.verify()
    with pytest.raises(ValueError, match="Use scan"):
        injection(target="desk", on="connect", effect="delay", ms=50)


async def test_lost_profile_reply_retains_change_without_starting() -> None:
    room = Room()
    rules = room.sessions.world.faults
    rules.arm(injection(on="profile", phase="after", effect="drop"))

    async def command():
        with pytest.raises(TimeoutError):
            await room.play(room.request())

    task = room.clock.spawn(command(), name="lost-profile")
    await room.clock.advance(15000)
    assert task.done() and room.client.profile_id == "701"
    assert room.sessions.current("lounge") is None
    rules.verify()


def test_reject_duplicate_side_effects_and_misdirected_conflicts() -> None:
    with pytest.raises(ValueError, match="Duplicate"):
        injection(target="desk", on="write", effect="duplicate")
    with pytest.raises(ValueError, match="TV evidence"):
        injection(target="desk", on="scan", effect="conflict", conflict="wrong_input")
    with pytest.raises(ValueError, match="playback evidence"):
        injection(target="ha", on="cue", effect="conflict", conflict="wrong_item")


async def test_destination_queries_fail_closed_once(tmp_path: Path) -> None:
    from test_destination import configured

    async with configured(tmp_path) as (port, intent, _):
        faults = port.sessions.world.faults
        faults.arm(injection(on="snapshot", effect="stale"))
        faults.arm(injection(on="progress", effect="drop"))
        assert not (await port.snapshot()).available
        assert (await port.snapshot()).available
        with pytest.raises(PlaybackError):
            await port.progress(intent)
        assert await port.progress(intent)
        faults.verify()
