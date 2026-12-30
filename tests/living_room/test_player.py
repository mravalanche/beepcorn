# SPDX-License-Identifier: AGPL-3.0-only

from dataclasses import replace

import pytest

from beepcorn.media_selector import PlaybackSelection
from beepcorn.plex_playback import PlaybackError, StreamRequest, start_verified
from beepcorn.scan_dispatcher import DestinationSnapshot
from dev.living_room.clock import Clock
from dev.living_room.library import Library
from dev.living_room.player import Client, Evidence, Player
from dev.living_room.sessions import Sessions, Transition
from dev.living_room.world import Actor, World

pytestmark = pytest.mark.anyio


class Room:
    def __init__(self) -> None:
        self.clock = Clock()
        world = World(
            self.clock,
            [Actor(alias="lounge", kind="tv"), Actor(alias="study", kind="tv")],
        )
        self.sessions = Sessions(world, Library())
        self.client = Client()
        self.losses = 0
        self.online = True
        self.current = True
        self.targets = {1: "42", 2: "42", 3: "50"}
        self.player = self.adapter()

    def lost(self) -> None:
        self.losses += 1

    def adapter(self) -> Player:
        return Player(
            self.sessions,
            "lounge",
            "saved-lounge",
            current=lambda: self.current,
            online=lambda: self.online,
            client=self.client,
            resolve=self.targets.__getitem__,
            on_loss=self.lost,
        )

    def request(
        self, card_id: int = 1, *, profile: str = "701", offset: int = 0
    ) -> StreamRequest:
        item = (
            PlaybackSelection("511", offset, 2)
            if card_id == 3
            else PlaybackSelection("42", offset)
        )
        return StreamRequest(
            f"private-request-{card_id}",
            "saved-lounge",
            profile,
            item,
            self.player.snapshot(),
            card_id,
        )

    async def play(self, request: StreamRequest) -> DestinationSnapshot:
        return await start_verified(
            self.player, request, timeout_scope=self.clock.timeout
        )


async def test_two_cards_one_item_scoped_to_verified_request() -> None:
    room = Room()
    first = await room.play(room.request(1))
    assert first.session and first.session.card_id == 1
    assert first.session.profile_id == room.client.profile_id == "701"
    second = await room.play(room.request(2))
    assert second.session and second.session.card_id == 2
    assert first.session.id != second.session.id
    assert second == room.player.snapshot()
    events = room.sessions.world.since(0)
    assert [
        (e.action, e.outcome)
        for e in events
        if e.action in ("start", "observe", "playing")
    ] == [
        ("start", "attempt"),
        ("start", "accepted"),
        ("playing", "applied"),
        ("observe", "observed"),
    ] * 2
    assert "private-request" not in str(events) and second.session.id not in str(events)
    room.player.invalidate()
    restored = room.adapter().snapshot()
    assert restored.session and restored.session.id == second.session.id
    assert restored.session.card_id is None


async def test_request_correlation_and_no_map_during_server_lag() -> None:
    room = Room()
    room.client.profile_id = "701"
    request = room.request()
    await room.player.start(request)
    assert room.sessions.current("lounge") and not room.player.snapshot().available
    with pytest.raises(PlaybackError, match="unmatched_request"):
        await room.player.observe_start("other-request")
    confirmed = await room.player.observe_start(request.request_id)
    assert confirmed.snapshot == room.player.snapshot()
    with pytest.raises(PlaybackError, match="unmatched_request"):
        await room.player.observe_start(request.request_id)


@pytest.mark.parametrize(
    "fault", ["wrong_profile", "wrong_item", "wrong_player", "stale"]
)
async def test_contradictory_evidence_cannot_own_the_device(fault: Evidence) -> None:
    room = Room()
    room.client.evidence = fault
    with pytest.raises(PlaybackError, match="unverified_stream"):
        await room.play(room.request(offset=125))
    actual = room.sessions.current("lounge")
    assert actual and actual.profile_id == "701" and actual.media_key == "42"
    observation = room.player.last_observation
    assert (
        observation
        and observation.snapshot.session
        and observation.snapshot.session.card_id is None
    )
    if fault == "wrong_profile":
        assert observation.snapshot.session.profile_id == "702"
        await room.clock.advance(1000)
        assert room.sessions.progress("701", "42")[0].position_ms == 1125
        assert room.sessions.progress("702", "42")[0].position_ms == 0
    assert room.losses == 1 and room.player.uncertain
    assert not room.player.snapshot().available
    with pytest.raises(PlaybackError):
        room.player.reconcile()
    room.client.evidence = "fresh"
    actual_state = room.player.reconcile()
    assert actual_state.session and actual_state.session.card_id is None


