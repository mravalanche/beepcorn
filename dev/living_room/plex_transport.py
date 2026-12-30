# SPDX-License-Identifier: AGPL-3.0-only
"""In-memory Plex subset for the fictional library. No HTTP network backend."""

import asyncio
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from weakref import WeakKeyDictionary

import httpx

from dev.living_room.library import LIBRARIES, PROFILES, SERVER, Library
from dev.living_room.world import Operation, Outcome, World

# Public fixture values. The setup host also rejects non-fixture input before
# handing the request to the real settings service.
ACCOUNT_TOKEN = "room-catalogue"
RESTRICTED_TOKEN = "room-restricted"
SERVER_TOKEN = "room-library"
_RESTRICTED_SERVER_TOKEN = "room-series"
_SERVER_TOKENS = {
    ACCOUNT_TOKEN: SERVER_TOKEN,
    RESTRICTED_TOKEN: _RESTRICTED_SERVER_TOKEN,
}
_ORIGIN = SERVER.https_origins[0]
_PINS = "https://plex.tv/api/v2/pins"
_PIN_SECONDS = 180


@dataclass(slots=True)
class _Scope:
    client: str
    restricted: bool
    verified: bool = False

    @property
    def token(self) -> str:
        return _RESTRICTED_SERVER_TOKEN if self.restricted else SERVER_TOKEN


class PlexTransport(httpx.AsyncBaseTransport):
    def __init__(self, world: World, library: Library, atlas: Path) -> None:
        self.world = world
        self.library = library
        self.atlas = atlas
        self.online = True
        self.identity = SERVER.id
        self._pin = 0
        self._expires_ms = 0
        self._decision: Literal["pending", "authorized", "denied"] = "pending"
        # plex.py does all requests in one task for each operation. A parallel
        # sync cannot authorise a poster fetch that skipped its identity check.
        self._scopes: WeakKeyDictionary[asyncio.Task, _Scope] = WeakKeyDictionary()

    def decide_pin(self, decision: Literal["authorized", "denied"]) -> None:
        if (
            decision not in ("authorized", "denied")
            or self._decision != "pending"
            or self.world.clock.now_ms >= self._expires_ms
        ):
            raise ValueError("No matching pending PIN")
        self._decision = decision

    def _pin_response(self, request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            self._pin += 1
            self._decision = "pending"
            self._expires_ms = self.world.clock.now_ms + _PIN_SECONDS * 1000
            return httpx.Response(
                201,
                json={"id": self._pin, "code": "room-pin", "expiresIn": _PIN_SECONDS},
            )
        if (
            str(request.url) != f"{_PINS}/{self._pin}"
            or self.world.clock.now_ms >= self._expires_ms
        ):
            return httpx.Response(410)
        if self._decision == "denied":
            return httpx.Response(403)
        token = ACCOUNT_TOKEN if self._decision == "authorized" else None
        return httpx.Response(200, json={"id": self._pin, "authToken": token})

    def _account(self, url: str, token: str) -> httpx.Response:
        if token not in _SERVER_TOKENS:
            return httpx.Response(401)
        if url == "https://plex.tv/api/v2/user":
            profile = PROFILES["restricted" if token == RESTRICTED_TOKEN else "account"]
            return httpx.Response(200, json={"id": int(profile.id)})
        if url == "https://plex.tv/api/v2/home/users":
            if token == RESTRICTED_TOKEN:
                return httpx.Response(403)
            users = "".join(
                f'<user id="{profile.id}"/>' for profile in PROFILES.values()
            )
            return httpx.Response(200, text=f"<home><users>{users}</users></home>")
        return httpx.Response(
            200,
            json=[
                {
                    "clientIdentifier": SERVER.id,
                    "name": SERVER.name,
                    "provides": "server",
                    "accessToken": _SERVER_TOKENS[token],
                    "connections": [{"uri": _ORIGIN}],
                }
            ],
        )

    def _server(self, request: httpx.Request, token: str) -> httpx.Response:
        sections = [
            {
                "key": section.id,
                "type": "movie" if section.kind == "film" else "show",
                "title": section.name,
            }
            for section in LIBRARIES
            if token == SERVER_TOKEN or section.kind == "series"
        ]
        return httpx.Response(
            200, json={"MediaContainer": {"size": len(sections), "Directory": sections}}
        )

    @staticmethod
    def _operation(request: httpx.Request) -> Operation:
        url = str(request.url)
        if (
            request.headers.get("X-Plex-Product") != "Beepcorn"
            or not re.fullmatch(
                r"[A-Za-z0-9._-]{1,128}",
                request.headers.get("X-Plex-Client-Identifier", ""),
            )
            or any(
                key in request.headers
                for key in (
                    "Cookie",
                    "Authorization",
                    "Proxy-Authorization",
                    "Transfer-Encoding",
                )
            )
            or request.headers.get("Content-Length", "0") != "0"
        ):
            return "request"
        if request.method == "POST" and url == f"{_PINS}?strong=true":
            return "pin"
        if request.method != "GET":
            return "request"
        if re.fullmatch(r"https://plex\.tv/api/v2/pins/[0-9]{1,20}", url):
            return "pin"
        if url in (
            "https://plex.tv/api/v2/user",
            "https://plex.tv/api/v2/home/users",
            "https://clients.plex.tv/api/v2/resources?includeHttps=1",
        ):
            return "discover"
        if url == f"{_ORIGIN}/identity":
            return "identity"
        if url == f"{_ORIGIN}/library/sections":
            return "libraries"
        return "request"

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        operation = self._operation(request)
        task = asyncio.current_task()
        assert task is not None
        if operation in ("pin", "request") or request.url.path in (
            "/api/v2/user",
            "/api/v2/resources",
        ):
            self._scopes.pop(task, None)
        scope = self._scopes.get(task)
        if scope and operation == "identity":
            scope.verified = False
        if operation == "request":
            response = httpx.Response(400)
        elif not self.online:
            response = httpx.Response(503)
        else:
            token = request.headers.get("X-Plex-Token", "")
            client = request.headers["X-Plex-Client-Identifier"]
            if operation in ("pin", "identity") and "X-Plex-Token" in request.headers:
                response = httpx.Response(401)
            elif operation == "pin":
                response = self._pin_response(request)
            elif operation == "discover":
                response = self._account(str(request.url), token)
                if response.is_success and request.url.path == "/api/v2/resources":
                    self._scopes[task] = _Scope(client, token == RESTRICTED_TOKEN)
            elif operation == "identity":
                if scope and scope.client == client and self.identity == SERVER.id:
                    scope.verified = True
                response = httpx.Response(
                    200, text=f'<MediaContainer machineIdentifier="{self.identity}"/>'
                )
            elif (
                scope is None
                or not scope.verified
                or scope.client != client
                or token != scope.token
                or self.identity != SERVER.id
            ):
                response = httpx.Response(401)
            else:
                response = self._server(request, token)
        outcome: Outcome = "delivered"
        if response.status_code == 503:
            outcome = "unavailable"
        elif response.status_code == 410:
            outcome = "expired"
        elif response.is_error:
            outcome = "rejected"
        elif operation == "identity" and self.identity != SERVER.id:
            outcome = "mismatch"
        self.world.emit("plex", "plex", operation, outcome)
        return response
