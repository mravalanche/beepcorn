# SPDX-License-Identifier: AGPL-3.0-only

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from beepcorn.playback_policy import (
    PlaybackOverrides,
    PlaybackPolicy,
    resolve_playback_policy,
)


@dataclass(frozen=True, slots=True)
class MediaProgress:
    """Progress for one profile, with offsets in milliseconds and Unix watch time."""

    media_key: str
    position_ms: int = 0
    duration_ms: int | None = None
    watched: bool = False
    last_watched_at: int | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.media_key, str) or not self.media_key.strip():
            raise ValueError("A media key is required.")
        if type(self.position_ms) is not int or self.position_ms < 0:
            raise ValueError("Playback position must be a nonnegative integer.")
        if self.duration_ms is not None:
            if type(self.duration_ms) is not int or self.duration_ms <= 0:
                raise ValueError("Media duration must be a positive integer.")
            if self.position_ms > self.duration_ms:
                raise ValueError("Playback position exceeds the media duration.")
        if self.last_watched_at is not None and (
            type(self.last_watched_at) is not int or self.last_watched_at < 0
        ):
            raise ValueError("Last watched time must be a nonnegative Unix timestamp.")
        if type(self.watched) is not bool:
            raise ValueError("Watched status must be a boolean.")

    @property
    def completed(self) -> bool:
        return self.watched or self.position_ms == self.duration_ms

    @property
    def resume_offset(self) -> int:
        # A watched flag may be from a previous viewing. Keep an unfinished rewatch.
        return 0 if self.position_ms == self.duration_ms else self.position_ms


@dataclass(frozen=True, slots=True)
class PlaybackSelection:
    """One item to play, with a total session budget that includes this episode."""

    media_key: str
    offset_ms: int
    episode_budget: int | None = None


def select_film(
    film: MediaProgress,
    defaults: PlaybackPolicy,
    overrides: PlaybackOverrides | None = None,
) -> PlaybackSelection:
    policy = resolve_playback_policy(defaults, overrides)
    offset = film.resume_offset if policy.film_start == "resume" else 0
    return PlaybackSelection(film.media_key, offset)


def select_episode(
    episodes: Sequence[MediaProgress],
    defaults: PlaybackPolicy,
    overrides: PlaybackOverrides | None = None,
    *,
    choose: Callable[[tuple[str, ...]], str],
    last_played_key: str | None = None,
) -> PlaybackSelection | None:
    """Select one item from Plex-ordered progress, using choose only for random fallback."""
    keys = tuple(episode.media_key for episode in episodes)
    if len(set(keys)) != len(keys):
        raise ValueError("Episode media keys must be unique.")

    policy = resolve_playback_policy(defaults, overrides)
    for episode in episodes:
        offset = episode.resume_offset
        if offset:
            return PlaybackSelection(episode.media_key, offset, policy.episode_limit)
    for episode in episodes:
        if not episode.completed:
            return PlaybackSelection(episode.media_key, 0, policy.episode_limit)

    if not episodes or policy.exhaustion == "stop":
        return None
    if policy.exhaustion == "least_recently_watched":
        # Treat missing history as older than a recorded view; ties keep Plex order.
        oldest = min(
            episodes,
            key=lambda episode: (
                episode.last_watched_at if episode.last_watched_at is not None else -1
            ),
        )
        return PlaybackSelection(oldest.media_key, 0, policy.episode_limit)

    if last_played_key is None:
        most_recent = max(
            episodes,
            key=lambda episode: (
                episode.last_watched_at if episode.last_watched_at is not None else -1
            ),
        )
        if most_recent.last_watched_at is not None:
            last_played_key = most_recent.media_key
    candidates = tuple(key for key in keys if key != last_played_key) or keys
    selected = choose(candidates)
    if selected not in candidates:
        raise ValueError("The chooser must select an eligible episode.")
    return PlaybackSelection(selected, 0, policy.episode_limit)
