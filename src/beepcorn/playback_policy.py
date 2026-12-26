# SPDX-License-Identifier: AGPL-3.0-only

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

FilmStart = Literal["start", "resume"]
ExhaustionMode = Literal["random", "least_recently_watched", "stop"]
EpisodeLimit = Annotated[int, Field(strict=True, gt=0)]


class PlaybackPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    film_start: FilmStart = "start"
    exhaustion: ExhaustionMode = "random"
    episode_limit: EpisodeLimit = 1


class PlaybackOverrides(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    film_start: FilmStart | None = None
    exhaustion: ExhaustionMode | None = None
    episode_limit: EpisodeLimit | None = None


def resolve_playback_policy(
    defaults: PlaybackPolicy, overrides: PlaybackOverrides | None
) -> PlaybackPolicy:
    if overrides is None:
        return defaults
    return PlaybackPolicy(
        film_start=overrides.film_start or defaults.film_start,
        exhaustion=overrides.exhaustion or defaults.exhaustion,
        episode_limit=overrides.episode_limit or defaults.episode_limit,
    )
