# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import UUID

import httpx
import pytest
from sqlalchemy import select

from beepcorn.app import create_app
from beepcorn.auth import issue_bootstrap_secret
from beepcorn.cards import bindings
from beepcorn.pairing import TIMEOUT, Method, Pairing
from beepcorn.tag_events import TAG_URL_PREFIX

BASE = "/api/v1/pairing"
SESSIONS = BASE + "/sessions"
CARDS = "/api/v1/cards"
READERS = "/api/v1/readers"
HEADERS = {"X-Beepcorn-Request": "1"}
READER = {"name": "Desk", "ha_device_id": "desk", "role": "programming"}
pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


class Writer:
    methods: tuple[Method, ...] = ("writer", "phone")

    def __init__(self) -> None:
        self.writes: list[tuple[UUID, int, str]] = []
        self.fail = False

    def write(self, session_id: UUID, version: int, url: str) -> None:
        if self.fail:
            raise OSError("fixture error")
        self.writes.append((session_id, version, url))


@asynccontextmanager
async def running(
    path: Path, writer: Writer | None = None, **options
) -> AsyncIterator[tuple[httpx.AsyncClient, Pairing]]:
    app = create_app(
        path,
        pairing_ports={"desk": writer, "hall": writer} if writer else {},
        **options,
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="https://fixture.test"
        ) as client,
    ):
        pairing: Pairing = app.state.pairing
        secret = issue_bootstrap_secret(pairing.engine)
        if secret:
            assert (await client.get(BASE + "/readers")).status_code == 403
            assert (
                await client.post(
                    "/api/v1/auth/setup",
                    json={"mode": "disabled", "bootstrap_secret": secret},
                    headers=HEADERS,
                )
            ).status_code == 204
        yield client, pairing


async def seed(client: httpx.AsyncClient) -> str:
    for key, title in enumerate(["Moon", "Orbit"], 1):
        target = {
            "kind": "film",
            "server_id": "local",
            "media_key": str(key),
            "title": title,
        }
        assert (
            await client.post(CARDS, json={"target": target}, headers=HEADERS)
        ).status_code == 201
    return (await client.post(READERS, json=READER, headers=HEADERS)).json()["id"]


def selection(reader: str, method: str = "writer") -> dict[str, object]:
    return {"reader_id": reader, "card_ids": [1], "method": method}


def stored(pairing: Pairing) -> dict[str, int]:
    with pairing.engine.connect() as db:
        return {row.tag_id: row.card_id for row in db.execute(select(bindings))}


async def test_no_simulated_device_or_verification_via_http(tmp_path: Path) -> None:
    async with running(tmp_path) as (client, pairing):
        reader = await seed(client)
        assert (await client.get(BASE + "/readers")).json() == [
            {"id": reader, "name": "Desk", "methods": []}
        ]
        body = selection(reader)
        assert (await client.post(SESSIONS, json=body)).status_code == 403
        for change, code in [
            ({"method": "phone"}, 409),
            ({"method": "writer"}, 409),
            ({"method": "fake"}, 422),
            ({"card_ids": [1, 1]}, 422),
            ({"card_ids": [True]}, 422),
            ({"card_ids": []}, 422),
            ({"card_ids": [3]}, 404),
            ({"card_ids": list(range(1, 102))}, 422),
            ({"tag_id": "bad"}, 422),
            ({"verified": True}, 422),
        ]:
            assert (
                await client.post(SESSIONS, json=body | change, headers=HEADERS)
            ).status_code == code
        assert not stored(pairing)


async def test_exclusive_leases_and_expiry(tmp_path: Path) -> None:
    writer = Writer()
    async with running(tmp_path, writer) as (client, pairing):
        now = 0.0
        pairing.clock = lambda: now
        reader = await seed(client)
        hall = (
            await client.post(
                READERS, json=READER | {"ha_device_id": "hall"}, headers=HEADERS
            )
        ).json()["id"]
        body = selection(reader)
        results = await asyncio.gather(
            *(client.post(SESSIONS, json=body, headers=HEADERS) for _ in range(2))
        )
        success, conflict = sorted(results, key=lambda r: r.status_code)
        assert (success.status_code, conflict.status_code) == (201, 409)
        for other in (selection(hall), body | {"card_ids": [2]}):
            assert (
                await client.post(SESSIONS, json=other, headers=HEADERS)
            ).status_code == 409
        assert (
            await client.post(
                SESSIONS, json=selection(hall) | {"card_ids": [2]}, headers=HEADERS
            )
        ).status_code == 201
        path = SESSIONS + "/" + success.json()["id"]
        assert not pairing.present("desk", None)
        now = TIMEOUT - 0.01
        assert (await client.get(path)).json()["status"] == "verify"
        now = TIMEOUT
        pairing.readback(*writer.writes[0])
        assert (await client.get(path)).json()["status"] == "expired"
        assert not stored(pairing)
        assert not pairing.present("desk", "repeat")
        pairing.removed("desk")
        assert (
            await client.post(SESSIONS, json=body, headers=HEADERS)
        ).status_code == 201


