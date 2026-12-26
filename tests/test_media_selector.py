# SPDX-License-Identifier: AGPL-3.0-only

import pytest

from beepcorn.media_selector import (
    MediaProgress,
    PlaybackSelection,
    select_episode,
    select_film,
)
from beepcorn.playback_policy import PlaybackOverrides, PlaybackPolicy


def unexpected_choice(_: tuple[str, ...]) -> str:
    pytest.fail("Random selection should only be used for exhausted series.")


def test_film_starts_over_unless_policy_requests_resume() -> None:
    film = MediaProgress("film", position_ms=8_000, duration_ms=20_000)

    assert select_film(film, PlaybackPolicy()) == PlaybackSelection("film", 0)
    assert select_film(film, PlaybackPolicy(film_start="resume")) == PlaybackSelection(
        "film", 8_000
    )
    assert select_film(
        film, PlaybackPolicy(film_start="resume"), PlaybackOverrides(film_start="start")
    ) == PlaybackSelection("film", 0)


def test_finished_film_resumes_from_the_start() -> None:
    film = MediaProgress("film", position_ms=20_000, duration_ms=20_000)
    assert select_film(
        film, PlaybackPolicy(), PlaybackOverrides(film_start="resume")
    ) == PlaybackSelection("film", 0)


def test_series_resumes_unfinished_episode_before_unwatched_and_preserves_budget() -> (
    None
):
    episodes = [
        MediaProgress("first-unwatched"),
        MediaProgress("earlier-rewatch", position_ms=9_000, watched=True),
        MediaProgress("later-unfinished", position_ms=4_200),
    ]
    defaults = PlaybackPolicy(episode_limit=6)
    overrides = PlaybackOverrides(episode_limit=3, exhaustion="stop")

    assert select_episode(
        episodes, defaults, overrides, choose=unexpected_choice
    ) == PlaybackSelection("earlier-rewatch", 9_000, 3)
    assert select_episode(
        episodes, PlaybackPolicy(), choose=unexpected_choice
    ) == PlaybackSelection("earlier-rewatch", 9_000, 1)


def test_series_uses_plex_order_after_skipping_completed_episodes() -> None:
    episodes = [
        MediaProgress("watched", watched=True),
        MediaProgress("at-end", position_ms=30_000, duration_ms=30_000),
        MediaProgress("episode-20"),
        MediaProgress("episode-3"),
    ]
    assert select_episode(
        episodes, PlaybackPolicy(), choose=unexpected_choice
    ) == PlaybackSelection("episode-20", 0, 1)


def test_exhaustion_can_stop_and_an_empty_series_returns_none() -> None:
    overrides = PlaybackOverrides(exhaustion="stop")
    episodes = [MediaProgress("watched", watched=True)]

    assert (
        select_episode(episodes, PlaybackPolicy(), overrides, choose=unexpected_choice)
        is None
    )
    assert select_episode([], PlaybackPolicy(), choose=unexpected_choice) is None


def test_least_recent_exhaustion_uses_plex_order_for_ties() -> None:
    episodes = [
        MediaProgress("recent", watched=True, last_watched_at=90),
        MediaProgress("older-first", watched=True, last_watched_at=10),
        MediaProgress("older-second", watched=True, last_watched_at=10),
    ]
    policy = PlaybackPolicy(exhaustion="least_recently_watched")
    assert select_episode(
        episodes, policy, choose=unexpected_choice
    ) == PlaybackSelection("older-first", 0, 1)
    assert select_episode(
        [*episodes, MediaProgress("unknown-age", watched=True)],
        policy,
        choose=unexpected_choice,
    ) == PlaybackSelection("unknown-age", 0, 1)


def test_random_exhaustion_avoids_last_played_and_infers_recent_history() -> None:
    episodes = [
        MediaProgress("episode-1", watched=True, last_watched_at=90),
        MediaProgress("episode-2", watched=True, last_watched_at=80),
        MediaProgress("episode-3", watched=True),
    ]

    def choose_after_history(eligible: tuple[str, ...]) -> str:
        assert eligible == ("episode-2", "episode-3")
        return "episode-3"

    def choose_after_explicit_hint(eligible: tuple[str, ...]) -> str:
        assert eligible == ("episode-1", "episode-3")
        return "episode-1"

    assert select_episode(
        episodes, PlaybackPolicy(), choose=choose_after_history
    ) == PlaybackSelection("episode-3", 0, 1)
    assert select_episode(
        episodes,
        PlaybackPolicy(exhaustion="stop"),
        PlaybackOverrides(exhaustion="random"),
        choose=choose_after_explicit_hint,
        last_played_key="episode-2",
    ) == PlaybackSelection("episode-1", 0, 1)


def test_exhausted_single_episode_can_repeat_when_no_alternative_exists() -> None:
    episode = MediaProgress("only-episode", watched=True)
    assert select_episode(
        [episode],
        PlaybackPolicy(),
        choose=lambda eligible: eligible[0],
        last_played_key="only-episode",
    ) == PlaybackSelection("only-episode", 0, 1)


def test_invalid_chooser_and_duplicate_keys_are_rejected() -> None:
    episode = MediaProgress("watched", watched=True)
    with pytest.raises(ValueError, match="eligible"):
        select_episode([episode], PlaybackPolicy(), choose=lambda _: "invalid")
    with pytest.raises(ValueError, match="unique"):
        select_episode([episode, episode], PlaybackPolicy(), choose=unexpected_choice)


def test_invalid_progress_cannot_produce_a_selection() -> None:
    with pytest.raises(ValueError, match="media key"):
        MediaProgress(" ")
    with pytest.raises(ValueError, match="nonnegative"):
        MediaProgress("episode", position_ms=-1)
    with pytest.raises(ValueError, match="positive"):
        MediaProgress("episode", duration_ms=0)
    with pytest.raises(ValueError, match="exceeds"):
        MediaProgress("episode", position_ms=12, duration_ms=11)
    with pytest.raises(ValueError, match="Last watched"):
        MediaProgress("episode", last_watched_at=-1)
