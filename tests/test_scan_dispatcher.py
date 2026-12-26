# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
from dataclasses import replace
from typing import Literal

import pytest

from beepcorn.playback_policy import PlaybackOverrides, PlaybackPolicy
from beepcorn.scan_dispatcher import (
    DestinationSnapshot,
    DispatchResult,
    ObservedSession,
    PlaybackIntent,
    SameCardActions,
    ScanCard,
    ScanDispatcher,
    TagScan,
)

FILM = ScanCard(1, "film")
SERIES = ScanCard(2, "series", PlaybackOverrides(episode_limit=3))
OTHER = ScanCard(3, "film")


class Rig:
    def __init__(self) -> None:
        self.now = 30.0
        self.snapshot = DestinationSnapshot(revision=1)
        self.submitted: list[PlaybackIntent] = []
        self.observations: list[str] = []

    def clock(self) -> float:
        return self.now

    async def observe(self, destination_id: str) -> DestinationSnapshot:
        self.observations.append(destination_id)
        return self.snapshot

    async def submit(self, intent: PlaybackIntent) -> None:
        self.submitted.append(intent)

    async def tap(
        self, dispatcher: ScanDispatcher, scan: TagScan, *, lift: bool = True
    ) -> DispatchResult:
        result = await dispatcher.dispatch(scan, self.observe, self.submit)
        if lift:
            release = replace(scan, present=False)
            assert await dispatcher.dispatch(release, self.observe, self.submit) == (
                DispatchResult("released")
            )
        return result


def scan_for(
    card: ScanCard | None,
    *,
    reader_id: str = "reader-a",
    profile: str = "profile-a",
    destination_id: str = "player",
) -> TagScan:
    tag_id = f"tag-{card.id}" if card is not None else "unknown-tag"
    return TagScan(reader_id, destination_id, profile, tag_id, True, card)


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.mark.anyio
async def test_idle_reader_submits_once_until_that_tag_is_lifted() -> None:
    rig = Rig()
    dispatcher = ScanDispatcher(clock=rig.clock)
    scan = scan_for(SERIES)
    result = await rig.tap(dispatcher, scan, lift=False)
    assert result.outcome == "submitted"
    assert result.intent == PlaybackIntent(
        "start", "reader-a", "player", "profile-a", SERIES, rig.snapshot, 3
    )

    wrong_release = replace(scan, present=False, tag_id="some-other-tag")
    await dispatcher.dispatch(wrong_release, rig.observe, rig.submit)
    assert await rig.tap(dispatcher, scan) == DispatchResult("held")
    assert rig.submitted == [result.intent]
    assert rig.observations == ["player"]


@pytest.mark.anyio
async def test_repeat_reports_never_confirm_a_switch() -> None:
    rig = Rig()
    rig.snapshot = DestinationSnapshot(
        1, ObservedSession("session-1", "profile-a", "different-film", "playing")
    )
    dispatcher = ScanDispatcher(clock=rig.clock)
    scan = scan_for(FILM)
    assert await rig.tap(dispatcher, scan, lift=False) == DispatchResult(
        "confirm", confirmation_deadline=35.0
    )
    assert await rig.tap(dispatcher, scan, lift=False) == DispatchResult("held")
    assert rig.submitted == []
    assert await rig.tap(dispatcher, scan) == DispatchResult("held")
    rig.now = 34.9
    result = await rig.tap(dispatcher, scan)
    assert result.intent == PlaybackIntent(
        "switch", "reader-a", "player", "profile-a", FILM, rig.snapshot
    )
    assert rig.submitted == [result.intent]