@pytest.mark.parametrize(
    "fault",
    [
        "unavailable",
        "denied",
        "restricted",
        "pin",
        "unknown",
        "unsupported",
        "reject",
        "missing_card",
        "wrong_card",
        "wrong_destination",
    ],
)
async def test_failures_before_effect(fault: str) -> None:
    room = Room()
    request = room.request()
    match fault:
        case "unavailable":
            room.client.unavailable_profiles.add("701")
        case "denied":
            room.client.denied_items.add("42")
        case "restricted":
            request = room.request(profile="703")
        case "pin":
            room.client.blocked_profiles.add("701")
        case "unknown":
            room.client.profile_id = None
        case "unsupported":
            room.client.single_item = False
            request = room.request(3)
        case "reject":
            room.client.reply = "rejected"
        case "missing_card":
            request = replace(request, card_id=None)
        case "wrong_card":
            request = replace(request, card_id=3)
        case "wrong_destination":
            request = replace(request, destination_id="other")
    with pytest.raises(PlaybackError):
        await room.play(request)
    assert room.sessions.current("lounge") is None
    assert not any(
        event.action == "playing" or event.outcome == "accepted"
        for event in room.sessions.world.since(0)
    )
    assert not room.player.uncertain


@pytest.mark.parametrize(
    "fault",
    [
        "retired",
        "offline",
        "profile",
        "title",
        "intervene",
        "denied",
        "removed",
        "autoplay",
    ],
)
async def test_preconditions_rechecked_after_command_latency(fault: str) -> None:
    room = Room()
    room.client.start_ms = 750

    async def command():
        with pytest.raises(PlaybackError):
            await room.play(room.request(3))

    job = room.clock.spawn(command(), name="start")
    await room.clock.advance(749)
    assert not job.done()
    match fault:
        case "retired":
            room.current = False
        case "offline":
            room.online = False
        case "profile":
            room.client.profile_id = "702"
        case "title":
            room.targets[3] = "70"
        case "intervene":
            room.sessions.intervene("lounge")
        case "denied":
            room.client.denied_items.add("511")
        case "removed":
            room.sessions.library.set_available("511", False)
        case "autoplay":
            room.client.single_item = False
    await room.clock.advance(1)
    assert job.done() and room.sessions.current("lounge") is None
    assert room.sessions.world.since(0)[-1].outcome == "rejected"


@pytest.mark.parametrize("fault", ["lost", "missing", "late", "before"])
async def test_timeout_reconciles_without_resending(fault: str) -> None:
    room = Room()
    match fault:
        case "lost":
            room.client.reply = "lost"
        case "missing":
            room.client.evidence = "missing"
        case "before":
            room.client.start_ms = 15_000
        case "late":
            room.client.observation_ms = 15_000

    async def command():
        with pytest.raises(TimeoutError):
            await room.play(room.request(3))

    job = room.clock.spawn(command(), name="ambiguous")
    await room.clock.advance(14_999)
    assert not job.done()
    await room.clock.advance(1)
    assert job.done() and not room.clock.parked
    assert room.player.uncertain == (fault != "before")
    if fault != "before":
        assert not room.player.snapshot().available
        with pytest.raises(PlaybackError):
            await room.play(room.request(3))
        room.client.evidence = "fresh"
        after = room.player.reconcile()
        assert after.session and after.session.card_id is None
    await room.clock.advance(30_000)
    trace = room.sessions.world.since(0)
    assert sum(e.action == "start" and e.outcome == "attempt" for e in trace) == 1
    assert sum(e.action == "playing" for e in trace) == int(fault != "before")
    assert not any(
        e.action == "observe" and e.outcome == "observed" and e.at_ms < 15_000
        for e in trace
    )


