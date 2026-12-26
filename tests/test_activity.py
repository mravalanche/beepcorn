# SPDX-License-Identifier: AGPL-3.0-only

import json
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import UUID

import anyio
import httpx
import pytest
from fastapi import FastAPI
from pydantic import ValidationError
from sqlalchemy import Engine
from starlette.types import Message, Scope

from beepcorn import activity, auth
from beepcorn.activity import ActivityDetails, ActivityEvent, record_activity
from beepcorn.app import create_app
from beepcorn.db import create_database_engine, migrate_database

ACTIVITY = "/api/v1/activity"
READER_A = UUID(int=2)
READER_B = UUID(int=3)


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@asynccontextmanager
async def activity_client(
    data_dir: Path,
) -> AsyncIterator[tuple[httpx.AsyncClient, FastAPI, Engine]]:
    app = create_app(data_dir)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="https://beepcorn.test"
        ) as client,
    ):
        yield client, app, app.state.database


async def claim(client: httpx.AsyncClient, engine: Engine) -> None:
    secret = auth.issue_bootstrap_secret(engine)
    assert secret is not None
    response = await client.post(
        "/api/v1/auth/setup",
        json={"bootstrap_secret": secret, "mode": "disabled"},
        headers={"X-Beepcorn-Request": "1"},
    )
    assert response.status_code == 204


@pytest.mark.anyio
async def test_app_records_card_and_settings_edits_without_copying_inputs(
    tmp_path: Path,
) -> None:
    headers = {"X-Beepcorn-Request": "1"}
    async with activity_client(tmp_path) as (client, _, engine):
        await claim(client, engine)
        card = await client.post(
            "/api/v1/cards",
            json={
                "target": {
                    "kind": "film",
                    "server_id": "fixture",
                    "media_key": "a-card",
                    "title": "Private title",
                }
            },
            headers=headers,
        )
        assert card.status_code == 201
        printed = f"/api/v1/cards/{card.json()['id']}/design-revisions/1/print-state"
        for _ in range(2):
            assert (
                await client.put(printed, json={"printed": True}, headers=headers)
            ).status_code == 200
        settings = await client.patch(
            "/api/v1/settings",
            json={"home_assistant_token": "fixture-token-to-withhold"},
            headers=headers,
        )
        assert settings.status_code == 200
        page = await client.get(ACTIVITY)
        assert [entry["details"]["operation"] for entry in page.json()["entries"]] == [
            "updated",
            "print_marked",
            "created",
        ]
        assert "Private title" not in page.text
        assert "fixture-token-to-withhold" not in page.text


