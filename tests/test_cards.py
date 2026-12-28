# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest
from sqlalchemy import Engine
from sqlalchemy.exc import IntegrityError

from beepcorn.app import create_app
from beepcorn.auth import issue_bootstrap_secret
from beepcorn.media_selector import MediaProgress, PlaybackSelection, select_episode
from beepcorn.playback_policy import PlaybackOverrides, PlaybackPolicy

CARDS = "/api/v1/cards"
MUTATION = {"X-Beepcorn-Request": "1"}
FILM = {
    "kind": "film",
    "server_id": "fixture-server",
    "media_key": "movie-123",
    "title": "Fixture Film",
}
SERIES = {
    "kind": "series",
    "server_id": "fixture-server",
    "media_key": "series-456",
    "title": "Fixture Series",
}


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@asynccontextmanager
async def card_client(
    data_dir: Path,
) -> AsyncIterator[tuple[httpx.AsyncClient, Engine]]:
    app = create_app(data_dir)
    transport = httpx.ASGITransport(app=app)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=transport, base_url="https://beepcorn.test"
        ) as client,
    ):
        yield client, app.state.database


async def claim(client: httpx.AsyncClient, engine: Engine) -> None:
    secret = issue_bootstrap_secret(engine)
    assert secret is not None
    response = await client.post(
        "/api/v1/auth/setup",
        json={"bootstrap_secret": secret, "mode": "disabled"},
        headers=MUTATION,
    )
    assert response.status_code == 204


@pytest.mark.anyio
async def test_saved_card_overrides_drive_episode_selection(tmp_path: Path) -> None:
    async with card_client(tmp_path) as (client, engine):
        await claim(client, engine)
        created = await client.post(
            CARDS,
            json={
                "target": SERIES,
                "playback_overrides": {"episode_limit": 3, "exhaustion": "stop"},
            },
            headers=MUTATION,
        )
        assert created.status_code == 201
        card_id = created.json()["id"]

    async with card_client(tmp_path) as (client, _):
        saved = await client.get(f"{CARDS}/{card_id}")
        assert saved.status_code == 200
        overrides = PlaybackOverrides.model_validate(saved.json()["playback_overrides"])
        progress = MediaProgress("episode-1", position_ms=12_000, duration_ms=24_000)
        assert select_episode(
            [MediaProgress("earlier-unwatched"), progress],
            PlaybackPolicy(),
            overrides,
            choose=lambda keys: keys[0],
        ) == PlaybackSelection("episode-1", 12_000, 3)
        assert (
            select_episode(
                [MediaProgress("episode-1", watched=True)],
                PlaybackPolicy(),
                overrides,
                choose=lambda keys: keys[0],
            )
            is None
        )