async def test_ordered_writer_batch_ignores_late_results_and_survives_restart(
    tmp_path: Path,
) -> None:
    writer = Writer()
    async with running(tmp_path, writer) as (client, pairing):
        reader = await seed(client)
        job = selection(reader) | {"card_ids": [2, 1]}
        printed = CARDS + "/2/design-revisions/1/print-state"
        assert (
            await client.put(printed, json={"printed": True}, headers=HEADERS)
        ).status_code == 200
        path = (
            SESSIONS
            + "/"
            + (await client.post(SESSIONS, json=job, headers=HEADERS)).json()["id"]
        )
        assert not pairing.present("desk", None)
        first = writer.writes[0]
        assert first[2].startswith(TAG_URL_PREFIX)
        assert UUID(first[2].removeprefix(TAG_URL_PREFIX)).version == 4
        assert not pairing.present("desk", first[2])
        assert len(writer.writes) == 1 and not stored(pairing)
        pairing.readback(*first)
        pairing.readback(*first)
        state = (await client.get(path)).json()
        assert (state["completed"], state["status"]) == (1, "remove")
        assert not pairing.present("desk", "other")
        pairing.removed("desk")
        assert not pairing.present("desk", None)
        second = writer.writes[1]
        pairing.readback(*first)
        assert (await client.get(path)).json()["status"] == "verify"
        pairing.readback(*second)
        state = (await client.get(path)).json()
        assert (state["completed"], state["status"]) == (2, "complete")
        assert not pairing.present("desk", second[2])
        assert first[2] != second[2]
        activity = (await client.get("/api/v1/activity?kind=pairing")).json()
        assert len(activity["entries"]) == 2
        assert first[2].removeprefix(TAG_URL_PREFIX) not in str(activity)

    async with running(tmp_path) as (client, pairing):
        assert (await client.get(path)).status_code == 404
        assert stored(pairing) == {
            first[2].removeprefix(TAG_URL_PREFIX): 2,
            second[2].removeprefix(TAG_URL_PREFIX): 1,
        }
        paired = (await client.get(CARDS + "?paired=true")).json()
        assert [card["current_design"]["printed"] for card in paired] == [False, True]
        assert (await client.get(CARDS + "?paired=false")).json() == []
        assert (
            await client.put(
                CARDS + "/1/design-revisions/1/print-state",
                json={"printed": True},
                headers=HEADERS,
            )
        ).status_code == 200
        assert (await client.get(CARDS + "/1")).json()["paired"]
        assert (await client.delete(CARDS + "/1", headers=HEADERS)).status_code == 204
        assert list(stored(pairing).values()) == [2]


async def test_phone_mismatch_requires_lift_and_retry(tmp_path: Path) -> None:
    writer = Writer()
    writer.methods = ("phone",)
    async with running(tmp_path, writer) as (client, pairing):
        reader = await seed(client)
        assert (
            await client.post(SESSIONS, json=selection(reader), headers=HEADERS)
        ).status_code == 409
        response = await client.post(
            SESSIONS, json=selection(reader, "phone"), headers=HEADERS
        )
        path = SESSIONS + "/" + response.json()["id"]
        assert not pairing.present("desk", None)
        state = (await client.get(path)).json()
        assert state["status"] == "phone"
        assert not pairing.present("desk", state["tag_url"])
        assert not stored(pairing)
        pairing.removed("desk")
        assert not pairing.present("desk", "wrong")
        mismatch = (await client.get(path)).json()
        assert mismatch["status"] == "mismatch" and mismatch["tag_url"] is None
        retry = {"version": mismatch["version"]}
        assert (
            await client.post(path + "/retry", json=retry, headers=HEADERS)
        ).status_code == 409
        pairing.removed("desk")
        assert (
            await client.post(path + "/retry", json=retry, headers=HEADERS)
        ).status_code == 200
        assert not pairing.present("desk", None)
        fresh = (await client.get(path)).json()
        assert state["tag_url"] != fresh["tag_url"]
        pairing.removed("desk")
        event = {
            "event_type": "tag_scanned",
            "data": {"device_id": "desk", "tag_id": fresh["tag_url"]},
        }
        assert not pairing.scan(event)
        assert not pairing.scan(event)
        assert (await client.get(path)).json()["status"] == "complete"
        assert not writer.writes
        assert list(stored(pairing).values()) == [1]


