# SPDX-License-Identifier: AGPL-3.0-only
"""J1 and J2 through the production APIs and simulated devices in one household."""

import secrets
import socket
from io import BytesIO
from pathlib import Path

import httpx
import pytest
from PIL import Image
from pypdf import PdfReader
from test_control import send, unlock
from test_host import CHECK, HA, PLEX, SETTINGS, isolated  # noqa: F401
from test_household import home
from test_plex_transport import ATLAS
from test_registry import DESK, DESTINATIONS, PAIRING, READERS, both, destination

from beepcorn.auth import SESSION_COOKIE, issue_bootstrap_secret
from dev.living_room.access import API
from dev.living_room.ha_peer import HA_TOKEN
from dev.living_room.host import Room
from dev.living_room.library import poster_png
from dev.living_room.plex_transport import ACCOUNT_TOKEN, SERVER_TOKEN

pytestmark = pytest.mark.anyio

AUTH = "/api/v1/auth"
CATALOGUE = "/api/v1/catalogue"
SYNC = CATALOGUE + "/sync"
CARDS = "/api/v1/cards"
QUEUE = "/api/v1/print/queue"
PDF = "/api/v1/print/pdf"
ACTIVITY = "/api/v1/activity"
PREFERENCES = SETTINGS + "/playback"


async def snapshot(client: httpx.AsyncClient) -> dict:
    response = await client.get(API + "/snapshot")
    assert response.status_code == 200
    return response.json()["projection"]


async def claim(
    room: Room, client: httpx.AsyncClient, *, password: bool = True
) -> None:
    assert room.app
    assert (await client.get(AUTH + "/status")).json() == {
        "mode": "unclaimed",
        "authenticated": False,
    }
    assert (await client.get(CARDS)).status_code == 403
    assert (await client.get(API + "/snapshot")).status_code == 401
    await unlock(room, client)
    view = await snapshot(client)
    assert not any("design" in card for card in view["cards"])
    bootstrap = issue_bootstrap_secret(room.app.state.database)
    assert bootstrap
    mode = "password" if password else "disabled"
    setup = {"bootstrap_secret": bootstrap, "mode": mode}
    if password:
        setup["password"] = secrets.token_urlsafe(32)
    for headers in (
        {"Origin": "https://unrelated.invalid"},
        {"X-Beepcorn-Request": "0"},
    ):
        assert (
            await client.post(AUTH + "/setup", json=setup, headers=headers)
        ).status_code == 403
    assert (
        await client.post("http://localhost:8443" + AUTH + "/setup", json=setup)
    ).status_code == 403
    assert (await client.post(AUTH + "/setup", json=setup)).status_code == 204
    assert (await client.post(AUTH + "/setup", json=setup)).status_code == 409
    assert issue_bootstrap_secret(room.app.state.database) is None
    if password:
        assert (await client.get(CARDS)).status_code == 401
        wrong = await client.post(AUTH + "/login", json={"password": "incorrect"})
        assert wrong.status_code == 401 and SESSION_COOKIE not in client.cookies
        login = await client.post(AUTH + "/login", json={"password": setup["password"]})
        assert login.status_code == 204
        cookie = login.headers["set-cookie"].lower()
        assert all(attr in cookie for attr in ("secure", "httponly", "samesite=strict"))
    assert (await client.get(AUTH + "/status")).json()["mode"] == mode
    assert (await client.get(CARDS)).json() == []
    assert (await client.get(QUEUE)).json()["cards"] == []
    assert (
        await client.patch(SETTINGS, json={}, headers={"Sec-Fetch-Site": "cross-site"})
    ).status_code == 403