@pytest.mark.anyio
async def test_confirmation_is_bound_to_reader_destination_candidate_and_profile() -> (
    None
):
    rig = Rig()
    rig.snapshot = DestinationSnapshot(
        1, ObservedSession("session-1", "profile-a", "unrelated", "playing")
    )
    dispatcher = ScanDispatcher(clock=rig.clock)
    assert (await rig.tap(dispatcher, scan_for(FILM))).outcome == "confirm"
    assert (
        await rig.tap(dispatcher, scan_for(FILM, reader_id="reader-b"))
    ).outcome == "confirm"
    assert (
        await rig.tap(dispatcher, scan_for(OTHER, reader_id="reader-b"))
    ).outcome == "confirm"
    assert (
        await rig.tap(
            dispatcher, scan_for(OTHER, reader_id="reader-b", profile="profile-b")
        )
    ).outcome == "confirm"
    assert (
        await rig.tap(
            dispatcher,
            scan_for(
                OTHER,
                reader_id="reader-b",
                profile="profile-b",
                destination_id="another-player",
            ),
        )
    ).outcome == "confirm"
    assert rig.submitted == []
    result = await rig.tap(
        dispatcher, scan_for(OTHER, reader_id="reader-b", profile="profile-b")
    )
    assert result.intent is not None and result.intent.action == "switch"
    assert result.intent.profile_id == "profile-b"


@pytest.mark.anyio
async def test_confirmation_expires_at_boundary_and_on_destination_changes() -> None:
    rig = Rig()
    original = ObservedSession("session-1", "profile-a", "unrelated", "playing")
    rig.snapshot = DestinationSnapshot(1, original)
    dispatcher = ScanDispatcher(clock=rig.clock)
    scan = scan_for(FILM)
    assert await rig.tap(dispatcher, scan) == DispatchResult(
        "confirm", confirmation_deadline=35
    )
    rig.now = 35
    assert await rig.tap(dispatcher, scan) == DispatchResult(
        "confirm", confirmation_deadline=40
    )
    rig.snapshot = DestinationSnapshot(3, original)
    assert (await rig.tap(dispatcher, scan)).outcome == "confirm"
    rig.snapshot = DestinationSnapshot(4, replace(original, status="paused"))
    assert (await rig.tap(dispatcher, scan)).outcome == "confirm"
    rig.snapshot = DestinationSnapshot(5, available=False)
    assert (await rig.tap(dispatcher, scan)).outcome == "unavailable"
    rig.snapshot = DestinationSnapshot(6, original)
    assert (await rig.tap(dispatcher, scan)).outcome == "confirm"
    assert rig.submitted == []


@pytest.mark.anyio
async def test_unknown_tag_never_observes_or_submits_and_clears_own_confirmation() -> (
    None
):
    rig = Rig()
    rig.snapshot = DestinationSnapshot(
        1, ObservedSession("session-1", "profile-a", "unrelated", "playing")
    )
    dispatcher = ScanDispatcher(clock=rig.clock)
    assert (await rig.tap(dispatcher, scan_for(FILM))).outcome == "confirm"
    assert (await rig.tap(dispatcher, scan_for(None))).outcome == "unknown_tag"
    assert (await rig.tap(dispatcher, scan_for(FILM))).outcome == "confirm"
    assert rig.submitted == []
    assert rig.observations == ["player", "player"]


@pytest.mark.anyio
async def test_pause_resume_keeps_current_budget_and_requires_matching_profile() -> (
    None
):
    rig = Rig()
    session = ObservedSession(
        "series-1", "profile-a", "episode", "playing", SERIES.id, 1
    )
    rig.snapshot = DestinationSnapshot(1, session)
    dispatcher = ScanDispatcher(
        clock=rig.clock, policy=PlaybackPolicy(episode_limit=10)
    )
    first = await rig.tap(dispatcher, scan_for(SERIES))
    rig.snapshot = DestinationSnapshot(2, replace(session, status="paused"))
    second = await rig.tap(dispatcher, scan_for(SERIES))
    assert first.intent == PlaybackIntent(
        "pause",
        "reader-a",
        "player",
        "profile-a",
        SERIES,
        DestinationSnapshot(1, session),
    )
    assert second.intent == PlaybackIntent(
        "resume", "reader-a", "player", "profile-a", SERIES, rig.snapshot
    )
    assert (
        await rig.tap(dispatcher, scan_for(SERIES, profile="profile-b"))
    ).outcome == "confirm"
    assert len(rig.submitted) == 2


