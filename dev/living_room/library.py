# SPDX-License-Identifier: AGPL-3.0-only
"""Fictional Plex inventory and initial histories for clean@1 and family@1.

Both start with the same external library. Family adds saved Beepcorn state
via the application. Keys, watch times and poster indices are fixed data, so
the scenario seed cannot change the identity of a saved item.

Poster source: the six original fictional illustrations in Beepcorn's
frontend/public/assets/fixture-posters.webp. design/DESIGN.md records the
image tool and prompt (no numeric generation seed recorded). Pillow only
extracts a fixed tile, with no randomisation or external artwork. Retain the
project's notices and LICENSING.md with the atlas and this AGPL-3.0-only code.
"""

from dataclasses import dataclass, replace
from io import BytesIO
from pathlib import Path
from typing import Literal

from PIL import Image

from beepcorn.media_selector import MediaProgress
from beepcorn.plex import PlexLibrary, PlexServer

SERVER = PlexServer("room-server-1", "Lantern", ("https://lantern.example.test:32400",))
LIBRARIES = (PlexLibrary("1", "Films", "film"), PlexLibrary("2", "Series", "series"))


@dataclass(frozen=True, slots=True)
class Profile:
    id: str
    name: str
    restricted: bool = False


PROFILES = {
    "account": Profile("700", "Catalogue"),
    "alex": Profile("701", "Alex"),
    "sam": Profile("702", "Sam"),
    "restricted": Profile("703", "Robin", restricted=True),
}


@dataclass(frozen=True, slots=True)
class Episode:
    rating_key: str
    number: int
    title: str
    duration_ms: int = 1_200_000


@dataclass(frozen=True, slots=True)
class Season:
    rating_key: str
    number: int
    episodes: tuple[Episode, ...]


Artwork = Literal["original", "replaced", "missing", "malformed"]


@dataclass(frozen=True, slots=True)
class Title:
    rating_key: str
    alias: str
    title: str
    year: int
    tile: int
    artwork: Artwork = "original"
    # A film has no seasons. An empty series has an empty tuple.
    seasons: tuple[Season, ...] | None = None

    @property
    def kind(self) -> Literal["film", "series"]:
        return "film" if self.seasons is None else "series"

    @property
    def library_id(self) -> str:
        return "1" if self.seasons is None else "2"

    @property
    def duration_ms(self) -> int | None:
        return 5_400_000 if self.seasons is None else None

    @property
    def guid(self) -> str:
        return f"plex://{self.kind}/{self.rating_key}"

    @property
    def posters(self) -> tuple[int, ...]:
        """Plex-local numeric versions, selected first. Old versions disappear."""
        if self.artwork == "missing":
            return ()
        if self.artwork == "malformed":
            return (9,)
        if self.artwork == "replaced":
            return ((self.tile + 2) % 6 + 1, (self.tile + 3) % 6 + 1)
        return (self.tile + 1, (self.tile + 1) % 6 + 1)


def poster_png(atlas: Path, version: int) -> bytes:
    """Use a trusted local atlas path and a version advertised by the title."""
    if type(version) is not int:
        raise ValueError("Invalid poster version")
    if version == 9:
        return b"truncated fixture artwork"
    if not 1 <= version <= 6:
        raise ValueError("Unknown poster version")
    row, column = divmod(version - 1, 3)
    with Image.open(atlas) as image, BytesIO() as buffer:
        w, h = image.width // 3, image.height // 2
        image.crop((w * column, h * row, w * (column + 1), h * (row + 1))).save(
            buffer, format="PNG"
        )
        return buffer.getvalue()


