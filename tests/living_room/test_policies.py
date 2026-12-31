# SPDX-License-Identifier: AGPL-3.0-only
"""J3–J4. Check policy resolution against the fictional server's actual streams."""

from pathlib import Path

import pytest
from test_host import isolated  # noqa: F401
from test_household import home
from test_interpreter import running, scenario
from test_matrix import effects, expect, starts, trace
from test_races import defaults

from beepcorn.playback_policy import PlaybackOverrides
from dev.living_room import scenario as s
from dev.living_room.devices import operate
from dev.living_room.household import Household
from dev.living_room.projection import project

pytestmark = pytest.mark.anyio


async def override(house: Household, card: str, **settings: object) -> None:
    await house.execute(
        s.Overrides(
            at_ms=0,
            op="overrides",
            card=card,
            overrides=PlaybackOverrides.model_validate(settings),
        )
    )


async def test_j3_film_default_override_and_inherit_exact_stop_point(
    tmp_path: Path,
) -> None:
    async with home(tmp_path) as (house, _):
        room = house.room
        clock = room.world.clock
        untouched = room.sessions.progress("702", "42")
        assert room.sessions.progress("701", "42")[0].position_ms == 355000
        for index, expected in enumerate((0, 12345, 0, 12345)):
            if index == 1:
                await override(house, "film", film_start="resume")
            elif index == 2:
                await defaults(house, policy={"film_start": "resume"})
                await override(house, "film", film_start="start")
            elif index == 3:
                await override(house, "film")
            await room.ingress.present("desk", "film")
            await clock.settle()
            current = room.sessions.current("lounge")
            assert (
                current and current.media_key == "42" and current.offset_ms == expected
            )
            assert project(room).rooms[0].verified
            await room.ingress.lift("desk")
            await clock.advance(12345)
            room.lifecycle.control("lounge", "stop")
            await clock.settle()
            assert (
                room.sessions.progress("701", "42")[0].position_ms == expected + 12345
            )
        assert starts(room) == ["attempt", "accepted"] * 4
        assert room.sessions.progress("702", "42") == untouched


@pytest.mark.parametrize(
    ("seed", "episode"), [(27, "exhausted-1-2"), (42, "exhausted-1-1")]
)
async def test_j3_seeded_exhaustion_skips_last_and_retains_watch_history(
    tmp_path: Path, seed: int, episode: str
) -> None:
    script = scenario(
        {"op": "create_card", "card": "seen", "title": "exhausted"},
        {"op": "play", "reader": "desk", "card": "seen"},
        expect(0, "lounge.item", episode),
        expect(0, "lounge.position_ms", 0),
        expect(0, "lounge.verified_profile", "alex"),
        expect(1200000, "lounge.status", "idle"),
        {"at_ms": 1200000, "op": "play", "reader": "desk", "card": "seen"},
        expect(1200000, "lounge.starts", 2),
    ).model_copy(update={"seed": seed})
    async with running(tmp_path, script) as runner:
        room = runner.room
        before = room.sessions.progress("701", "70")
        await runner.run()
        after = room.sessions.progress("701", "70")
        assert all(item.watched for item in after)
        assert [
            current.media_key
            for old, current in zip(before, after, strict=True)
            if current.last_watched_at != old.last_watched_at
        ] == ["712" if seed == 27 else "711"]
        current = project(room).rooms[0].stream
        assert current and current.item != episode
        assert not any(item.watched for item in room.sessions.progress("702", "70"))


async def test_j3_least_recent_overrides_stop_then_returns_to_it(
    tmp_path: Path,
) -> None:
    async with home(tmp_path) as (house, _):
        room = house.room
        await defaults(house, policy={"exhaustion": "stop"})
        await house.execute(
            s.CreateCard(at_ms=0, op="create_card", card="seen", title="exhausted")
        )
        play = s.WebPlay(op="play", reader="desk", card="seen")
        before = room.sessions.progress("701", "70")
        assert await house.execute(play) == "mismatch"
        assert not starts(room) and not room.televisions["lounge"].tv.power
        assert room.sessions.progress("701", "70") == before
        await override(house, "seen", exhaustion="least_recently_watched")
        assert await house.execute(play) == "submitted"
        stream = room.sessions.current("lounge")
        assert stream and stream.media_key == "712" and stream.offset_ms == 0
        await room.world.clock.advance(1200000)
        await override(house, "seen")
        assert await house.execute(play) == "mismatch"
        assert starts(room) == ["attempt", "accepted"]
        assert all(item.watched for item in room.sessions.progress("701", "70"))


async def test_j3_unfinished_rewatch_precedes_first_unwatched(tmp_path: Path) -> None:
    async with home(tmp_path) as (house, _):
        room = house.room
        await house.execute(
            s.CreateCard(at_ms=0, op="create_card", card="again", title="rewatch")
        )
        assert (
            await house.execute(s.WebPlay(op="play", reader="desk", card="again"))
            == "submitted"
        )
        current = room.sessions.current("lounge")
        assert current and current.media_key == "812" and current.offset_ms == 90000
        await room.world.clock.advance(1001)
        room.lifecycle.control("lounge", "stop")
        first, second = room.sessions.progress("701", "80")
        assert first.media_key == "811" and not first.watched
        assert second.watched and second.position_ms == 91001
        assert second.last_watched_at == 1700040000


