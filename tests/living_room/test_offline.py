# SPDX-License-Identifier: AGPL-3.0-only
"""J7 separates the live inventory, last complete catalogue and printed revision."""

from pathlib import Path

import pytest
from test_control import send, unlock
from test_host import isolated  # noqa: F401
from test_household import home
from test_journey import ACTIVITY, AUTH, CARDS, CATALOGUE, PDF, QUEUE, SYNC, snapshot

pytestmark = pytest.mark.anyio


async def test_offline_reprint_partial_refresh_and_return(tmp_path: Path) -> None:
    async with home(tmp_path) as (house, client):
        room = house.room
        await unlock(room, client)
        assert house.password
        assert (
            await client.post(
                AUTH + "/login", json={"password": house.password.get_secret_value()}
            )
        ).status_code == 204
        card_id = house.cards["film"]
        path = f"{CARDS}/{card_id}"
        initial = (await client.get(path)).json()
        design = initial["current_design"]
        assert initial["paired"] and design["has_artwork"]
        revision = design["revision"]
        options = path + "/plex-artwork"
        original_id = (await client.get(options)).json()[0]["id"]
        image_path = f"{path}/design-revisions/{revision}/artwork"
        frozen = (await client.get(image_path)).content
        assert frozen.startswith(b"\x89PNG")
        refs = [{"card_id": card_id, "revision": revision}]
        saved = await client.put(
            QUEUE, json={"cards": refs, "sheet": {"paper": "A4"}, "unit": "mm"}
        )
        assert saved.status_code == 200
        pdf = (await client.post(PDF, json={"cards": refs})).content
        assert pdf.startswith(b"%PDF")
        search = CATALOGUE + "?q=midnight"
        include_missing = search + "&include_missing=true"
        original = (await client.get(search)).json()
        (film,) = original["items"]
        assert film["title"] == "The Midnight Line" and not film["missing"]
        cursor = room.world.sequence
        await send(room, client, "plex", "disconnect")
        assert not (await snapshot(client))["plexOnline"]
        assert (await client.post(SYNC)).status_code == 502
        assert (await client.get(options)).status_code == 502
        assert (await client.get(search)).json() == original
        assert (await client.get(image_path)).content == frozen
        assert (await client.post(PDF, json={"cards": refs})).content == pdf
        await send(room, client, "desk", "present", card="film")
        await send(room, client, "desk", "lift")

        # Hide a changed film while the cache still has its old snapshot.
        for change in ("rename", "replaced", "remove"):
            await send(room, client, "plex", "inventory", item="film", change=change)
        await send(room, client, "plex", "connect")
        room.plex.page_fault = ("2", 0, "incomplete")
        assert (await client.post(SYNC)).status_code == 502
        assert (await client.get(include_missing)).json() == original
        await send(room, client, "desk", "present", card="film")
        await send(room, client, "desk", "lift")
        room.plex.page_fault = None
        assert (await client.post(SYNC)).json() == {"items_seen": 104}
        assert not (await client.get(search)).json()["items"]
        assert (await client.get(include_missing)).json()["items"] == [
            film | {"missing": True}
        ]
        await send(room, client, "desk", "present", card="film")
        await send(room, client, "desk", "lift")
        await send(room, client, "plex", "inventory", item="film", change="restore")
        # Returning the external item does not rewrite local availability.
        await send(room, client, "desk", "present", card="film")
        await send(room, client, "clock", "advance", ms=50_001)
        events = room.world.since(cursor)
        assert not any(e.action in ("start", "playing", "wake_player") for e in events)
        assert not room.sessions.current("lounge")
        outcomes = await client.get(
            ACTIVITY, params={"kind": "playback_outcome", "card_id": card_id}
        )
        assert [item["outcome"] for item in outcomes.json()["entries"]] == [
            "failure"
        ] * 4
        assert not any(cue.cue == "success" for cue in room.ingress.cues)
        assert (await client.post(SYNC)).json() == {"items_seen": 105}
        assert (await client.get(search)).json()["items"] == [
            film | {"title": "The Midnight Line (Revised)"}
        ]
        replacement = (await client.get(options)).json()[0]["id"]
        assert replacement != original_id
        assert (await client.post(options + "/" + original_id)).status_code == 404
        choice = await client.get(options + "/" + replacement)
        assert (
            choice.status_code == 200 and choice.headers["content-type"] == "image/png"
        )
        assert choice.content != frozen
        assert (await client.get(path)).json() == initial
        assert (await client.get(QUEUE)).json() == saved.json()
        assert (await client.get(image_path)).content == frozen
        assert (await client.post(PDF, json={"cards": refs})).content == pdf
        assert not room.sessions.current("lounge")
        await send(room, client, "desk", "report")
        assert not room.sessions.current("lounge")
        await send(room, client, "desk", "rescan")
        stream = room.sessions.current("lounge")
        assert stream and stream.media_key == "42" and stream.profile_id == "701"
        assert sum(e.action == "playing" for e in room.world.since(cursor)) == 1