async def test_new_session_with_same_profile_and_item_cannot_satisfy_old_request() -> (
    None
):
    room = Room()
    room.client.observation_ms = 300

    async def command():
        with pytest.raises(PlaybackError, match="unverified_stream"):
            await room.play(room.request())

    task = room.clock.spawn(command(), name="takeover")
    await room.clock.advance(299)
    old = room.sessions.current("lounge")
    assert old
    remote = room.sessions.start("lounge", 1, "701", "42", "42", 0)
    await room.clock.advance(1)
    assert task.done() and remote.id != old.id
    observed = room.player.reconcile()
    assert (
        observed.session
        and observed.session.id == remote.id
        and observed.session.card_id is None
    )


async def test_control_end_projection_and_continuation() -> None:
    room = Room()
    ends: list[Transition] = []
    room.sessions.on_end = ends.append
    first = await room.play(room.request(3, offset=1_199_900))
    room.player.control(first, "pause")
    paused = room.player.snapshot()
    assert (
        paused.session
        and paused.session.card_id == 3
        and paused.session.status == "paused"
    )
    with pytest.raises(PlaybackError):
        room.player.control(first, "resume")
    room.player.control(paused, "resume")
    resumed = room.player.snapshot()
    await room.clock.advance(100)
    prior, idle = room.player.ended(ends[0])
    assert prior == resumed and idle == DestinationSnapshot(prior.revision + 1)
    request = replace(
        room.request(3),
        selection=PlaybackSelection("521", 0, 1),
        request_id="continuation",
    )
    continued = await room.play(request)
    assert (
        continued.session
        and continued.session.card_id == 3
        and continued.session.media_key == "521"
    )
    _, late = room.player.ended(ends[0])
    assert late == continued
    room.sessions.control("lounge", continued.revision, "pause")
    remote = room.player.snapshot()
    assert remote.session and remote.session.card_id is None


async def test_external_autoplay_breach_revokes_guarantee_even_if_fleeting() -> None:
    room = Room()
    ends: list[Transition] = []
    room.sessions.on_end = ends.append
    await room.play(room.request(3, offset=1_199_999))
    await room.clock.advance(1)
    room.player.inject_autoplay(ends[0], "521")
    extra = room.player.snapshot()
    assert (
        extra.session
        and extra.session.media_key == "521"
        and extra.session.card_id is None
    )
    assert room.losses == 1 and not await room.player.single_item_supported()
    room.sessions.control("lounge", extra.revision, "stop")
    assert not await room.adapter().single_item_supported()
    with pytest.raises(PlaybackError, match="unbounded_queue"):
        await room.play(room.request(3))
    with pytest.raises(PlaybackError):
        room.player.inject_autoplay(ends[0], "521")
    trace = room.sessions.world.since(0)
    assert sum(e.action == "playing" for e in trace) == 2
    assert sum(e.action == "start" and e.outcome == "attempt" for e in trace) == 1
    assert sum(e.action == "autoplay" and e.outcome == "failed" for e in trace) == 1


async def test_delayed_read_attaches_card_only_on_evidence_and_loss_severs_it() -> None:
    room = Room()
    room.client.observation_ms = 14_999
    task = room.clock.spawn(room.play(room.request()), name="delayed")
    await room.clock.advance(14_998)
    assert not task.done() and not room.player.snapshot().available
    assert room.sessions.current("lounge") and room.player.last_observation
    assert room.player.last_observation.snapshot.session is None
    await room.clock.advance(1)
    result = await task
    assert result.session and result.session.card_id == 1
    assert room.player.snapshot() == result
    server = room.player.last_observation
    assert (
        server and server.snapshot.session and server.snapshot.session.card_id is None
    )
    room.online = False
    assert not room.player.snapshot().available
    room.online = True
    restored = room.player.reconcile()
    assert (
        restored.session
        and restored.session.id == result.session.id
        and restored.session.card_id is None
    )
    with pytest.raises(PlaybackError):
        room.player.control(result, "pause")


async def test_ambiguous_start_cannot_migrate_between_application_epochs() -> None:
    room = Room()
    room.client.observation_ms = 2_007

    async def command():
        with pytest.raises(PlaybackError, match="unverified_stream"):
            await room.play(room.request())

    task = room.clock.spawn(command(), name="retiring")
    await room.clock.advance(2_006)
    assert not task.done()
    room.player.invalidate()
    room.player = room.adapter()
    await room.clock.advance(1)
    assert task.done()
    observed = room.player.snapshot()
    assert observed.session and observed.session.card_id is None
    assert room.losses == 1 and not room.player.uncertain