@pytest.mark.anyio
async def test_history_filters_and_paginates_committed_events(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(activity, "_now_ms", lambda: 200)
    async with activity_client(tmp_path) as (client, _, engine):
        assert (await client.get(ACTIVITY)).status_code == 403
        await claim(client, engine)
        assert (await client.post(ACTIVITY, json={"kind": "scan"})).status_code == 405

        with engine.begin() as connection:
            first = record_activity(
                connection,
                ActivityEvent(kind="scan", outcome="success", reader_id=READER_A),
                occurred_at_ms=100,
            )
            record_activity(
                connection,
                ActivityEvent(kind="scan", outcome="success", reader_id=READER_B),
                occurred_at_ms=150,
            )
            second = record_activity(
                connection,
                ActivityEvent(
                    kind="scan",
                    outcome="ignored",
                    reader_id=READER_A,
                    details=ActivityDetails(reason="confirmation_required"),
                ),
                occurred_at_ms=150,
            )
            record_activity(
                connection,
                ActivityEvent(kind="connection", outcome="failure"),
                occurred_at_ms=200,
            )
        filters = {
            "kind": "scan",
            "reader_id": str(READER_A),
            "since_ms": 100,
            "before_ms": 200,
            "limit": 1,
        }
        page = await client.get(ACTIVITY, params=filters)
        assert page.status_code == 200
        payload = page.json()
        assert [entry["id"] for entry in payload["entries"]] == [second]
        assert payload["entries"][0]["details"]["reason"] == "confirmation_required"
        assert payload["next_before_id"] == second
        remaining = await client.get(ACTIVITY, params=filters | {"before_id": second})
        assert [entry["id"] for entry in remaining.json()["entries"]] == [first]
        assert remaining.json()["next_before_id"] is None
        assert (
            await client.get(ACTIVITY, params={"since_ms": 150, "before_ms": 150})
        ).status_code == 422
        assert (await client.get(ACTIVITY, params={"limit": 101})).status_code == 422
        assert (
            await client.get(ACTIVITY, params={"card_id": 2**63})
        ).status_code == 422


def test_event_details_reject_credentials_and_ids_survive_full_purge(
    tmp_path: Path,
) -> None:
    credential = "long-lived-credential"
    for bad in [
        {"token": credential},
        {"reason": credential},
        {"integration": credential},
        {"operation": {"header": credential}},
    ]:
        with pytest.raises(ValidationError) as error:
            ActivityDetails.model_validate(bad)
        assert credential not in str(error.value)
    engine = create_database_engine(tmp_path)
    try:
        migrate_database(engine)
        with engine.begin() as connection:
            original = record_activity(
                connection,
                ActivityEvent(
                    kind="connection",
                    outcome="failure",
                    details=ActivityDetails(
                        integration="home_assistant", reason="authentication_failed"
                    ),
                ),
                occurred_at_ms=0,
            )
            persisted = connection.exec_driver_sql(
                "SELECT details FROM activity_events WHERE id = ?",
                (original,),
            ).scalar_one()
            assert "authentication_failed" in persisted
            assert credential not in persisted
        assert activity.purge_activity(engine, now_ms=30 * activity.DAY_MS) == 0
        assert activity.purge_activity(engine, now_ms=30 * activity.DAY_MS + 1) == 1
        with engine.begin() as connection:
            replacement = record_activity(
                connection,
                ActivityEvent(kind="card_edit", outcome="success", card_id=42),
                occurred_at_ms=30 * activity.DAY_MS + 1,
            )
        assert replacement > original
    finally:
        engine.dispose()


@pytest.mark.anyio
async def test_retention_update_purges_strictly_before_cutoff_and_persists(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = 2 * activity.DAY_MS
    monkeypatch.setattr(activity, "_now_ms", lambda: now)
    async with activity_client(tmp_path) as (client, _, engine):
        await claim(client, engine)
        assert (await client.get(f"{ACTIVITY}/retention")).json() == {"days": 30}
        with engine.begin() as connection:
            event = ActivityEvent(kind="card_edit", outcome="success", card_id=42)
            old = record_activity(connection, event, occurred_at_ms=activity.DAY_MS - 1)
            exact = record_activity(connection, event, occurred_at_ms=activity.DAY_MS)
            recent = record_activity(
                connection, event, occurred_at_ms=activity.DAY_MS + 1
            )
        headers = {"X-Beepcorn-Request": "1"}
        for rejected in [0, 3651, True, 1.5]:
            assert (
                await client.put(
                    f"{ACTIVITY}/retention", json={"days": rejected}, headers=headers
                )
            ).status_code == 422
        assert [
            row["id"] for row in (await client.get(ACTIVITY)).json()["entries"]
        ] == [recent, exact, old]
        assert (
            await client.put(f"{ACTIVITY}/retention", json={"days": 1}, headers=headers)
        ).json() == {"days": 1}

    async with activity_client(tmp_path) as (client, _, _):
        assert (await client.get(f"{ACTIVITY}/retention")).json() == {"days": 1}
        assert [
            row["id"] for row in (await client.get(ACTIVITY)).json()["entries"]
        ] == [recent, exact]


async def receive_stream(
    app: FastAPI,
    *,
    query: bytes = b"",
    headers: tuple[tuple[bytes, bytes], ...] = (),
    chunks: int = 1,
    on_frame: Callable[[bytes], None] | None = None,
) -> tuple[int, list[bytes]]:
    """Run ASGI until enough live chunks arrive, then disconnect like a client."""
    path = f"{ACTIVITY}/stream"
    scope: Scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "https",
        "root_path": "",
        "path": path,
        "raw_path": path.encode(),
        "query_string": query,
        "headers": [(b"host", b"beepcorn.test"), *headers],
        "client": ("127.0.0.1", 12345),
        "server": ("beepcorn.test", 443),
    }
    got_request = False
    disconnect = anyio.Event()
    received: list[bytes] = []
    status = 0

    async def receive() -> Message:
        nonlocal got_request
        if not got_request:
            got_request = True
            return {"type": "http.request", "body": b"", "more_body": False}
        await disconnect.wait()
        return {"type": "http.disconnect"}

    async def send(message: Message) -> None:
        nonlocal status
        if message["type"] == "http.response.start":
            status = message["status"]
        elif (
            message["type"] == "http.response.body"
            and message.get("body")
            and not disconnect.is_set()
        ):
            frame = message["body"]
            received.append(frame)
            if on_frame is not None:
                on_frame(frame)
            if len(received) >= chunks:
                disconnect.set()

    with anyio.fail_after(5):
        await app(scope, receive, send)
    return status, received


def _event_id(frame: bytes) -> int:
    id_line, name, data = frame.strip().split(b"\n")
    assert name == b"event: activity"
    entry = json.loads(data.removeprefix(b"data: "))
    assert entry["id"] == int(id_line.removeprefix(b"id: "))
    return entry["id"]


@pytest.mark.anyio
async def test_live_stream_reconnects_after_last_id_and_filters_events(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(activity, "_now_ms", lambda: 100)
    async with activity_client(tmp_path) as (client, app, engine):
        status, _ = await receive_stream(app)
        assert status == 403
        await claim(client, engine)
        with engine.begin() as connection:
            scan = ActivityEvent(kind="scan", outcome="success")
            first = record_activity(connection, scan)
            record_activity(
                connection, ActivityEvent(kind="connection", outcome="failure")
            )
            second = record_activity(connection, scan)
            third = record_activity(connection, scan)
        status, frames = await receive_stream(app, query=b"kind=scan")
        assert status == 200
        assert [_event_id(frame) for frame in frames] == [first]
        status, frames = await receive_stream(
            app,
            query=b"kind=scan&after_id=0",
            headers=((b"last-event-id", str(first).encode()),),
            chunks=2,
        )
        assert status == 200
        assert [_event_id(frame) for frame in frames] == [second, third]
        status, frames = await receive_stream(
            app, query=f"kind=scan&after_id={third}".encode()
        )
        assert status == 200
        assert frames == [b": heartbeat\n\n"]


@pytest.mark.anyio
async def test_live_stream_delivers_event_written_after_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(activity, "POLL_SECONDS", 0)
    async with activity_client(tmp_path) as (client, app, engine):
        await claim(client, engine)
        created: list[int] = []

        def record_after_heartbeat(frame: bytes) -> None:
            if frame == b": heartbeat\n\n":
                with engine.begin() as connection:
                    created.append(
                        record_activity(
                            connection, ActivityEvent(kind="pairing", outcome="success")
                        )
                    )

        status, frames = await receive_stream(
            app, chunks=2, on_frame=record_after_heartbeat
        )
        assert status == 200
        assert frames[0] == b": heartbeat\n\n"
        assert [_event_id(frames[1])] == created
