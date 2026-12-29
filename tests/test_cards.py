# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from io import BytesIO
from pathlib import Path

import httpx
import pytest
from PIL import Image, PngImagePlugin
from sqlalchemy import Engine
from sqlalchemy.exc import IntegrityError

from beepcorn.app import create_app
from beepcorn.artwork import MAX_IMAGE_BYTES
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
            "design": {
                "template": "borderless",
                "template_version": 1,
                "crop": "fill",
                "font": "fredoka",
            },
            "printed": False,
            "has_artwork": False,
        }
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "UPDATE card_design_revision SET spec = json_remove(spec, '$.font') "
                "WHERE card_id = ? AND revision = 1",
                (card["id"],),
            )
        assert (await client.get(design_url)).json() == [original]

        response = await client.put(
            f"{design_url}/1/print-state", json={"printed": True}, headers=MUTATION
        )
        assert response.status_code == 200
        printed_original = response.json()
        assert printed_original == original | {"printed": True}

        response = await client.post(
            design_url,
            json={"template": "framed", "crop": "fit", "font": "dm-sans"},
            headers=MUTATION,
        )
        assert response.status_code == 201
        latest = response.json()
        assert latest == {
            "revision": 2,
            "design": {
                "template": "framed",
                "template_version": 1,
                "crop": "fit",
                "font": "dm-sans",
            },
            "printed": False,
            "has_artwork": False,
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


def artwork_fixture(colour: str) -> bytes:
    output = BytesIO()
    info = PngImagePlugin.PngInfo()
    info.add_text("Comment", "Fixture metadata to discard")
    Image.new("RGBA", (40, 60), colour).save(output, "PNG", pnginfo=info)
    return output.getvalue()


@pytest.mark.anyio
async def test_artwork_is_frozen_per_revision_and_available_after_restart(
    tmp_path: Path,
) -> None:
    async with card_client(tmp_path) as (client, engine):
        await claim(client, engine)
        created = await client.post(
            CARDS,
            json={"target": FILM, "design": {"template": "branded"}},
            headers=MUTATION,
        )
        base = f"{CARDS}/{created.json()['id']}"
        revisions = f"{base}/design-revisions"
        assert (await client.get(f"{revisions}/1/artwork")).status_code == 404
        red = artwork_fixture("red")
        denied = await client.post(f"{base}/artwork", content=red)
        assert denied.status_code == 403
        selected = await client.post(f"{base}/artwork", content=red, headers=MUTATION)
        assert selected.status_code == 201
        assert selected.json() == {
            "revision": 2,
            "design": {
                "template": "branded",
                "template_version": 1,
                "crop": "fill",
                "font": "fredoka",
            },
            "printed": False,
            "has_artwork": True,
        }
        rendered = await client.get(f"{revisions}/2/artwork")
        assert rendered.headers["content-type"] == "image/png"
        assert rendered.headers["x-content-type-options"] == "nosniff"
        with Image.open(BytesIO(rendered.content)) as image:
            assert image.size == (40, 60)
            assert image.getpixel((0, 0)) == (255, 0, 0, 255)
            assert "Comment" not in image.info

        revised = await client.post(revisions, json={"crop": "fit"}, headers=MUTATION)
        assert revised.json()["revision"] == 3
        assert (await client.get(f"{revisions}/3/artwork")).content == rendered.content
        changed = await client.post(
            f"{base}/artwork", content=artwork_fixture("blue"), headers=MUTATION
        )
        assert changed.json()["revision"] == 4
        assert changed.json()["design"]["crop"] == "fit"
        assert (await client.get(f"{revisions}/4/artwork")).content != rendered.content

    async with card_client(tmp_path) as (client, _):
        original = await client.get(f"{revisions}/2/artwork")
        assert original.content == rendered.content
        assert (await client.get(f"{revisions}/1/artwork")).status_code == 404


@pytest.mark.anyio
async def test_invalid_artwork_never_appends_a_revision(tmp_path: Path) -> None:
    async with card_client(tmp_path) as (client, engine):
        await claim(client, engine)
        created = await client.post(CARDS, json={"target": FILM}, headers=MUTATION)
        base = f"{CARDS}/{created.json()['id']}"
        for payload, status in (
            (b"<svg/>", 422),
            (artwork_fixture("red")[:30], 422),
            (b"x" * (MAX_IMAGE_BYTES + 1), 413),
        ):
            rejected = await client.post(
                f"{base}/artwork", content=payload, headers=MUTATION
            )
            assert rejected.status_code == status
        assert len((await client.get(f"{base}/design-revisions")).json()) == 1
        missing = await client.post(
            f"{CARDS}/999/artwork", content=artwork_fixture("red"), headers=MUTATION
        )
        assert missing.status_code == 404


@pytest.mark.anyio
async def test_pdf_export_uses_frozen_revisions_without_marking_printed(
    tmp_path: Path,
) -> None:
    from pypdf import PdfReader

    async with card_client(tmp_path) as (client, engine):
        await claim(client, engine)
        created = await client.post(CARDS, json={"target": FILM}, headers=MUTATION)
        identifier = created.json()["id"]
        card = f"{CARDS}/{identifier}"
        artwork = await client.post(
            f"{card}/artwork", content=artwork_fixture("red"), headers=MUTATION
        )
        assert artwork.status_code == 201
        revision = {"card_id": identifier, "revision": artwork.json()["revision"]}
        body = {"cards": [revision] * 10}
        assert (await client.post("/api/v1/print/pdf", json=body)).status_code == 403
        exported = await client.post("/api/v1/print/pdf", json=body, headers=MUTATION)
        assert exported.status_code == 200
        assert exported.headers["content-type"] == "application/pdf"
        assert (
            exported.headers["content-disposition"]
            == 'attachment; filename="beepcorn-cards.pdf"'
        )
        pdf = PdfReader(BytesIO(exported.content))
        assert len(pdf.pages) == 2
        assert float(pdf.pages[0].mediabox.width) == pytest.approx(210 * 72 / 25.4)
        assert float(pdf.pages[0].mediabox.height) == pytest.approx(297 * 72 / 25.4)

        newer = await client.post(
            f"{card}/artwork", content=artwork_fixture("blue"), headers=MUTATION
        )
        assert newer.json()["revision"] == revision["revision"] + 1
        assert not (await client.get(f"{card}/design-revisions")).json()[1]["printed"]
        absent = await client.post(
            "/api/v1/print/pdf",
            json={"cards": [revision | {"revision": 1000}]},
            headers=MUTATION,
        )
        assert absent.status_code == 404
        invalid = await client.post(
            "/api/v1/print/pdf",
            json=body | {"sheet": {"margin_mm": 160}},
            headers=MUTATION,
        )
        assert invalid.status_code == 422

    async with card_client(tmp_path) as (client, _):
        repeat = await client.post("/api/v1/print/pdf", json=body, headers=MUTATION)
        assert repeat.content == exported.content


@pytest.mark.anyio
async def test_calibration_export_requires_a_usable_sheet(tmp_path: Path) -> None:
    async with card_client(tmp_path) as (client, engine):
        await claim(client, engine)
        response = await client.post(
            "/api/v1/print/calibration", json={"paper": "Letter"}, headers=MUTATION
        )
        assert response.status_code == 200
        assert response.content.startswith(b"%PDF-")
        tiny = await client.post(
            "/api/v1/print/calibration",
            json={"paper": {"width_mm": 25, "height_mm": 50}},
            headers=MUTATION,
        )
        assert tiny.status_code == 422


QUEUE = "/api/v1/print/queue"
PRINTED = "/api/v1/print/printed"
PREVIEW = "/api/v1/print/preview"


@pytest.mark.anyio
async def test_queue_pins_revisions_and_saves_atomically(tmp_path: Path) -> None:
    async with card_client(tmp_path) as (client, engine):
        assert (await client.get(QUEUE)).status_code != 200
        await claim(client, engine)
        initial = (await client.get(QUEUE)).json()
        assert initial["cards"] == initial["items"] == []
        assert initial["sheet"]["insert_width_mm"] == 58
        refs = []
        for target in (FILM, SERIES):
            card = (
                await client.post(CARDS, json={"target": target}, headers=MUTATION)
            ).json()
            refs.append({"card_id": card["id"], "revision": 1})
        first, second = refs
        body = {
            "cards": [second, first, second],
            "unit": "in",
            "sheet": {
                "paper": {"width_mm": 215.9, "height_mm": 279.4},
                "offset_x_mm": 1.25,
            },
        }
        assert (await client.put(QUEUE, json=body)).status_code == 403
        saved = (await client.put(QUEUE, json=body, headers=MUTATION)).json()
        assert saved["cards"] == body["cards"]
        assert saved["unit"] == "in"
        assert saved["sheet"]["paper"] == body["sheet"]["paper"]
        assert [item["kind"] for item in saved["items"]] == ["series", "film", "series"]
        card_path = f"{CARDS}/{first['card_id']}"
        newer = await client.post(
            f"{card_path}/design-revisions",
            json={"template": "branded"},
            headers=MUTATION,
        )
        assert newer.status_code == 201
        clipped = await client.put(
            QUEUE, json=body | {"sheet": {"offset_x_mm": -6}}, headers=MUTATION
        )
        assert clipped.status_code == 422
        bad = [first, second | {"revision": 999}]
        assert (
            await client.put(
                QUEUE, json=body | {"cards": bad, "unit": "mm"}, headers=MUTATION
            )
        ).status_code == 404
        assert (
            await client.put(
                QUEUE, json=body | {"cards": [first] * 101}, headers=MUTATION
            )
        ).status_code == 422
        assert (
            await client.post(
                PRINTED, json={"cards": bad, "printed": True}, headers=MUTATION
            )
        ).status_code == 404

    async with card_client(tmp_path) as (client, _):
        assert (await client.get(QUEUE)).json() == saved
        state = {"cards": body["cards"], "printed": True}
        assert (
            await client.post(PRINTED, json=state, headers=MUTATION)
        ).status_code == 204
        assert all(
            item["printed"] for item in (await client.get(QUEUE)).json()["items"]
        )
        assert not (await client.get(card_path)).json()["current_design"]["printed"]
        assert (
            await client.post(
                PRINTED, json=state | {"printed": False}, headers=MUTATION
            )
        ).status_code == 204
        assert (await client.get(QUEUE)).json() == saved
        assert (await client.delete(card_path, headers=MUTATION)).status_code == 204
        assert (await client.get(QUEUE)).json()["cards"] == [second, second]
        cleared = await client.put(QUEUE, json=body | {"cards": []}, headers=MUTATION)
        assert cleared.json()["items"] == []


@pytest.mark.anyio
async def test_preview_matches_pdf_transforms_and_marks(tmp_path: Path) -> None:
    from pypdf import PdfReader

    async with card_client(tmp_path) as (client, engine):
        await claim(client, engine)
        card = (
            await client.post(CARDS, json={"target": FILM}, headers=MUTATION)
        ).json()
        selection = [{"card_id": card["id"], "revision": 1}] * 10
        sheet = {"orientation": "landscape", "offset_x_mm": 1.25, "offset_y_mm": -2}
        body = {"cards": selection, "sheet": sheet}
        preview = (await client.post(PREVIEW, json=body, headers=MUTATION)).json()
        assert preview["count"] == len(preview["placements"]) == 9
        assert preview["rotated"]
        assert preview["width_mm"] == 297 and preview["height_mm"] == 210
        pdf = await client.post("/api/v1/print/pdf", json=body, headers=MUTATION)
        pages = PdfReader(BytesIO(pdf.content)).pages
        for page, count in zip(pages, [9, 1], strict=True):
            stream = page.get_contents()
            assert stream is not None
            matrices = [
                [float(v) for v in args]
                for args, op in stream.operations
                if op == b"cm"
            ][1:]
            pt = 72 / 25.4
            for matrix, slot in zip(
                matrices, preview["placements"][:count], strict=True
            ):
                assert matrix == pytest.approx(
                    [
                        0,
                        1,
                        -1,
                        0,
                        (slot["x_mm"] + slot["width_mm"]) * pt,
                        (210 - slot["y_mm"] - slot["height_mm"]) * pt,
                    ]
                )
            for op, index in [(b"m", 1), (b"l", 2)]:
                points = [
                    [float(v) for v in args]
                    for args, operator in stream.operations
                    if operator == op
                ]
                marks = [
                    mark for group in preview["cut_marks"][:count] for mark in group
                ]
                for point, mark in zip(points, marks, strict=True):
                    assert point == pytest.approx(
                        [mark[f"x{index}"] * pt, (210 - mark[f"y{index}"]) * pt]
                    )
        for path in [PREVIEW, "/api/v1/print/pdf"]:
            assert (
                await client.post(
                    path, json=body | {"sheet": {"offset_x_mm": -6}}, headers=MUTATION
                )
            ).status_code == 422
