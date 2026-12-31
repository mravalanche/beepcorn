# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from starlette.responses import StreamingResponse
from starlette.types import Send
from test_host import isolated  # noqa: F401
from test_household import home

from dev.living_room.access import API
from dev.living_room.control import BACKLOG, changes
from dev.living_room.host import Room

pytestmark = pytest.mark.anyio


async def unlock(room: Room, client: httpx.AsyncClient):
    reply = await client.post(API + "/access", json={"code": room.access.issue()})
    client.headers["X-Room-CSRF"] = reply.json()["csrf"]


def action(room: Room, target: str, op: str, **args):
    return {
        "target": target,
        "action_id": str(uuid4()),
        "generation": str(room.world.generation),
        "version": room.world.actor(target).version,
        "command": {"op": op, **args},
    }


async def send(room: Room, client: httpx.AsyncClient, target: str, op: str, **args):
    reply = await client.post(API + "/actions", json=action(room, target, op, **args))
    assert reply.status_code == 202
    await asyncio.gather(*room.controls.pending)
    await room.world.clock.settle()
    return reply.json()


async def test_controls_remain_live_while_scan_is_waiting(tmp_path: Path):
    async with home(tmp_path) as (house, client):
        room = house.room
        await unlock(room, client)
        reply = await client.get(API + "/snapshot")
        view = reply.json()
        assert reply.status_code == 200 and view["fixture"] == "family"
        assert view["projection"]["rooms"][0]["shield"]["alias"] == "shield"
        assert house.password and house.password.get_secret_value() not in reply.text
        assert not any(
            tag.content and tag.content in reply.text
            for tag in room.readers.props.values()
        )
        await send(
            room, client, "shield", "fault", on="wake_player", effect="delay", ms=3000
        )
        body = action(room, "desk", "present", card="film")
        sequence = None
        for attempt in range(2):
            result = await client.post(API + "/actions", json=body)
            assert result.status_code == 202
            if not attempt:
                sequence = result.json()["sequence"]
            else:
                assert result.json()["sequence"] == sequence
        await room.world.clock.settle()
        assert not room.sessions.current("lounge")
        for bad in (
            {"action_id": str(uuid4())},
            {"generation": str(uuid4())},
            {"target": "hall"},
        ):
            assert (
                await client.post(API + "/actions", json=body | bad)
            ).status_code == 409
        await send(room, client, "clock", "advance", ms=2999)
        assert not room.sessions.current("lounge")
        await send(room, client, "clock", "step")
        assert room.sessions.current("lounge")
        assert (
            len(
                [
                    e
                    for e in room.world.recent(BACKLOG)
                    if e.action == "start" and e.outcome == "attempt"
                ]
            )
            == 1
        )
        room.world.faults.verify()


async def test_bounded_live_cursor_and_header_replay(tmp_path: Path):
    async with home(tmp_path, "clean") as (house, client):
        room = house.room
        await unlock(room, client)
        world = room.world
        cursor = world.sequence
        source = changes(room, world.generation, cursor)
        event = world.emit("app", "app", "request", "attempt")
        assert event.model_dump_json().encode() in await anext(source)
        for _ in range(BACKLOG + 1):
            world.emit("app", "app", "state", "observed")
        assert b"event: gap" in await anext(source)
        await source.aclose()
        params = {"generation": str(world.generation), "cursor": world.sequence}
        result = await client.get(
            API + "/events", params=params, headers={"Last-Event-ID": str(cursor)}
        )
        assert result.status_code == 200 and "event: gap" in result.text
        assert room.controls.streams == 0
        assert (
            await client.get(
                API + "/events", params=params, headers={"Last-Event-ID": "-3"}
            )
        ).status_code == 422
        assert b"event: gap" in await anext(changes(room, uuid4(), cursor))


async def test_stream_limit_includes_clients_waiting_for_headers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    async with home(tmp_path, "clean") as (house, client):
        room = house.room
        await unlock(room, client)
        waiting = asyncio.Event()
        release = asyncio.Event()
        started = 0
        stream = StreamingResponse.stream_response

        async def slow_headers(response: StreamingResponse, send: Send) -> None:
            nonlocal started
            started += 1
            if started == 16:
                waiting.set()
            if started <= 16:
                await release.wait()
            await stream(response, send)

        monkeypatch.setattr(StreamingResponse, "stream_response", slow_headers)
        # A stale generation closes each stream as soon as headers can be sent.
        url = f"{API}/events?generation={uuid4()}"
        clients = [asyncio.create_task(client.get(url)) for _ in range(16)]
        try:
            await asyncio.wait_for(waiting.wait(), timeout=5)
            assert (await client.get(url)).status_code == 429
        finally:
            clients[0].cancel()
            release.set()
            results = await asyncio.gather(*clients, return_exceptions=True)
        assert isinstance(results[0], asyncio.CancelledError)
        assert all(
            isinstance(r, httpx.Response) and r.status_code == 200 for r in results[1:]
        )
        assert room.controls.streams == 0
        assert (await client.get(url)).status_code == 200


async def test_bad_requests_have_no_effect(tmp_path: Path):
    async with home(tmp_path, "clean") as (house, client):
        room = house.room
        await unlock(room, client)
        before = room.world.sequence
        for payload in (
            action(room, "desk", "profile", profile="alex"),
            action(room, "desk", "present", card="canary"),
            action(room, "desk", "advance", ms=42),
            action(room, "lounge", "television", control="input", value=True),
            action(room, "app", "reset", fixture="canary"),
            action(room, "app", "shell", cmd="canary"),
        ):
            answer = await client.post(API + "/actions", json=payload)
            assert answer.status_code == 422 and "canary" not in answer.text
        assert room.world.sequence == before


async def test_restart_retains_world_and_reset_rotates_access(tmp_path: Path):
    async with home(tmp_path) as (house, client):
        room = house.room
        await unlock(room, client)
        await send(room, client, "desk", "present", card="series")
        before = room.world
        current = room.sessions.current("lounge")
        assert current and room.app
        previous = room.app
        stale = action(room, "desk", "report")
        await send(room, client, "app", "restart_app")
        assert (
            room.app and room.app is not previous and not room.app.state.playback.owners
        )
        assert room.sessions.current("lounge") == current and room.world is before
        assert (await client.get(API + "/snapshot")).status_code == 200
        await send(room, client, "desk", "report")
        assert room.sessions.current("lounge") == current
        sentinel = room.config.data / "foreign"
        sentinel.write_text("untouched")
        await send(room, client, "app", "reset", fixture="clean")
        assert sentinel.read_text() == "untouched"
        assert room.world is not before and not before.clock.task_names
        assert not room.world.faults.active and not room.world.clock.now_ms
        assert (await client.get(API + "/snapshot")).status_code == 401
        assert (await client.get("/api/v1/auth/status")).json()["mode"] == "unclaimed"
        await unlock(room, client)
        assert (await client.post(API + "/actions", json=stale)).status_code == 409
        await send(room, client, "app", "reset", fixture="family")
        assert (
            room.household
            and room.household.cards
            and room.household.password != house.password
        )
        assert not room.sessions.current("lounge") and room.world.clock.speed == 0


def test_typescript_example_tracks_runtime_contract():
    from dev.living_room.contract import CLIENT, contract

    assert CLIENT.read_text() == contract()