async def discover(client: httpx.AsyncClient) -> dict:
    ha = await client.patch(SETTINGS, json=HA)
    assert ha.status_code == 200 and ha.json()["home_assistant_token_configured"]
    checked = await client.post(CHECK)
    assert checked.json()["status"] == "connected"
    assert {"desk", "hall", "phone", "den"} <= {
        device["id"] for device in checked.json()["devices"]
    }
    assert {
        destination()["tv_entity_id"],
        destination()["input_entity_id"],
        destination()["player_entity_id"],
    } <= set(checked.json()["entity_ids"])
    discover = PLEX + "/discover"
    token = {"token": ACCOUNT_TOKEN}
    response = await client.post(discover, json=token)
    assert (
        response.status_code == 200 and response.headers["cache-control"] == "no-store"
    )
    data = response.json()
    assert data["home_profile_ids"] == ["700", "701", "702", "703"]
    (server,) = data["servers"]
    target = token | {
        "server_id": server["id"],
        "server_url": server["https_origins"][0],
    }
    libraries = await client.post(discover, json=target)
    assert [item["kind"] for item in libraries.json()["libraries"]] == [
        "film",
        "series",
    ]
    assert not (await client.get(PLEX)).json()["token_configured"]
    selection = target | {
        "library_ids": [item["id"] for item in libraries.json()["libraries"]]
    }
    saved = await client.put(PLEX, json=selection)
    assert saved.json()["token_configured"]
    for result in (ha, checked, response, libraries, saved):
        assert result.status_code == 200
        assert all(
            secret not in result.text
            for secret in (HA_TOKEN, ACCOUNT_TOKEN, SERVER_TOKEN)
        )
    assert (await client.get(CATALOGUE)).json()["items"] == []
    assert (await client.post(SYNC)).json() == {"items_seen": 105}
    return saved.json()