_FILMS = (
    Title("42", "film", "The Midnight Line", 2026, 0),
    Title("43", "boat", "Beyond the Sound", 2012, 1),
    Title("44", "remake", "Beyond the Sound", 2025, 4),
    Title("45", "sequel", "Beyond the Sounds", 2026, 3),
    Title("46", "missing-art", "Fog at Dawn", 2020, 1, "missing"),
    Title("47", "bad-art", "The Torn Map", 2021, 5, "malformed"),
    Title("48", "new-art", "A Window on Saturn", 2019, 2, "replaced"),
)
_SERIES = (
    Title(
        "50",
        "series",
        "The Lantern Trail",
        2022,
        5,
        seasons=(
            Season(
                "510",
                1,
                (Episode("515", 1, "The Crossing"), Episode("511", 3, "Into the Mist")),
            ),
            Season(
                "520", 2, (Episode("521", 1, "Two Lights"), Episode("522", 2, "Home"))
            ),
        ),
    ),
    Title("60", "empty", "Orchard in Orbit", 2027, 2, seasons=()),
    Title(
        "70",
        "exhausted",
        "Rooftop Patrol",
        2024,
        3,
        seasons=(
            Season(
                "710",
                1,
                (
                    Episode("711", 1, "On the Tiles"),
                    Episode("712", 2, "Lemon Grove"),
                    Episode("713", 3, "Sunset"),
                ),
            ),
        ),
    ),
    Title(
        "80",
        "rewatch",
        "A Pocket of Stars",
        2021,
        4,
        seasons=(
            Season(
                "810",
                1,
                (Episode("811", 1, "First Light"), Episode("812", 2, "The Comet")),
            ),
        ),
    ),
)

_EPISODE_KEYS = frozenset(
    episode.rating_key
    for series in _SERIES
    for season in series.seasons or ()
    for episode in season.episodes
)

# Position, previous completed watch (Unix seconds). An unfinished rewatch
# keeps its previous watch. No player state or Beepcorn selection lives here.
_HISTORY = {
    ("701", "42"): (355_000, None),
    ("701", "515"): (1_200_000, 1_700_000_000),
    ("701", "511"): (330_000, None),
    ("701", "711"): (1_200_000, 1_700_020_000),
    ("701", "712"): (1_200_000, 1_700_010_000),
    ("701", "713"): (1_200_000, 1_700_030_000),
    ("701", "812"): (90_000, 1_700_040_000),
    ("702", "515"): (105_000, None),
    ("702", "42"): (0, 1_700_050_000),
}


