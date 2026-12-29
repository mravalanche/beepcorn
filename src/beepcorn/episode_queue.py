# SPDX-License-Identifier: AGPL-3.0-only

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True, slots=True)
class EpisodeQueue:
    """Each grant is one episode. Only natural completion permits another."""

    remaining: int
    playing: bool = False
    closed: bool = False

    def __post_init__(self) -> None:
        if type(self.remaining) is not int or self.remaining < 0:
            raise ValueError("Invalid episode budget.")

    def start(self) -> "EpisodeQueue":
        if self.playing or self.closed or self.remaining == 0:
            raise ValueError("Unexpected episode start.")
        return EpisodeQueue(self.remaining - 1, playing=True)

    def finish(
        self, reason: Literal["completed", "stopped", "unknown"]
    ) -> "EpisodeQueue":
        if not self.playing:
            raise ValueError("No active episode.")
        return EpisodeQueue(
            self.remaining, closed=reason != "completed" or self.remaining == 0
        )
