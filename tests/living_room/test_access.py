# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
from pathlib import Path

import httpx
import pytest
from test_host import GUARD, ORIGIN
from test_plex_transport import ATLAS

from dev.living_room import RoomConfig
from dev.living_room.access import API, COOKIE, TTL, Access
from dev.living_room.admin import command, serve_admin
from dev.living_room.host import Room, create_host

pytestmark = pytest.mark.anyio


async def test_separate_one_use_session_and_expiry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from dev.living_room.host import BLOCKED

    for name in BLOCKED:
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.lower(), raising=False)
    room = Room(RoomConfig(tmp_path), ATLAS)
    now = 100.0
    room.access = Access(lambda: now)
    host = create_host(room)
    # A deep TMPDIR can exceed Linux's AF_UNIX address limit.
    monkeypatch.chdir(tmp_path)
    path = Path("admin.sock")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=host), base_url=ORIGIN, headers=GUARD
    ) as client:
        assert (await client.get(API + "/health")).status_code == 503
        async with host.router.lifespan_context(host), serve_admin(room, path):
            assert (await client.get(API + "/health")).json() == {"ready": True}
            assert (await client.get(API + "/session")).status_code == 401
            assert (await client.get(API + "/events")).status_code == 401
            assert (await client.post(API + "/actions", json={})).status_code == 401
            code = await asyncio.to_thread(command, "access", path)
            assert len(code) == 43 and not path.stat().st_mode & 0o077
            now += 300
            assert (
                await client.post(API + "/access", json={"code": code})
            ).status_code == 401
            code = await asyncio.to_thread(command, "access", path)
            granted = await client.post(API + "/access", json={"code": code})
            assert granted.status_code == 200
            assert all(
                term in granted.headers["set-cookie"]
                for term in ("Secure", "HttpOnly", "SameSite=strict", "Path=/", COOKIE)
            )
            csrf = granted.json()["csrf"]
            assert csrf != code and code not in granted.text
            assert (await client.get(API + "/session")).json() == {"csrf": csrf}
            assert (
                await client.post(API + "/access", json={"code": code})
            ).status_code == 401
            assert (await client.get("/api/v1/settings")).status_code == 403
            assert (await client.post(API + "/actions", json={})).status_code == 403
            assert (
                await client.post(
                    API + "/actions", headers={"X-Room-CSRF": "wrong"}, json={}
                )
            ).status_code == 403
            assert (
                await client.post(API + "/invalid", headers={"X-Room-CSRF": csrf})
            ).status_code == 404
            bootstrap = await asyncio.to_thread(command, "bootstrap", path)
            assert len(bootstrap) == 43 and bootstrap != code
            assert (
                await client.post(
                    "/api/v1/auth/setup",
                    json={"mode": "disabled", "bootstrap_secret": bootstrap},
                )
            ).status_code == 204
            assert not await asyncio.to_thread(command, "bootstrap", path)
            now += TTL
            assert (await client.get(API + "/session")).status_code == 401
            assert (await client.get("/api/v1/settings")).status_code == 200
            assert not await asyncio.to_thread(command, "invalid", path)
    assert not path.exists()


async def test_scheme_host_origin_and_limits(tmp_path: Path) -> None:
    room = Room(RoomConfig(tmp_path), ATLAS)
    host = create_host(room)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=host), base_url=ORIGIN
    ) as client:
        for url in (
            "http://localhost:8443",
            "https://localhost",
            "https://invalid.example",
        ):
            assert (await client.get(url + API + "/health")).status_code == 403
        for headers in (
            {},
            {"Origin": ORIGIN},
            {"X-Beepcorn-Request": "1"},
            GUARD | {"Origin": "https://invalid.example"},
            GUARD | {"Sec-Fetch-Site": "cross-site"},
        ):
            assert (
                await client.post(API + "/access", headers=headers, json={})
            ).status_code == 403
        assert (
            await client.post(API + "/access", headers=GUARD, content=b"x" * 513)
        ).status_code == 413
        invalid = await client.post(
            API + "/access", headers=GUARD, json={"code": "canary"}
        )
        assert invalid.status_code == 422 and "canary" not in invalid.text
        assert invalid.headers["x-frame-options"] == "DENY"
        assert "connect-src 'self'" in invalid.headers["content-security-policy"]
        assert "access-control-allow-origin" not in invalid.headers
        assert invalid.headers["cache-control"] == "no-store"
        code = room.access.issue()
        assert (
            await client.post(API + "/access", headers=GUARD, json={"code": code})
        ).status_code == 200
        room.access.rotate()
        assert (await client.get(API + "/session")).status_code == 401


async def test_expired_or_rotated_stream_drops_pending_payload() -> None:
    from starlette.requests import Request

    now = 0
    access = Access(lambda: now)
    for rotate in (True, False):
        granted = access.exchange(access.issue())
        assert granted
        request = Request(
            {
                "type": "http",
                "headers": [(b"cookie", f"{COOKIE}={granted[0]}".encode())],
            }
        )

        async def events(rotate=rotate):
            nonlocal now
            yield b"before"
            if rotate:
                access.rotate()
            else:
                now += TTL
            yield b"after"

        assert [event async for event in access.stream(request, events())] == [
            b"before"
        ]


@pytest.mark.parametrize("rotate", [True, False])
async def test_slow_upload_rechecks_session(tmp_path: Path, rotate: bool) -> None:
    room = Room(RoomConfig(tmp_path), ATLAS)
    now = 0
    room.access = Access(lambda: now)
    host = create_host(room)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=host), base_url=ORIGIN, headers=GUARD
    ) as client:
        granted = await client.post(API + "/access", json={"code": room.access.issue()})

        async def chunks():
            nonlocal now
            yield b'{"name":'
            if rotate:
                room.access.rotate()
            else:
                now += TTL
            yield b'"film-night"}'

        result = await client.post(
            API + "/scenarios/select",
            headers={"X-Room-CSRF": granted.json()["csrf"]},
            content=chunks(),
        )
        assert result.status_code == 401
        assert room.workbench and room.workbench.selected is None