class Library:
    """A sparse overlay on fixed fixtures, with generated films paged on demand."""

    def __init__(
        self, fixture: Literal["clean", "family"] = "clean", *, film_count: int = 101
    ) -> None:
        if fixture not in ("clean", "family"):
            raise ValueError("Unknown fixture")
        if type(film_count) is not int or not len(_FILMS) <= film_count <= 10_000:
            raise ValueError("Invalid film count")
        self.version = f"{fixture}@1"
        self.film_count = film_count
        self._named = {item.rating_key: item for item in (*_FILMS, *_SERIES)}
        self._changes: dict[str, Title] = {}
        self._missing: set[str] = set()
        self._missing_episodes: set[str] = set()

    def changes(self) -> tuple[tuple[tuple[str, str, Artwork], ...], tuple[str, ...]]:
        """Return the sparse inventory overlay, including hidden titles."""
        return (
            tuple(
                (key, item.title, item.artwork) for key, item in self._changes.items()
            ),
            tuple(sorted(self._missing | self._missing_episodes)),
        )

    def _lookup(self, key: str) -> Title:
        if key in self._changes:
            return self._changes[key]
        if key in self._named:
            return self._named[key]
        if len(key) == 5 and key.isascii() and key.isdecimal():
            index = int(key) - 10_000
            if 0 <= index < self.film_count - len(_FILMS):
                return Title(
                    key,
                    f"archive-{index}",
                    f"Archive voyage {index:04}",
                    2000 + index % 27,
                    index % 6,
                )
        raise KeyError("Unknown title")

    def title(self, rating_key: str) -> Title:
        item = self._available_title(rating_key)
        if not self._missing_episodes or not item.seasons:
            return item
        return replace(
            item,
            seasons=tuple(
                replace(
                    season,
                    episodes=tuple(
                        episode
                        for episode in season.episodes
                        if episode.rating_key not in self._missing_episodes
                    ),
                )
                for season in item.seasons
            ),
        )

    def by_alias(self, alias: str) -> Title:
        for item in self._named.values():
            if item.alias == alias:
                return self.title(item.rating_key)
        if alias.startswith("archive-"):
            suffix = alias.removeprefix("archive-")
            if 1 <= len(suffix) <= 4 and suffix.isascii() and suffix.isdecimal():
                item = self.title(str(10_000 + int(suffix)))
                if item.alias == alias:
                    return item
        raise KeyError("Unknown title alias")

    def count(self, library_id: str) -> int:
        size = {"1": self.film_count, "2": len(_SERIES)}[library_id]
        return size - sum(
            self._lookup(key).library_id == library_id for key in self._missing
        )

    def page(self, library_id: str, offset: int, limit: int = 100) -> tuple[Title, ...]:
        if (
            type(offset) is not int
            or offset < 0
            or type(limit) is not int
            or not 1 <= limit <= 100
        ):
            raise ValueError("Invalid page")
        if offset >= self.count(library_id):
            return ()
        fixed = _FILMS if library_id == "1" else _SERIES
        result = [
            self.title(item.rating_key)
            for item in fixed
            if item.rating_key not in self._missing
        ]
        if library_id == "2" or offset + limit <= len(result):
            return tuple(result[offset : offset + limit])

        # Skip whole generated ranges before the requested page, accounting
        # for holes. Never construct earlier pages or an array of 10,000 keys.
        start = max(0, offset - len(result))
        result = result[offset:]
        for key in sorted(self._missing):
            if len(key) == 5 and int(key) <= 10_000 + start:
                start += 1
        for index in range(start, self.film_count - len(_FILMS)):
            key = str(10_000 + index)
            if key not in self._missing:
                result.append(self.title(key))
                if len(result) == limit:
                    break
        return tuple(result)

    def _available_title(self, key: str) -> Title:
        # Keep the full season list even while some episodes are offline.
        if key in self._missing:
            raise KeyError("Title unavailable")
        return self._lookup(key)

    def rename(self, key: str, title: str) -> None:
        if not title.strip() or len(title) > 1024 or not title.isprintable():
            raise ValueError("Invalid title")
        self._changes[key] = replace(self._available_title(key), title=title)

    def set_artwork(self, key: str, artwork: Artwork) -> None:
        if artwork not in ("original", "replaced", "missing", "malformed"):
            raise ValueError("Invalid artwork")
        self._changes[key] = replace(self._available_title(key), artwork=artwork)

    def set_available(self, key: str, available: bool) -> None:
        if type(available) is not bool:
            raise ValueError("Invalid availability")
        if key in _EPISODE_KEYS:
            missing = self._missing_episodes
        else:
            self._lookup(key)
            missing = self._missing
        if available:
            missing.discard(key)
        else:
            missing.add(key)

    def progress(self, profile_id: str, title_key: str) -> tuple[MediaProgress, ...]:
        """Initial history only, in supplied Plex order, never preselected."""
        if not any(profile.id == profile_id for profile in PROFILES.values()):
            raise KeyError("Unknown profile")
        item = self.title(title_key)

        def initial(key: str, duration: int) -> MediaProgress:
            position, watched_at = _HISTORY.get((profile_id, key), (0, None))
            return MediaProgress(
                key, position, duration, watched_at is not None, watched_at
            )

        if item.seasons is None:
            assert item.duration_ms is not None
            return (initial(item.rating_key, item.duration_ms),)
        return tuple(
            initial(episode.rating_key, episode.duration_ms)
            for season in item.seasons
            for episode in season.episodes
        )
