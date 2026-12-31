# SPDX-License-Identifier: AGPL-3.0-only

from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image, UnidentifiedImageError

from beepcorn.media_selector import select_episode
from beepcorn.playback_policy import PlaybackPolicy
from dev.living_room.library import LIBRARIES, PROFILES, SERVER, Library, poster_png

ATLAS = Path(__file__).parents[2] / "frontend/public/assets/fixture-posters.webp"


def test_external_inventory_is_independent_of_setup() -> None:
    clean, family = Library(), Library("family")
    assert (clean.version, family.version) == ("clean@1", "family@1")
    assert SERVER.id == "room-server-1"
    assert [section.kind for section in LIBRARIES] == ["film", "series"]
    keys: list[str] = []
    for section in LIBRARIES:
        for offset in range(0, clean.count(section.id), 100):
            page = clean.page(section.id, offset)
            assert page == family.page(section.id, offset)
            for item in page:
                assert item.kind == section.kind and item.library_id == section.id
                assert clean.by_alias(item.alias) == item
                keys.append(item.rating_key)
                for season in item.seasons or ():
                    keys.append(season.rating_key)
                    keys.extend(episode.rating_key for episode in season.episodes)
    assert len(set(keys)) == len(keys)
    assert all(key.isascii() and key.isdecimal() for key in keys)
    boat, remake, sequel = (
        clean.by_alias(alias) for alias in ("boat", "remake", "sequel")
    )
    assert boat.title == remake.title != sequel.title
    assert boat.year != remake.year and boat.guid != remake.guid
    assert sequel.title.startswith(boat.title)


def test_profile_histories_and_plex_order() -> None:
    library = Library()
    assert PROFILES["restricted"].restricted
    assert len({profile.id for profile in PROFILES.values()}) == len(PROFILES)
    series = library.by_alias("series")
    assert series.seasons
    assert [(s.number, e.number) for s in series.seasons for e in s.episodes] == [
        (1, 1),
        (1, 3),
        (2, 1),
        (2, 2),
    ]
    alex = library.progress("701", series.rating_key)
    sam = library.progress("702", series.rating_key)
    assert [row.media_key for row in alex] == ["515", "511", "521", "522"]
    assert alex[0].watched and alex[1].position_ms == 330_000
    assert sam[0].position_ms == 105_000 and not sam[0].watched
    assert library.progress("701", "42")[0].position_ms == 355_000
    assert library.progress("702", "42")[0].watched
    assert all(
        not row.watched and row.position_ms == 0
        for row in library.progress("700", "50")
    )
    assert library.progress("701", "60") == ()
    exhausted = library.progress("701", "70")
    assert exhausted and all(row.watched and not row.resume_offset for row in exhausted)
    assert [
        row.media_key
        for row in sorted(exhausted, key=lambda row: row.last_watched_at or 0)
    ] == ["712", "711", "713"]

    rewatch = library.progress("701", "80")
    assert not rewatch[0].watched and rewatch[1].watched
    selection = select_episode(rewatch, PlaybackPolicy(), choose=lambda keys: keys[0])
    assert selection and (selection.media_key, selection.offset_ms) == ("812", 90_000)
    with pytest.raises(KeyError):
        library.progress("unknown", "42")


def test_poster_versions_and_corruption() -> None:
    library = Library()
    art = [poster_png(ATLAS, version) for version in range(1, 7)]
    assert len(set(art)) == 6
    for raw in art:
        with Image.open(BytesIO(raw)) as image:
            assert image.format == "PNG" and image.width * 3 == image.height * 2
            image.verify()
    assert not library.by_alias("missing-art").posters
    with pytest.raises(UnidentifiedImageError):
        Image.open(BytesIO(poster_png(ATLAS, library.by_alias("bad-art").posters[0])))
    for version in (0, 7, True):
        with pytest.raises(ValueError):
            poster_png(ATLAS, version)


