# SPDX-License-Identifier: AGPL-3.0-only
"""Browser access to simulation controls, independent of household authentication."""

import asyncio
import secrets
import time
from collections.abc import AsyncGenerator, Callable
from contextlib import aclosing
from dataclasses import dataclass
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from pydantic import Field, SecretStr
from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from dev.living_room.world import Record

if TYPE_CHECKING:
    from dev.living_room.host import Room

COOKIE = "__Host-beepcorn-room"
API = "/room/api/v1"
LOCAL_ORIGIN = "https://localhost:8443"
TTL = 4 * 3600
CSP = "default-src 'self'; base-uri 'none'; frame-ancestors 'none'; object-src 'none'; form-action 'self'; connect-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'"


@dataclass(frozen=True, slots=True, repr=False)
class Session:
    csrf: str
    expires: float


class Access:
    def __init__(self, now: Callable[[], float] = time.monotonic):
        self.now = now
        self.epoch = 0
        self._code = ""
        self._until = 0.0
        self._sessions: dict[str, Session] = {}

    async def stream(
        self, request: Request, source: AsyncGenerator[bytes, None]
    ) -> AsyncGenerator[bytes, None]:
        session = self.get(request)
        async with aclosing(source):
            while session and self.get(request) is session:
                try:
                    async with asyncio.timeout(session.expires - self.now()):
                        event = await anext(source)
                except (StopAsyncIteration, TimeoutError):
                    return
                if self.get(request) is session:
                    yield event

    def rotate(self) -> None:
        self.epoch += 1
        self._code = ""
        self._sessions.clear()

    def issue(self) -> str:
        self._code = secrets.token_urlsafe(32)
        self._until = self.now() + 300
        return self._code

    def exchange(self, code: str) -> tuple[str, Session] | None:
        if (
            not self._code
            or self.now() >= self._until
            or not code.isascii()
            or not secrets.compare_digest(self._code, code)
        ):
            return None
        self._code = ""
        key = secrets.token_urlsafe(32)
        session = Session(secrets.token_urlsafe(32), self.now() + TTL)
        if len(self._sessions) >= 16:
            self._sessions.pop(next(iter(self._sessions)))
        self._sessions[key] = session
        return key, session

    def get(self, request: Request) -> Session | None:
        key = request.cookies.get(COOKIE, "")
        session = self._sessions.get(key)
        if session and session.expires <= self.now():
            del self._sessions[key]
            return None
        return session


class Exchange(Record):
    code: SecretStr = Field(min_length=43, max_length=43)


def error(status: int) -> JSONResponse:
    return JSONResponse(
        {"detail": "Room request rejected."},
        status_code=status,
        headers={"Cache-Control": "no-store"},
    )


async def body_limit(receive: Receive, limit: int) -> tuple[bytes, Receive]:
    data = bytearray()
    while True:
        message = await receive()
        if message["type"] != "http.request":
            raise ConnectionError("Request interrupted")
        chunk = message.get("body", b"")
        if len(data) + len(chunk) > limit:
            raise OverflowError
        data.extend(chunk)
        if not message.get("more_body"):
            break
    body = bytes(data)
    delivered = False

    async def replay() -> Message:
        nonlocal delivered
        if delivered:
            return await receive()
        delivered = True
        return {"type": "http.request", "body": body, "more_body": False}

    return body, replay


class Guard:
    def __init__(self, app: ASGIApp, *, access: Access, origin: str):
        self.app = app
        self.access = access
        parsed = urlsplit(origin)
        if (
            not parsed.hostname
            or parsed.username
            or origin != "https://" + parsed.netloc
        ):
            raise ValueError("Expected a single HTTPS origin")
        self.host = parsed.netloc
        self.origin = origin

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = Headers(scope=scope)
        path = scope["path"]
        room = path.startswith("/room/")
        write = scope["method"] not in ("GET", "HEAD")
        origin = headers.getlist("origin")

        async def secure(message: Message) -> None:
            if message["type"] == "http.response.start":
                out = MutableHeaders(scope=message)
                out["Content-Security-Policy"] = CSP
                # WebKit uses an opaque Origin for some same-origin writes under no-referrer.
                out["Referrer-Policy"] = "same-origin"
                out["X-Frame-Options"] = "DENY"
                out["X-Content-Type-Options"] = "nosniff"
                if room:
                    out["Cache-Control"] = "no-store"
            await send(message)

        if (
            scope["scheme"] != "https"
            or headers.getlist("host") != [self.host]
            or (origin and origin != [self.origin])
            or headers.get("sec-fetch-site") == "cross-site"
            or (
                write
                and (
                    origin != [self.origin]
                    or headers.getlist("x-beepcorn-request") != ["1"]
                )
            )
        ):
            return await error(403)(scope, receive, secure)
        session = None
        epoch = self.access.epoch
        if (
            room
            and path.startswith(API + "/")
            and path not in (API + "/access", API + "/health")
        ):
            session = self.access.get(Request(scope))
            if not session:
                return await error(401)(scope, receive, secure)
            if write and headers.getlist("x-room-csrf") != [session.csrf]:
                return await error(403)(scope, receive, secure)
        if write:
            limit = 1 << 20 if room else 8 << 20
            if path == API + "/access":
                limit = 512
            try:
                _, receive = await body_limit(receive, limit)
            except OverflowError:
                return await error(413)(scope, receive, secure)
            except ConnectionError:
                return
            # A reset or expiry can happen while buffering a fragmented request.
            if session and self.access.get(Request(scope)) is not session:
                return await error(401)(scope, receive, secure)
            if self.access.epoch != epoch:
                return await error(409)(scope, receive, secure)
        await self.app(scope, receive, secure)


def install(host: FastAPI, room: "Room", origin: str) -> None:
    host.add_middleware(Guard, access=room.access, origin=origin)

    @host.exception_handler(RequestValidationError)
    async def invalid(request: Request, exc: RequestValidationError) -> Response:
        return error(422)

    @host.get(API + "/health")
    async def health() -> Response:
        ready = room.app is not None and room.ready
        return JSONResponse({"ready": ready}, status_code=200 if ready else 503)

    @host.post(API + "/access")
    async def exchange(body: Exchange) -> Response:
        granted = room.access.exchange(body.code.get_secret_value())
        if not granted:
            return error(401)
        key, session = granted
        response = JSONResponse({"csrf": session.csrf})
        response.set_cookie(
            COOKIE, key, max_age=TTL, secure=True, httponly=True, samesite="strict"
        )
        return response

    @host.get(API + "/session")
    async def session(request: Request) -> Response:
        active = room.access.get(request)
        if not active:
            return error(401)
        return JSONResponse({"csrf": active.csrf})