@pytest.mark.anyio
async def test_card_lifecycle_keeps_designs_immutable_and_print_state_separate(
    tmp_path: Path,
) -> None:
    async with card_client(tmp_path) as (client, engine):
        assert (await client.get(CARDS)).status_code == 403
        await claim(client, engine)
        assert (await client.post(CARDS, json={"target": FILM})).status_code == 403
        response = await client.post(
            CARDS,
            json={"target": FILM, "playback_overrides": {"film_start": "resume"}},
            headers=MUTATION,
        )
        assert response.status_code == 201
        card = response.json()
        assert card["target"] == FILM
        assert card["playback_overrides"]["film_start"] == "resume"
        card_url = f"{CARDS}/{card['id']}"
        design_url = f"{card_url}/design-revisions"
        original = card["current_design"]
        assert original == {
            "revision": 1,
            "design": {"template": "borderless", "template_version": 1, "crop": "fill"},
            "printed": False,
        }

        response = await client.put(
            f"{design_url}/1/print-state", json={"printed": True}, headers=MUTATION
        )
        assert response.status_code == 200
        printed_original = response.json()
        assert printed_original == original | {"printed": True}

        response = await client.post(
            design_url, json={"template": "framed", "crop": "fit"}, headers=MUTATION
        )
        assert response.status_code == 201
        latest = response.json()
        assert latest == {
            "revision": 2,
            "design": {"template": "framed", "template_version": 1, "crop": "fit"},
            "printed": False,
        }
        assert (await client.get(design_url)).json() == [printed_original, latest]

        response = await client.patch(
            card_url,
            json={"playback_overrides": {"episode_limit": 2}},
            headers=MUTATION,
        )
        assert response.status_code == 200
        assert response.json()["playback_overrides"] == {
            "film_start": None,
            "exhaustion": None,
            "episode_limit": 2,
        }
        assert (
            await client.patch(
                card_url,
                json={"target": SERIES, "playback_overrides": None},
                headers=MUTATION,
            )
        ).status_code == 422

    async with card_client(tmp_path) as (client, engine):
        response = await client.get(card_url)
        assert response.status_code == 200
        assert response.json()["target"] == FILM
        assert response.json()["current_design"] == latest
        assert response.json()["playback_overrides"]["episode_limit"] == 2
        assert (await client.get(design_url)).json() == [printed_original, latest]
        response = await client.patch(
            card_url, json={"playback_overrides": None}, headers=MUTATION
        )
        assert response.status_code == 200
        assert response.json()["playback_overrides"]["episode_limit"] is None
        response = await client.put(
            f"{design_url}/1/print-state", json={"printed": False}, headers=MUTATION
        )
        assert response.status_code == 200
        assert response.json() == original
        assert (
            await client.put(
                f"{design_url}/2/print-state", json={"printed": True}, headers=MUTATION
            )
        ).status_code == 200
        assert (await client.delete(card_url, headers=MUTATION)).status_code == 204
        assert (await client.get(card_url)).status_code == 404
        assert (await client.get(design_url)).status_code == 404
        with engine.connect() as connection:
            for table in ("card_design_revision", "card_print_state"):
                assert (
                    connection.exec_driver_sql(
                        f"SELECT COUNT(*) FROM {table}"
                    ).scalar_one()
                    == 0
                )
        response = await client.post(CARDS, json={"target": FILM}, headers=MUTATION)
        assert response.status_code == 201
        assert response.json()["id"] != card["id"]


@pytest.mark.anyio
async def test_batch_selection_preserves_order_and_validates_every_item(
    tmp_path: Path,
) -> None:
    async with card_client(tmp_path) as (client, engine):
        await claim(client, engine)
        invalid = await client.post(
            f"{CARDS}/batch",
            json={
                "cards": [
                    {"target": FILM},
                    {"target": SERIES, "playback_overrides": {"episode_limit": 0}},
                ]
            },
            headers=MUTATION,
        )
        assert invalid.status_code == 422
        unsupported_version = await client.post(
            CARDS,
            json={"target": FILM, "design": {"template_version": 2}},
            headers=MUTATION,
        )
        assert unsupported_version.status_code == 422
        assert (await client.get(CARDS)).json() == []

        response = await client.post(
            f"{CARDS}/batch",
            json={
                "cards": [
                    {
                        "target": SERIES,
                        "playback_overrides": {
                            "exhaustion": "stop",
                            "episode_limit": 2,
                        },
                    },
                    {"target": FILM},
                    {"target": SERIES},
                ]
            },
            headers=MUTATION,
        )
        assert response.status_code == 201
        cards = response.json()
        assert [card["target"] for card in cards] == [SERIES, FILM, SERIES]
        assert len({card["id"] for card in cards}) == 3
        assert cards[0]["playback_overrides"]["exhaustion"] == "stop"
        assert cards[0]["playback_overrides"]["episode_limit"] == 2
        assert (await client.get(CARDS)).json() == cards
        assert (await client.get(CARDS, params={"limit": 1, "offset": 1})).json() == [
            cards[1]
        ]
        oversized = 2**63
        assert (await client.get(f"{CARDS}/{oversized}")).status_code == 422
        assert (
            await client.get(CARDS, params={"offset": oversized})
        ).status_code == 422


@pytest.mark.anyio
async def test_batch_accepts_catalogue_title_length_without_truncating(
    tmp_path: Path,
) -> None:
    title = "界" * 1024
    async with card_client(tmp_path) as (client, engine):
        await claim(client, engine)
        response = await client.post(
            f"{CARDS}/batch",
            json={"cards": [{"target": FILM | {"title": title}}]},
            headers=MUTATION,
        )
        assert response.status_code == 201
        assert response.json()[0]["target"]["title"] == title

        oversized = await client.post(
            f"{CARDS}/batch",
            json={"cards": [{"target": FILM | {"title": title + "界"}}]},
            headers=MUTATION,
        )
        assert oversized.status_code == 422
        assert (await client.get(CARDS)).json() == response.json()