async def test_j3_empty_missing_and_returning_episodes(tmp_path: Path) -> None:
    async with home(tmp_path) as (house, _):
        room = house.room
        await house.execute(
            s.CreateCard(at_ms=0, op="create_card", card="empty-show", title="empty")
        )
        assert (
            await house.execute(s.WebPlay(op="play", reader="desk", card="empty-show"))
            == "mismatch"
        )
        for item in ("series-1-1", "series-1-3", "series-2-1", "series-2-2"):
            await operate(
                room,
                s.Inventory.model_validate(
                    {"op": "inventory", "at_ms": 0, "item": item, "change": "remove"}
                ),
            )
        await room.ingress.present("desk", "series")
        await room.world.clock.advance(50001)
        assert not starts(room) and not effects(room)
        assert not room.televisions["lounge"].tv.power
        assert any(
            c.cue == "failure" and c.outcome == "delivered" for c in room.ingress.cues
        )
        await operate(
            room,
            s.Inventory(op="inventory", at_ms=0, item="series-1-3", change="restore"),
        )
        await room.ingress.report("desk")
        await room.world.clock.settle()
        assert not starts(room)
        await room.ingress.rescan("desk")
        await room.world.clock.settle()
        current = room.sessions.current("lounge")
        assert current and current.media_key == "511" and current.offset_ms == 330000


@pytest.mark.parametrize("card", ["film", "series"])
@pytest.mark.parametrize("action", ["ignore", "restart", "pause_resume"])
async def test_j4_rescan_controls_do_not_create_a_new_grant(
    tmp_path: Path, card: str, action: str
) -> None:
    async with home(tmp_path) as (house, _):
        room = house.room
        clock = room.world.clock
        await defaults(house, policy={"episode_limit": 2}, **{card + "_rescan": action})
        await room.ingress.present("desk", card)
        await clock.advance(1701)
        initial = room.sessions.current("lounge")
        assert initial
        position = initial.position(clock.now_ms)
        await room.ingress.report("desk")
        await clock.settle()
        assert room.sessions.current("lounge") == initial
        await room.ingress.rescan("desk")
        await clock.advance(2001)
        updated = room.sessions.current("lounge")
        assert updated and updated.id == initial.id
        assert (
            updated.position(clock.now_ms)
            == {"pause_resume": position, "restart": 2001, "ignore": position + 2001}[
                action
            ]
        )
        if action == "pause_resume":
            assert updated.status == "paused"
            await room.ingress.rescan("desk")
            await clock.advance(17)
            updated = room.sessions.current("lounge")
            assert (
                updated
                and updated.status == "playing"
                and updated.position(clock.now_ms) == position + 17
            )
        scene = project(room).rooms[0]
        assert scene.verified and scene.remaining_episodes == (
            1 if card == "series" else None
        )
        assert starts(room) == ["attempt", "accepted"]
        assert [
            e.action
            for e in trace(room)
            if e.source == "plex" and e.action in ("pause", "resume", "restart")
        ] == {
            "pause_resume": ["pause", "resume"],
            "ignore": [],
            "restart": ["restart"],
        }[action]
        await clock.advance(updated.duration_ms - updated.position(clock.now_ms))
        if card == "series":
            assert project(room).rooms[0].remaining_episodes == 0
            await clock.advance(1200000)
        assert effects(room) == (2 if card == "series" else 1)
        assert not room.sessions.current("lounge")


async def test_j4_deliberate_next_starts_a_new_bounded_session(tmp_path: Path) -> None:
    async with home(tmp_path) as (house, _):
        room = house.room
        await defaults(house, series_rescan="next_episode")
        await override(house, "series", episode_limit=2)
        await room.ingress.present("desk", "series")
        await room.world.clock.advance(870123)
        active = room.sessions.current("lounge")
        assert active and active.media_key == "521"
        assert project(room).rooms[0].remaining_episodes == 0
        await room.ingress.rescan("desk")
        await room.world.clock.settle()
        fresh = room.sessions.current("lounge")
        assert fresh and fresh.media_key == "522" and fresh.offset_ms == 0
        assert project(room).rooms[0].remaining_episodes == 1
        await room.world.clock.advance(1200001)
        assert not room.sessions.current("lounge")
        watched = room.sessions.progress("701", "50")
        assert (
            not watched[2].watched
            and watched[2].position_ms == 123
            and watched[3].watched
        )
        assert starts(room) == ["attempt", "accepted"] * 3
        await override(house, "series")
        await room.ingress.rescan("desk")
        await room.world.clock.settle()
        inherited = room.sessions.current("lounge")
        assert inherited and inherited.media_key == "521" and inherited.offset_ms == 123
        assert project(room).rooms[0].remaining_episodes == 0
        await room.world.clock.advance(1200000)
        assert not room.sessions.current("lounge") and effects(room) == 4


@pytest.mark.parametrize("action", ["home", "leave", "off"])
async def test_j4_end_choices_affect_only_the_requested_device(
    tmp_path: Path, action: str
) -> None:
    async with home(tmp_path) as (house, _):
        room = house.room
        await defaults(house, end={"action": action, "delay_seconds": 1})
        await room.ingress.present("desk", "series")
        await room.world.clock.advance(871001)
        tv = room.televisions["lounge"]
        assert tv.tv.power == (action != "off")
        assert tv.shield.app == ("home" if action == "home" else "plex")
        assert [
            e.action
            for e in trace(room)
            if e.action in ("home", "off") and e.outcome == "attempt"
        ] == ([] if action == "leave" else [action])
        assert starts(room) == ["attempt", "accepted"] and not room.sessions.current(
            "lounge"
        )