async def test_auth_off_and_invalid_integration_credentials(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with home(tmp_path, "clean") as (house, client):
        room = house.room
        await claim(room, client, password=False)
        canary = secrets.token_urlsafe(32)
        with monkeypatch.context() as denied:

            def outbound(*args, **kwargs):
                pytest.fail("Unexpected network access")

            denied.setattr(socket, "getaddrinfo", outbound)
            denied.setattr(socket.socket, "connect", outbound)
            for method, path, body in (
                ("PATCH", SETTINGS, HA | {"home_assistant_token": canary}),
                ("POST", PLEX + "/discover", {"token": canary}),
                ("PUT", PLEX, {"token": canary}),
            ):
                rejected = await client.request(method, path, json=body)
                assert rejected.status_code == 422 and canary not in rejected.text
        assert not (await client.get(SETTINGS)).json()[
            "home_assistant_token_configured"
        ]
        assert not (await client.get(PLEX)).json()["token_configured"]
        saved = await discover(client)
        room.peer.reject_auth = True
        refused = await client.post(CHECK)
        assert refused.status_code == 502 and HA_TOKEN not in refused.text
        room.peer.reject_auth = False
        await room.restart_app()
        assert (await client.get(PLEX)).json() == saved
        assert (await client.post(CHECK)).json()["status"] == "connected"
        assert (await client.get(AUTH + "/status")).json()["mode"] == "disabled"


def target(item: dict) -> dict:
    return {
        "target": {key: item[key] for key in ("server_id", "title", "kind")}
        | {"media_key": item["rating_key"]}
    }


async def collection(client: httpx.AsyncClient) -> dict[str, int]:
    page = (await client.get(CATALOGUE, params={"kind": "film", "limit": 100})).json()
    assert len(page["items"]) == page["next_offset"] == 100
    final = (
        await client.get(
            CATALOGUE, params={"kind": "film", "offset": page["next_offset"]}
        )
    ).json()
    assert len(final["items"]) == 1 and final["next_offset"] is None
    assert final["items"][0] not in page["items"]
    assert len((await client.get(CATALOGUE + "?kind=series")).json()["items"]) == 4
    ids = {}
    for kind, keyword in (("film", "midnight"), ("series", "Lantern")):
        (item,) = (
            await client.get(CATALOGUE, params={"kind": kind, "q": keyword})
        ).json()["items"]
        created = await client.post(CARDS, json=target(item))
        assert created.status_code == 201
        ids[kind] = created.json()["id"]
        assert created.json()["current_design"]["revision"] == 1
    duplicates = (await client.get(CATALOGUE, params={"q": "Beyond the Sound"})).json()[
        "items"
    ]
    pair = [item for item in duplicates if item["title"] == "Beyond the Sound"]
    assert len(pair) == 2 and pair[0]["year"] != pair[1]["year"]
    batch = await client.post(
        CARDS + "/batch", json={"cards": [target(item) for item in pair]}
    )
    assert batch.status_code == 201
    assert [item["target"]["media_key"] for item in batch.json()] == [
        item["rating_key"] for item in pair
    ]
    return ids


async def customise(client: httpx.AsyncClient, path: str, tile: int) -> bytes:
    options = path + "/plex-artwork"
    available = (await client.get(options)).json()
    assert len(available) == 2
    option = f"{options}/{available[0]['id']}"
    preview = await client.get(option)
    assert preview.headers["content-type"] == "image/png"
    with (
        Image.open(BytesIO(preview.content)) as rendered,
        Image.open(BytesIO(poster_png(ATLAS, tile))) as original,
    ):
        assert rendered.size == original.size
        assert rendered.convert("RGB").tobytes() == original.convert("RGB").tobytes()
    assert (await client.post(option)).json()["revision"] == 2
    revisions = path + "/design-revisions"
    design = await client.post(
        revisions, json={"template": "framed", "font": "dm-sans", "crop": "fit"}
    )
    assert design.status_code == 201 and design.json()["revision"] == 3
    assert (await client.get(revisions + "/3/artwork")).content == preview.content
    return preview.content


def nine_up(data: bytes, paper: str) -> None:
    pt = 72 / 25.4
    width, height = (210, 297) if paper == "A4" else (215.9, 279.4)
    pdf = PdfReader(BytesIO(data))
    assert len(pdf.pages) == 2
    for page, count in zip(pdf.pages, (9, 1), strict=True):
        assert float(page.mediabox.width) == pytest.approx(width * pt)
        assert float(page.mediabox.height) == pytest.approx(height * pt)
        stream = page.get_contents()
        assert stream is not None and page.images
        rectangles = [
            [float(n) for n in args] for args, op in stream.operations if op == b"re"
        ]
        assert rectangles[0] == pytest.approx([0, 0, 58 * pt, 87 * pt])
        translations = [
            [float(n) for n in args]
            for args, op in stream.operations
            if op == b"cm" and list(args[:4]) == [1, 0, 0, 1]
        ][1:]
        assert len(translations) == count
        for i, values in enumerate(translations):
            assert values == pytest.approx(
                [1, 0, 0, 1, (5 + i % 3 * 60) * pt, (height - 92 - i // 3 * 89) * pt]
            )


async def export(client: httpx.AsyncClient, refs: list[dict]) -> None:
    saved = await client.put(
        QUEUE, json={"cards": refs, "sheet": {"paper": "A4"}, "unit": "mm"}
    )
    assert saved.status_code == 200 and saved.json()["cards"] == refs
    for paper in ("A4", "Letter"):
        exported = await client.post(
            PDF, json={"cards": refs, "sheet": {"paper": paper}}
        )
        assert (
            exported.status_code == 200
            and exported.headers["content-type"] == "application/pdf"
        )
        nine_up(exported.content, paper)
    assert (await client.get(QUEUE)).json() == saved.json()
    assert not any(item["printed"] for item in saved.json()["items"])


async def mark(client: httpx.AsyncClient, path: str) -> None:
    response = await client.put(
        path + "/design-revisions/3/print-state", json={"printed": True}
    )
    assert response.is_success
    revisions = (await client.get(path + "/design-revisions")).json()
    assert [item["printed"] for item in revisions] == [False, False, True]


async def programme(
    room: Room, client: httpx.AsyncClient, card_id: int, alias: str, printed: bool
) -> str:
    desk = (await client.post(READERS, json=DESK)).json()["id"]
    assert (await client.get(DESTINATIONS)).json() == []
    started = await client.post(
        PAIRING + "/sessions",
        json={"reader_id": desk, "card_ids": [card_id], "method": "writer"},
    )
    assert started.status_code == 201
    lease = PAIRING + "/sessions/" + started.json()["id"]
    assert started.json()["status"] == "present"
    await send(room, client, "desk", "present", card=alias)
    assert (await client.get(lease)).json()["status"] == "verify"
    await send(room, client, "clock", "advance", ms=500)
    view = await snapshot(client)
    card = next(card for card in view["cards"] if card["alias"] == alias)
    assert card["sticker"] == "written" and card["binding"] == "unpaired"
    assert view["readers"][0]["write"] == "written"
    await send(room, client, "clock", "advance", ms=499)
    assert not (await client.get(f"{CARDS}/{card_id}")).json()["paired"]
    await send(room, client, "clock", "advance", ms=1)
    assert (await client.get(lease)).json()["status"] == "complete"
    assert [
        (event.action, event.outcome)
        for event in room.world.since(0)
        if event.source == "reader" and event.action in ("write", "readback")
    ] == [("write", "accepted"), ("write", "applied"), ("readback", "observed")]
    view = await snapshot(client)
    prop = next(card for card in view["cards"] if card["alias"] == alias)
    assert prop["binding"] == "verified" and prop["design"]["printed"] is printed
    assert view["readers"][0]["pairing"] == "complete"
    assert view["rooms"][0]["stream"] is None and not room.ingress.cues
    await send(room, client, "desk", "lift")
    return desk


async def verify_activity(
    client: httpx.AsyncClient, reader: str, card_id: int, key: str
) -> str:
    activity = await client.get(
        ACTIVITY, params={"reader_id": reader, "card_id": card_id}
    )
    assert activity.status_code == 200
    entries = activity.json()["entries"]
    (scan,) = [item for item in entries if item["kind"] == "scan"]
    assert scan["destination_id"] == key and scan["request_id"]
    chain = await client.get(ACTIVITY, params={"request_id": scan["request_id"]})
    assert [
        (event["kind"], event["outcome"]) for event in reversed(chain.json()["entries"])
    ] == [
        ("scan", "pending"),
        ("playback_request", "pending"),
        ("playback_outcome", "success"),
    ]
    return scan["request_id"]


@pytest.mark.parametrize(
    ("alias", "printed_first"), [("film", True), ("series", False)]
)
async def test_uninterrupted_clean_household(
    tmp_path: Path, alias: str, printed_first: bool
) -> None:
    async with home(tmp_path, "clean") as (house, client):
        room = house.room
        await claim(room, client)
        defaults = await client.put(
            PREFERENCES,
            json={
                "policy": {"film_start": "resume", "episode_limit": 2},
                "end": {"action": "off", "delay_seconds": 10},
            },
        )
        assert defaults.status_code == 200
        selection = await discover(client)
        ids = await collection(client)
        card_id = ids[alias]
        path = f"{CARDS}/{card_id}"
        alternate = f"{CARDS}/{ids['film' if alias == 'series' else 'series']}"
        image = await customise(client, path, 1 if alias == "film" else 6)
        pixels = BytesIO()
        Image.new("RGB", (40, 60), "#336699").save(pixels, "PNG")
        upload = await client.post(alternate + "/artwork", content=pixels.getvalue())
        assert upload.status_code == 201 and upload.json()["revision"] == 2
        artwork = await client.get(alternate + "/design-revisions/2/artwork")
        with Image.open(BytesIO(artwork.content)) as uploaded:
            assert uploaded.getpixel((0, 0)) == (51, 102, 153)
        refs = [{"card_id": card_id, "revision": 3}] * 10
        await export(client, refs)
        if printed_first:
            await mark(client, path)
        assert not (await client.get(path)).json()["paired"]
        desk = await programme(room, client, card_id, alias, printed_first)
        if not printed_first:
            await mark(client, path)
        key = (await client.post(DESTINATIONS, json=destination())).json()["id"]
        promoted = await client.put(f"{READERS}/{desk}", json=both(key))
        assert promoted.status_code == 200 and promoted.json()["role"] == "both"
        hall = await client.post(
            READERS,
            json=both(key)
            | {
                "name": "Hall",
                "ha_device_id": "hall",
                "role": "playback",
                "plex_profile_id": "702",
            },
        )
        assert hall.status_code == 201
        title_key, item, offset = (
            ("42", "42", 355000) if alias == "film" else ("50", "511", 330000)
        )
        other = room.sessions.progress("702", title_key)
        cursor = room.world.sequence
        await send(room, client, "desk", "present", card=alias)
        await send(room, client, "desk", "report")
        events = room.world.since(cursor)
        assert [
            e.outcome for e in events if e.source == "app" and e.action == "scan"
        ] == ["success", "ignored"]
        assert [
            e.action
            for e in events
            if e.source in ("shield", "tv") and e.outcome == "applied"
        ] == ["wake_player", "wake_tv", "select_input", "launch_plex"]
        view = await snapshot(client)
        lounge = view["rooms"][0]
        assert (
            lounge["shield"]["ready"]
            and lounge["shield"]["plexOpen"]
            and lounge["powered"]
        )
        assert lounge["input"] == lounge["shield"]["input"] and lounge["verified"]
        assert lounge["ownedBy"] == "desk" and lounge["stream"]["profile"] == "Alex"
        assert lounge["stream"]["positionMs"] == offset
        assert (
            lounge["stream"]["title"]
            == (await client.get(path)).json()["target"]["title"]
        )
        current = room.sessions.current("lounge")
        assert current and (
            current.profile_id,
            current.media_key,
            current.offset_ms,
        ) == ("701", item, offset)
        assert not room.sessions.current("study")
        assert [
            cue["kind"]
            for cue in view["readers"][0]["cues"]
            if cue["outcome"] == "delivered"
        ] == ["read", "success"]
        request_id = await verify_activity(client, desk, card_id, key)
        await send(room, client, "clock", "advance", ms=3333)
        assert (await snapshot(client))["rooms"][0]["stream"][
            "positionMs"
        ] == offset + 3333
        assert room.sessions.progress("702", title_key) == other
        await send(
            room, client, "clock", "advance", ms=current.duration_ms - offset - 3333
        )
        if alias == "series":
            second = room.sessions.current("lounge")
            assert (
                second
                and second.media_key == "521"
                and second.offset_ms == 0
                and second.profile_id == "701"
            )
            assert (await snapshot(client))["rooms"][0]["remainingEpisodes"] == 0
            await send(room, client, "clock", "advance", ms=second.duration_ms)
        assert not room.sessions.current("lounge")
        await send(room, client, "clock", "advance", ms=9999)
        assert room.televisions["lounge"].tv.power
        await send(room, client, "clock", "advance", ms=1)
        assert not room.televisions["lounge"].tv.power
        assert room.sessions.progress("702", title_key) == other
        assert [
            entry.watched for entry in room.sessions.progress("701", title_key)
        ] == ([True] if alias == "film" else [True, True, True, False])
        before = await snapshot(client)
        await send(room, client, "app", "restart_app")
        assert (await client.get(PREFERENCES)).json() == defaults.json()
        assert (await client.get(PLEX)).json() == selection
        assert (await client.get(CATALOGUE + "?q=Lantern")).json()["items"][0][
            "rating_key"
        ] == "50"
        queue = (await client.get(QUEUE)).json()
        assert queue["cards"] == refs and all(i["printed"] for i in queue["items"])
        saved = (await client.get(path)).json()
        assert saved["paired"] and saved["current_design"]["printed"]
        assert (await client.get(path + "/design-revisions/3/artwork")).content == image
        assert await verify_activity(client, desk, card_id, key) == request_id
        refreshed = await snapshot(client)
        assert before["history"] == refreshed["history"]
        assert "pairing" not in refreshed["readers"][0]
        assert (
            not refreshed["rooms"][0]["pending"]
            and not refreshed["rooms"][0]["verified"]
        )
        await send(room, client, "desk", "report")
        await send(room, client, "clock", "advance", ms=300001)
        assert (
            not room.sessions.current("lounge")
            and not room.televisions["lounge"].tv.power
        )
        events = room.world.since(cursor)
        assert sum(
            e.action == "playing" and e.outcome == "applied" for e in events
        ) == (1 if alias == "film" else 2)
        assert sum(e.action == "off" and e.outcome == "applied" for e in events) == 1
        await send(room, client, "desk", "rescan")
        assert room.sessions.current("lounge")