async def test_replacement_confirmation_is_bound_to_present_tag(tmp_path: Path) -> None:
    writer = Writer()
    async with running(tmp_path, writer) as (client, pairing):
        reader = await seed(client)
        with pairing.engine.begin() as db:
            db.execute(bindings.insert().values(tag_id="known", card_id=2))
        body = selection(reader)
        path = (
            SESSIONS
            + "/"
            + (await client.post(SESSIONS, json=body, headers=HEADERS)).json()["id"]
        )
        assert not pairing.present("desk", "known")
        state = (await client.get(path)).json()
        assert state["replace_title"] == "Orbit" and state["status"] == "confirm"
        assert not writer.writes
        pairing.removed("desk")
        assert not pairing.present("desk", "known")
        assert (
            await client.post(
                path + "/confirm", json={"version": state["version"]}, headers=HEADERS
            )
        ).status_code == 409
        assert not writer.writes
        for wrong in [True, False]:
            current = (await client.get(path)).json()
            confirm = {"version": current["version"]}
            assert (
                await client.post(path + "/confirm", json=confirm, headers=HEADERS)
            ).status_code == 200
            assert (
                await client.post(path + "/confirm", json=confirm, headers=HEADERS)
            ).status_code == 409
            assert stored(pairing) == {"known": 2}
            key, version, url = writer.writes[-1]
            pairing.readback(key, version, "wrong" if wrong else url)
            if wrong:
                assert stored(pairing) == {"known": 2}
                pairing.removed("desk")
                retry = {"version": (await client.get(path)).json()["version"]}
                await client.post(path + "/retry", json=retry, headers=HEADERS)
                assert not pairing.present("desk", "known")
        assert stored(pairing) == {writer.writes[-1][2].removeprefix(TAG_URL_PREFIX): 1}


@pytest.mark.parametrize(
    "ending", ["cancelled", "failed", "disconnected", "removed", "deleted"]
)
async def test_abort_does_not_bind_or_replay(tmp_path: Path, ending: str) -> None:
    writer = Writer()
    writer.fail = ending == "failed"
    async with running(tmp_path, writer) as (client, pairing):
        reader = await seed(client)
        body = selection(reader)
        path = (
            SESSIONS
            + "/"
            + (await client.post(SESSIONS, json=body, headers=HEADERS)).json()["id"]
        )
        assert not pairing.present("desk", None)
        expected = ending
        if ending == "cancelled":
            step = {"version": (await client.get(path)).json()["version"]}
            assert (await client.post(path + "/cancel", json=step)).status_code == 403
            assert (
                await client.post(path + "/cancel", json=step, headers=HEADERS)
            ).status_code == 200
        elif ending == "disconnected":
            pairing.disconnect("desk")
        elif ending == "removed":
            pairing.removed("desk")
            expected = "mismatch"
        elif ending == "deleted":
            await client.delete(READERS + "/" + reader, headers=HEADERS)
            expected = "disconnected"
        for command in writer.writes:
            pairing.readback(*command)
        assert (await client.get(path)).json()["status"] == expected
        assert not stored(pairing)
        assert not pairing.present("desk", "another")
        pairing.removed("desk")
        if ending not in ("removed", "deleted"):
            assert (
                await client.post(SESSIONS, json=body, headers=HEADERS)
            ).status_code == 201


async def test_active_batch_cannot_lose_its_verified_tag(tmp_path: Path) -> None:
    writer = Writer()
    async with running(tmp_path, writer) as (client, pairing):
        reader = await seed(client)
        job = selection(reader) | {"card_ids": [1, 2]}
        path = (
            SESSIONS
            + "/"
            + (await client.post(SESSIONS, json=job, headers=HEADERS)).json()["id"]
        )
        pairing.present("desk", None)
        pairing.readback(*writer.writes[0])
        pairing.removed("desk")
        previous = writer.writes[0][2]
        assert not pairing.present("desk", previous)
        state = (await client.get(path)).json()
        assert state["status"] == "mismatch" and state["completed"] == 1
        assert len(writer.writes) == 1
        assert list(stored(pairing).values()) == [1]