def test_reappearance_preserves_identity_and_history() -> None:
    library = Library()
    before = library.by_alias("film")
    history = library.progress("701", "42")
    library.rename("42", "Midnight to the North")
    library.set_artwork("42", "replaced")
    library.set_available("42", False)
    assert library.count("1") == 100 and before not in library.page("1", 0)
    with pytest.raises(KeyError):
        library.by_alias("film")
    with pytest.raises(KeyError):
        library.progress("701", "42")
    library.set_available("42", True)
    after = library.by_alias("film")
    assert after.title == "Midnight to the North"
    assert after.rating_key == before.rating_key and after.guid == before.guid
    assert set(before.posters).isdisjoint(after.posters)
    assert library.progress("701", "42") == history
    assert Library().by_alias("film") == before


def test_pages_cover_101_and_large_library_without_materialising_previous_pages() -> (
    None
):
    class CountingLibrary(Library):
        reads = 0

        def title(self, rating_key: str):
            self.reads += 1
            return super().title(rating_key)

    small = Library()
    assert len(small.page("1", 0)) == 100 and len(small.page("1", 100)) == 1
    assert small.page("1", 101) == ()
    large = CountingLibrary(film_count=10_000)
    assert large.reads == 0
    assert large.page("1", 9999)[0].rating_key == "19992"
    assert large.reads < 10
    assert large.page("1", 0) == small.page("1", 0)
    assert large.page("1", 10_000) == ()


def test_removed_keys_leave_no_pagination_gaps() -> None:
    library = Library()
    original = library.page("1", 0) + library.page("1", 100)
    missing = {"43", "10000", "10012", "10013", "10093"}
    for key in missing:
        library.set_available(key, False)
    library.set_available("50", False)
    expected = tuple(item for item in original if item.rating_key not in missing)
    assert library.count("1") == len(expected)
    assert library.count("2") == 3
    for offset in range(len(expected) + 1):
        assert library.page("1", offset, 3) == expected[offset : offset + 3]


def test_invalid_inventory_bounds_and_keys() -> None:
    for size in (True, 0, 10_001, 100_001):
        with pytest.raises(ValueError):
            Library(film_count=size)
    library = Library()
    for offset, limit in [(-1, 1), (0, 101), (0, 0), (True, 1), (1, False)]:
        with pytest.raises(ValueError):
            library.page("1", offset, limit)
    for key in ("0", "042", "１００００", "10094", "50000", ""):
        with pytest.raises(KeyError):
            library.set_available(key, True)
    for alias in ("unknown", "archive-00", "archive-94"):
        with pytest.raises(KeyError):
            library.by_alias(alias)
    for text in (" ", "a" * 1025, "title\n"):
        with pytest.raises(ValueError):
            library.rename("42", text)
    with pytest.raises(KeyError):
        library.page("3", 0)


def test_missing_episode_keeps_season_and_returns_with_progress() -> None:
    library = Library()
    earlier = library.progress("701", "50")
    library.set_available("511", False)
    library.rename("50", "Lantern Trail")
    library.set_artwork("50", "replaced")
    assert library.count("2") == 4
    assert library.progress("701", "50") == (earlier[0], *earlier[2:])
    for episode in earlier:
        library.set_available(episode.media_key, False)
    assert library.progress("701", "50") == ()
    assert len(library.title("50").seasons or ()) == 2
    for episode in earlier:
        library.set_available(episode.media_key, True)
    assert library.progress("701", "50") == earlier
    assert library.title("50").title == "Lantern Trail"


def test_large_library_last_page_art_and_duration_survive_removal() -> None:
    library = Library(film_count=10_000)
    last = library.page("1", 9900)
    assert len(last) == 100
    for item in last:
        assert (
            item.duration_ms
            == library.progress("701", item.rating_key)[0].duration_ms
            == 5_400_000
        )
        assert len(item.posters) == 2 and all(1 <= index <= 6 for index in item.posters)
    selected = last[-1]
    before = poster_png(ATLAS, selected.posters[0])
    library.set_available(selected.rating_key, False)
    assert library.page("1", 9900) == last[:-1]
    library.set_available(selected.rating_key, True)
    assert library.page("1", 9900) == last
    assert poster_png(ATLAS, library.title(selected.rating_key).posters[0]) == before