@pytest.mark.anyio
@pytest.mark.parametrize("film_action", ["ignore", "restart"])
async def test_explicit_film_action_and_series_next_recognize_separate_policies(
    film_action: Literal["ignore", "restart"],
) -> None:
    rig = Rig()
    dispatcher = ScanDispatcher(
        clock=rig.clock,
        policy=PlaybackPolicy(episode_limit=10),
        same_card=SameCardActions(film=film_action, series="next_episode"),
    )
    rig.snapshot = DestinationSnapshot(
        1, ObservedSession("film-session", "profile-a", "film", "playing", FILM.id)
    )
    film = await rig.tap(dispatcher, scan_for(FILM))
    if film_action == "ignore":
        assert film == DispatchResult("ignored")
    else:
        assert film.intent == PlaybackIntent(
            "restart", "reader-a", "player", "profile-a", FILM, rig.snapshot
        )

    rig.snapshot = DestinationSnapshot(
        2,
        ObservedSession(
            "series-session", "profile-a", "episode", "paused", SERIES.id, 1
        ),
    )
    series = await rig.tap(dispatcher, scan_for(SERIES))
    assert series.intent == PlaybackIntent(
        "next_episode", "reader-a", "player", "profile-a", SERIES, rig.snapshot, 3
    )


@pytest.mark.anyio
async def test_two_readers_sharing_destination_recheck_after_submission() -> None:
    rig = Rig()
    dispatcher = ScanDispatcher(clock=rig.clock)
    submitted = asyncio.Event()
    permit_state_update = asyncio.Event()

    async def submit_first(intent: PlaybackIntent) -> None:
        rig.submitted.append(intent)
        submitted.set()
        await permit_state_update.wait()
        rig.snapshot = DestinationSnapshot(
            2, ObservedSession("new-session", "profile-a", "film", "playing", FILM.id)
        )

    async with asyncio.timeout(5), asyncio.TaskGroup() as tasks:
        first = tasks.create_task(
            dispatcher.dispatch(scan_for(FILM), rig.observe, submit_first)
        )
        await submitted.wait()
        second = tasks.create_task(
            dispatcher.dispatch(
                scan_for(OTHER, reader_id="reader-b"), rig.observe, rig.submit
            )
        )
        await asyncio.sleep(0)
        assert rig.observations == ["player"]
        permit_state_update.set()
    assert first.result().outcome == "submitted"
    assert second.result() == DispatchResult("confirm", confirmation_deadline=35)
    assert len(rig.submitted) == 1


@pytest.mark.anyio
async def test_a_failed_switch_consumes_confirmation_without_retrying() -> None:
    rig = Rig()
    rig.snapshot = DestinationSnapshot(
        1, ObservedSession("session-1", "profile-a", "unrelated", "playing")
    )
    dispatcher = ScanDispatcher(clock=rig.clock)
    scan = scan_for(FILM)

    async def reject(_: PlaybackIntent) -> None:
        raise RuntimeError("fixture rejected the request")

    assert (await rig.tap(dispatcher, scan)).outcome == "confirm"
    with pytest.raises(RuntimeError, match="fixture rejected"):
        await dispatcher.dispatch(scan, rig.observe, reject)
    assert await rig.tap(dispatcher, scan) == DispatchResult("held")
    assert (await rig.tap(dispatcher, scan)).outcome == "confirm"
    assert rig.submitted == []


@pytest.mark.parametrize("seconds", [0, -1, float("inf"), float("nan")])
def test_invalid_confirmation_windows_are_rejected(seconds: float) -> None:
    with pytest.raises(ValueError, match="positive and finite"):
        ScanDispatcher(confirmation_seconds=seconds)