async def test_confirm_cannot_overwrite_deleted_or_reserved_binding(
    tmp_path: Path,
) -> None:
    writer = Writer()
    async with running(tmp_path, writer) as (client, pairing):
        reader = await seed(client)
        hall = (
            await client.post(
                READERS, json=READER | {"ha_device_id": "hall"}, headers=HEADERS
            )
        ).json()["id"]
        with pairing.engine.begin() as db:
            db.execute(bindings.insert().values(tag_id="known", card_id=2))
        job = selection(hall) | {"card_ids": [2]}
        other = (await client.post(SESSIONS, json=job, headers=HEADERS)).json()
        path = (
            SESSIONS
            + "/"
            + (
                await client.post(SESSIONS, json=selection(reader), headers=HEADERS)
            ).json()["id"]
        )
        assert not pairing.present("desk", "known")
        assert (await client.get(path)).json()["status"] == "mismatch"
        await client.post(
            SESSIONS + "/" + other["id"] + "/cancel",
            json={"version": other["version"]},
            headers=HEADERS,
        )
        pairing.removed("desk")
        await client.post(
            path + "/retry",
            json={"version": (await client.get(path)).json()["version"]},
            headers=HEADERS,
        )
        assert not pairing.present("desk", "known")
        state = (await client.get(path)).json()
        assert state["status"] == "confirm"
        assert (
            await client.post(SESSIONS, json=job, headers=HEADERS)
        ).status_code == 409
        await client.delete(CARDS + "/2", headers=HEADERS)
        result = await client.post(
            path + "/confirm", json={"version": state["version"]}, headers=HEADERS
        )
        assert result.json()["status"] == "failed"
        assert not writer.writes


async def test_only_fresh_dual_role_scan_can_reach_playback(tmp_path: Path) -> None:
    writer = Writer()
    async with running(tmp_path, writer) as (client, pairing):
        reader = await seed(client)
        assert not pairing.present("unknown", "tag")
        assert not pairing.present("desk", "tag")
        pairing.removed("desk")
        destination = (
            await client.post(
                "/api/v1/playback-destinations",
                json={
                    "name": "TV",
                    "tv_entity_id": "media_player.tv",
                    "input_entity_id": "media_player.tv",
                    "input_source": "HDMI",
                    "player_entity_id": "media_player.player",
                },
                headers=HEADERS,
            )
        ).json()
        dual = READER | {
            "role": "both",
            "destination_id": destination["id"],
            "plex_profile_id": "test",
        }
        assert (
            await client.put(READERS + "/" + reader, json=dual, headers=HEADERS)
        ).status_code == 200
        assert (
            await client.post(SESSIONS, json=selection(reader), headers=HEADERS)
        ).status_code == 201
        assert not pairing.present("desk", None)
        pairing.readback(*writer.writes[0])
        tag = writer.writes[0][2]
        assert not pairing.present("desk", tag)
        pairing.removed("desk")
        assert pairing.present("desk", tag)
        assert not pairing.present("desk", tag)
        pairing.disconnect("desk")
        assert not pairing.present("desk", tag)
        pairing.removed("desk")
        assert pairing.present("desk", tag)
        pairing.removed("desk")
        await client.put(
            READERS + "/" + reader, json=dual | {"role": "playback"}, headers=HEADERS
        )
        assert (await client.get(BASE + "/readers")).json() == []
        assert (
            await client.post(SESSIONS, json=selection(reader), headers=HEADERS)
        ).status_code == 404


async def test_binding_conflict_rolls_back_confirmed_replacement(
    tmp_path: Path,
) -> None:
    writer = Writer()
    async with running(tmp_path, writer) as (client, pairing):
        reader = await seed(client)
        with pairing.engine.begin() as db:
            db.execute(bindings.insert().values(tag_id="known", card_id=2))
        session = (
            await client.post(SESSIONS, json=selection(reader), headers=HEADERS)
        ).json()
        path = SESSIONS + "/" + session["id"]
        pairing.present("desk", "known")
        confirm = {"version": (await client.get(path)).json()["version"]}
        await client.post(path + "/confirm", json=confirm, headers=HEADERS)
        key, version, url = writer.writes[0]
        collision = url.removeprefix(TAG_URL_PREFIX)
        with pairing.engine.begin() as db:
            db.execute(bindings.insert().values(tag_id=collision, card_id=2))
        pairing.readback(key, version, url)
        assert (await client.get(path)).json()["status"] == "failed"
        assert stored(pairing) == {"known": 2, collision: 2}
        assert (await client.get("/api/v1/activity?kind=pairing")).json()[
            "entries"
        ] == []


async def test_expiry_during_preflight_never_issues_write(tmp_path: Path) -> None:
    writer = Writer()
    async with running(tmp_path, writer) as (client, pairing):
        reader = await seed(client)
        pairing.clock = lambda: 0
        session = (
            await client.post(SESSIONS, json=selection(reader), headers=HEADERS)
        ).json()
        ticks = iter([TIMEOUT - 0.01, TIMEOUT])
        pairing.clock = lambda: next(ticks, TIMEOUT)
        assert not pairing.present("desk", "other")
        assert not writer.writes
        assert pairing.status(UUID(session["id"])).status == "expired"