@pytest.mark.anyio
async def test_card_filters_use_literal_title_and_current_print_state_before_paging(
    tmp_path: Path,
) -> None:
    async with card_client(tmp_path) as (client, engine):
        await claim(client, engine)
        created = await client.post(
            f"{CARDS}/batch",
            json={
                "cards": [
                    {"target": FILM},
                    {"target": FILM | {"title": "Straße 100%_ First"}},
                    {"target": SERIES | {"title": "STRASSE 100%_ Series"}},
                    {"target": FILM | {"title": "STRASSE 100%_ Second"}},
                    {"target": FILM | {"title": "STRASSE 100XY Decoy"}},
                ]
            },
            headers=MUTATION,
        )
        assert created.status_code == 201
        records = created.json()
        _, first, series, second, _ = records
        for card in (first, second):
            response = await client.put(
                f"{CARDS}/{card['id']}/design-revisions/1/print-state",
                json={"printed": True},
                headers=MUTATION,
            )
            assert response.status_code == 200
        revision = await client.post(
            f"{CARDS}/{first['id']}/design-revisions",
            json={"template": "framed"},
            headers=MUTATION,
        )
        assert revision.status_code == 201

        unfiltered = await client.get(CARDS, params={"q": "  "})
        assert [card["id"] for card in unfiltered.json()] == [
            card["id"] for card in records
        ]
        matches = {"q": "  strasse 100%_  "}
        films = matches | {"kind": "film"}
        page = await client.get(CARDS, params=films | {"limit": 1, "offset": 1})
        assert [card["id"] for card in page.json()] == [second["id"]]
        unprinted = await client.get(CARDS, params=films | {"printed": False})
        assert [card["id"] for card in unprinted.json()] == [first["id"]]
        assert unprinted.json()[0]["current_design"]["revision"] == 2
        done = await client.get(CARDS, params=films | {"printed": True})
        assert [card["id"] for card in done.json()] == [second["id"]]
        shows = await client.get(CARDS, params=matches | {"kind": "series"})
        assert [card["id"] for card in shows.json()] == [series["id"]]
        for invalid in ({"q": "x" * 201}, {"kind": "episode"}, {"printed": "maybe"}):
            assert (await client.get(CARDS, params=invalid)).status_code == 422


@pytest.mark.anyio
async def test_batch_rolls_back_if_a_later_write_fails(tmp_path: Path) -> None:
    async with card_client(tmp_path) as (client, engine):
        await claim(client, engine)
        with engine.begin() as connection:
            connection.exec_driver_sql(
                """
                CREATE TRIGGER fail_series_insert BEFORE INSERT ON card
                WHEN NEW.kind = 'series'
                BEGIN SELECT RAISE(ABORT, 'fixture write failure'); END
                """
            )
        with pytest.raises(IntegrityError):
            await client.post(
                f"{CARDS}/batch",
                json={"cards": [{"target": FILM}, {"target": SERIES}]},
                headers=MUTATION,
            )
        assert (await client.get(CARDS)).json() == []


@pytest.mark.anyio
async def test_concurrent_designs_get_distinct_revisions_and_missing_revisions_fail(
    tmp_path: Path,
) -> None:
    async with card_client(tmp_path) as (client, engine):
        await claim(client, engine)
        response = await client.post(CARDS, json={"target": FILM}, headers=MUTATION)
        assert response.status_code == 201
        design_url = f"{CARDS}/{response.json()['id']}/design-revisions"
        responses = await asyncio.gather(
            client.post(design_url, json={"template": "framed"}, headers=MUTATION),
            client.post(design_url, json={"template": "branded"}, headers=MUTATION),
        )
        assert all(response.status_code == 201 for response in responses)
        assert sorted(response.json()["revision"] for response in responses) == [2, 3]
        history = (await client.get(design_url)).json()
        assert [entry["revision"] for entry in history] == [1, 2, 3]
        assert {entry["design"]["template"] for entry in history} == {
            "borderless",
            "framed",
            "branded",
        }
        response = await client.put(
            f"{design_url}/4/print-state", json={"printed": True}, headers=MUTATION
        )
        assert response.status_code == 404
        assert (await client.get(design_url)).json() == history
