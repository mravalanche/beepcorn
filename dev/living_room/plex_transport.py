# SPDX-License-Identifier: AGPL-3.0-only
"""In-memory Plex subset for the fictional library. No HTTP network backend."""

import asyncio
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from weakref import WeakKeyDictionary

import httpx

from dev.living_room.faults import OBSERVED, Effects
from dev.living_room.library import LIBRARIES, PROFILES, SERVER, Library, poster_png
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
_PAGE = re.compile(
    re.escape(_ORIGIN)
    + r"/library/sections/([12])/all\?type=\1&X-Plex-Container-Start=([0-9]{1,6})&X-Plex-Container-Size=100"
)
_ART = re.compile(
    re.escape(_ORIGIN) + r"/library/metadata/([0-9]{1,20})/(?:posters|thumb/([1-9]))"
)


@dataclass(slots=True)
class _Scope:
    client: str
    restricted: bool
    started_ms: int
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
        self.latency_ms: dict[Operation, int] = {}
        self.page_fault: (
            tuple[str, int, Literal["oversize", "offset", "incomplete"]] | None
        ) = None
        self._starts: WeakKeyDictionary[asyncio.Task, int] = WeakKeyDictionary()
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

    def _page(self, section: str, offset: int, token: str) -> httpx.Response:
        if token == _RESTRICTED_SERVER_TOKEN and section != "2":
            return httpx.Response(403)
        items = self.library.page(section, offset)
        total = self.library.count(section)
        if self.page_fault and self.page_fault[:2] == (section, offset):
            match self.page_fault[2]:
                case "oversize":
                    total = 100_001
                case "offset":
                    offset += 1
                case "incomplete":
                    items = ()
        return httpx.Response(
            200,
            json={
                "MediaContainer": {
                    "offset": offset,
                    "size": len(items),
                    "totalSize": total,
                    "Metadata": [
                        {
                            "ratingKey": item.rating_key,
                            "type": "movie" if item.kind == "film" else "show",
                            "title": item.title,
                            "year": item.year,
                            "guid": item.guid,
                        }
                        for item in items
                    ],
                }
            },
        )

    def _artwork(
        self, rating_key: str, version: str | None, token: str
    ) -> httpx.Response:
        try:
            title = self.library.title(rating_key)
        except KeyError:
            return httpx.Response(404)
        if token == _RESTRICTED_SERVER_TOKEN and title.kind != "series":
            return httpx.Response(403)
        if version is None:
            photos = "".join(
                f'<Photo thumb="/library/metadata/{rating_key}/thumb/{option}" selected="{int(index == 0)}"/>'
                for index, option in enumerate(title.posters)
            )
            return httpx.Response(
                200,
                text=f'<MediaContainer size="{len(title.posters)}">{photos}</MediaContainer>',
            )
        if int(version) not in title.posters:
            return httpx.Response(404)
        data = poster_png(self.atlas, int(version))
        return httpx.Response(200, content=data, headers={"Content-Type": "image/png"})

    async def _failure(self, injected: Effects) -> httpx.Response | None:
        if injected.dropped:
            # The enclosing virtual read deadline expires before the reply.
            await self.world.clock.sleep(11)
        if injected.disconnect:
            raise httpx.ConnectError("Simulated Plex disconnect")
        if injected.failed:
            return httpx.Response(503)
        if injected.corrupt or injected.conflict or injected.stale:
            return httpx.Response(200, content=b"invalid fixture data")
        return None

    def _server(self, request: httpx.Request, token: str) -> httpx.Response:
        if page := _PAGE.fullmatch(str(request.url)):
            return self._page(page[1], int(page[2]), token)
        if poster := _ART.fullmatch(str(request.url)):
            return self._artwork(poster[1], poster[2], token)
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
        if _PAGE.fullmatch(url):
            return "catalogue"
        if _ART.fullmatch(url):
            return "poster"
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
        if request.url.path == "/api/v2/user":
            self._starts[task] = self.world.clock.now_ms
        scope = self._scopes.get(task)
        if scope and operation == "identity":
            scope.verified = False
        if operation == "request":
            response = httpx.Response(400)
        elif not self.online:
            response = httpx.Response(503)
        else:
            # HTTPX timeouts only govern network I/O. Bound all injected delays,
            # including a lost response, within the same read and sync deadlines.
            clock = self.world.clock
            remaining = 10_000
            if operation == "catalogue" and scope:
                remaining = min(remaining, scope.started_ms + 120_000 - clock.now_ms)
            try:
                if remaining <= 0:
                    raise TimeoutError
                async with clock.timeout(remaining / 1000):
                    response = await self._exchange(request, operation, task, scope)
            except TimeoutError:
                self.world.emit("plex", "plex", operation, "timeout")
                raise httpx.ReadTimeout("Virtual Plex deadline reached") from None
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

    async def _exchange(
        self,
        request: httpx.Request,
        operation: Operation,
        task: asyncio.Task,
        scope: _Scope | None,
    ) -> httpx.Response:
        actions: tuple[Operation, ...] = (
            ("catalogue", "refresh") if operation == "catalogue" else (operation,)
        )
        before = await self.world.faults.apply("plex", actions)
        failed = await self._failure(before)
        if failed is not None:
            return failed
        delay = self.latency_ms.get(operation, 0)
        if type(delay) is not int or delay < 0:
            raise ValueError("Invalid transport delay")
        if delay:
            self.world.emit("plex", "plex", operation, "pending")
            await self.world.clock.sleep(delay / 1000)
        if not self.online:
            return httpx.Response(503)
        token = request.headers.get("X-Plex-Token", "")
        client = request.headers["X-Plex-Client-Identifier"]
        if operation in ("pin", "identity") and "X-Plex-Token" in request.headers:
            response = httpx.Response(401)
        elif operation == "pin":
            response = self._pin_response(request)
        elif operation == "discover":
            response = self._account(str(request.url), token)
            if response.is_success and request.url.path == "/api/v2/resources":
                self._scopes[task] = _Scope(
                    client,
                    token == RESTRICTED_TOKEN,
                    self._starts.pop(task, self.world.clock.now_ms),
                )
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
        after = await self.world.faults.apply("plex", actions, OBSERVED)
        failed = await self._failure(after)
        if failed is not None:
            self._scopes.pop(task, None)
            return failed
        return response
