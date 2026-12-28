# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
import json
import logging
import re
from collections import Counter
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from hashlib import sha256
from typing import Any, Literal
from urllib.parse import parse_qs, urlencode, urlsplit
from xml.etree import ElementTree

import httpx

from beepcorn.artwork import MAX_IMAGE_BYTES

ACCOUNT_USER = "https://plex.tv/api/v2/user"
HOME_USERS = "https://plex.tv/api/v2/home/users"
RESOURCES = "https://clients.plex.tv/api/v2/resources"
_PINS = "https://plex.tv/api/v2/pins"
_PIN_AUTHORIZATION_URL = "https://app.plex.tv/auth"
_CATALOGUE_PAGE_SIZE = 100
_MAX_CATALOGUE_ITEMS = 100_000
_MAX_CATALOGUE_PAGES = 2_000
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
IDENTIFIER = re.compile(r"[A-Za-z0-9._-]{1,128}")
NUMERIC_ID = re.compile(r"[0-9]{1,20}")
_TOKEN = re.compile(r"[!-~]{1,8192}")
_POSTER_BUNDLE_URL = re.compile(
    r"(?:metadata|media|upload)://posters/[A-Za-z0-9_-][A-Za-z0-9_.-]{0,191}"
)
_POSTER_ID = re.compile(r"[0-9a-f]{64}")


class PlexProbeError(RuntimeError):
    """An error that can be reported without exposing Plex requests or bodies."""


class PlexAuthenticationError(PlexProbeError):
    """Plex refused credentials for a required request."""


class PlexSelectionError(PlexProbeError):
    """The selected Plex server or origin could not be verified."""


class PlexPosterUnavailableError(PlexProbeError):
    """The requested Plex poster or media item is unavailable."""


@dataclass(frozen=True, slots=True)
class PlexServer:
    id: str
    name: str
    https_origins: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class PlexLibrary:
    id: str
    name: str
    kind: Literal["film", "series"]


@dataclass(frozen=True, slots=True)
class PlexDiscovery:
    account_profile_id: str
    home_profile_ids: tuple[str, ...] | None
    servers: tuple[PlexServer, ...]
    libraries: tuple[PlexLibrary, ...] | None


@dataclass(frozen=True, slots=True)
class CatalogueItem:
    library_id: str
    rating_key: str
    title: str
    kind: Literal["film", "series"]
    year: int | None
    guid: str | None


@dataclass(frozen=True, slots=True)
class PlexPin:
    id: str
    authorization_url: str = field(repr=False)
    expires_in: int


@dataclass(frozen=True, slots=True)
class PlexPinStatus:
    status: Literal["pending", "authorized", "denied", "expired"]
    token: str | None = field(default=None, repr=False)


@dataclass(frozen=True, slots=True)
class PlexPoster:
    id: str
    selected: bool


def suppress_wire_debug() -> None:
    # HTTP Core's debug trace includes raw response headers.
    logging.getLogger("httpcore").setLevel(logging.WARNING)


def is_token(value: str) -> bool:
    return _TOKEN.fullmatch(value) is not None


def normalize_origin(value: str) -> str | None:
    try:
        parts = urlsplit(value)
        url = httpx.URL(value)
        if (
            url.scheme != "https"
            or not url.host
            or "@" in parts.netloc
            or "?" in value
            or "#" in value
            or parts.path not in ("", "/")
            or url.raw_path != b"/"
            or (url.port is not None and not 1 <= url.port <= 65535)
        ):
            return None
    except (httpx.InvalidURL, ValueError):
        return None
    return str(url).rstrip("/")


async def _clear_cookie(request: httpx.Request) -> None:
    # Each Plex endpoint authenticates solely with its scoped token.
    request.headers.pop("Cookie", None)


def _http_client(
    client_id: str, transport: httpx.AsyncBaseTransport | None
) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        headers={
            "X-Plex-Client-Identifier": client_id,
            "X-Plex-Product": "Beepcorn",
        },
        timeout=10.0,
        follow_redirects=False,
        trust_env=False,
        transport=transport,
        event_hooks={"request": [_clear_cookie]},
    )


def _decode_json(raw: bytes | None) -> Any:
    try:
        return json.loads(raw or b"")
    except (ValueError, RecursionError):
        raise PlexProbeError("Plex returned an invalid JSON response.") from None


def _container(raw: bytes | None) -> dict[str, Any]:
    payload = _decode_json(raw)
    container = payload.get("MediaContainer") if isinstance(payload, dict) else None
    if not isinstance(container, dict):
        raise PlexProbeError("Plex returned an invalid media container.")
    return container


def _numeric_id(value: object, field: str) -> str:
    if isinstance(value, str) and NUMERIC_ID.fullmatch(value):
        return value
    if type(value) is int and 0 <= value < 10**20:
        return str(value)
    raise PlexProbeError(f"Plex returned an invalid {field} identifier.")


def _xml(raw: bytes | None) -> ElementTree.Element:
    try:
        document = (raw or b"").decode("utf-8")
        if "<!DOCTYPE" in document.upper():
            raise ValueError
        return ElementTree.fromstring(document)
    except (ValueError, ElementTree.ParseError):
        raise PlexProbeError("Plex returned an invalid XML response.") from None


def _server_origins(resource: dict[str, Any]) -> tuple[str, ...]:
    connections = resource.get("connections")
    if not isinstance(connections, list):
        return ()
    return tuple(
        dict.fromkeys(
            origin
            for connection in connections
            if isinstance(connection, dict)
            and isinstance(connection.get("uri"), str)
            and (origin := normalize_origin(connection["uri"])) is not None
        )
    )


def _server_token(resources: list[dict[str, Any]], server_id: str, origin: str) -> str:
    matches = [
        resource
        for resource in resources
        if resource.get("clientIdentifier") == server_id
    ]
    token = matches[0].get("accessToken") if len(matches) == 1 else None
    if not isinstance(token, str) or not is_token(token):
        raise PlexSelectionError(
            "Plex did not provide one authorised resource for the selected server."
        )
    if origin not in _server_origins(matches[0]):
        raise PlexSelectionError(
            "The configured HTTPS origin is absent from the selected Plex resource."
        )
    return token


class _Connection:
    def __init__(
        self, client: httpx.AsyncClient, max_response_bytes: int = MAX_RESPONSE_BYTES
    ) -> None:
        self._client = client
        self._max_response_bytes = max_response_bytes

    async def get(
        self,
        url: str,
        *,
        token: str | None = None,
        accept: str = "application/json",
        unavailable: tuple[int, ...] = (),
        params: dict[str, int] | None = None,
    ) -> bytes | None:
        _, body, _ = await self.request(
            "GET",
            url,
            token=token,
            accept=accept,
            unavailable=unavailable,
            params=params,
        )
        return body

    async def request(
        self,
        method: Literal["GET", "POST"],
        url: str,
        *,
        token: str | None = None,
        accept: str = "application/json",
        unavailable: tuple[int, ...] = (),
        success: tuple[int, ...] = (200,),
        params: dict[str, int] | None = None,
    ) -> tuple[int, bytes | None, httpx.Headers]:
        headers = {"Accept": accept, "Accept-Encoding": "identity"}
        if token is not None:
            headers["X-Plex-Token"] = token
        try:
            async with (
                asyncio.timeout(15),
                self._client.stream(
                    method, url, params=params, headers=headers
                ) as response,
            ):
                if response.status_code in unavailable:
                    return response.status_code, None, response.headers
                if response.status_code in (401, 403):
                    raise PlexAuthenticationError(
                        "Plex denied access for the supplied credentials."
                    )
                if response.status_code not in success:
                    raise PlexProbeError(
                        "The Plex endpoint returned an unexpected response."
                    )
                if (
                    response.headers.get("Content-Encoding", "identity").lower()
                    != "identity"
                ):
                    raise PlexProbeError(
                        "Plex returned an unexpected content encoding."
                    )
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    if len(body) + len(chunk) > self._max_response_bytes:
                        raise PlexProbeError(
                            "The Plex response exceeded the probe size limit."
                        )
                    body.extend(chunk)
                return response.status_code, bytes(body), response.headers
        except (httpx.HTTPError, TimeoutError):
            raise PlexProbeError(
                "Could not reach the configured Plex endpoint securely."
            ) from None

    async def account_profile(self, token: str) -> str:
        account = _decode_json(await self.get(ACCOUNT_USER, token=token))
        if not isinstance(account, dict):
            raise PlexProbeError("Plex returned an invalid account profile.")
        return _numeric_id(account.get("id"), "profile")

    async def home_profiles(self, token: str) -> tuple[str, ...] | None:
        raw = await self.get(
            HOME_USERS, token=token, accept="application/xml", unavailable=(403, 404)
        )
        if raw is None:
            return None
        root = _xml(raw)
        users = root.find("users") if root.tag == "home" else None
        if users is None:
            raise PlexProbeError("Plex returned an invalid home profile list.")
        return tuple(
            _numeric_id(user.get("id"), "profile") for user in users.findall("user")
        )

    async def resources(self, token: str) -> list[dict[str, Any]]:
        resources = _decode_json(
            await self.get(RESOURCES, token=token, params={"includeHttps": 1})
        )
        if not isinstance(resources, list):
            raise PlexProbeError("Plex returned an invalid server resource list.")
        return [
            resource
            for resource in resources
            if isinstance(resource, dict)
            and isinstance(resource.get("provides"), str)
            and "server" in resource["provides"].split(",")
        ]

    async def server_token(
        self, resources: list[dict[str, Any]], server_id: str, origin: str
    ) -> str:
        token = _server_token(resources, server_id, origin)
        identity = _xml(await self.get(f"{origin}/identity", accept="application/xml"))
        if (
            identity.tag != "MediaContainer"
            or identity.get("machineIdentifier") != server_id
        ):
            raise PlexSelectionError(
                "The configured Plex endpoint does not match the selected server."
            )
        return token


async def create_pin(
    client_id: str, *, transport: httpx.AsyncBaseTransport | None = None
) -> PlexPin:
    if not IDENTIFIER.fullmatch(client_id):
        raise PlexProbeError("A stable Plex client identifier is required.")
    async with _http_client(client_id, transport) as client:
        _, raw, _ = await _Connection(client).request(
            "POST", f"{_PINS}?strong=true", success=(200, 201)
        )
    payload = _decode_json(raw)
    if not isinstance(payload, dict):
        raise PlexProbeError("Plex returned an invalid PIN response.")
    pin_id = _numeric_id(payload.get("id"), "PIN")
    code = payload.get("code")
    expires_in = payload.get("expiresIn")
    if (
        not isinstance(code, str)
        or not IDENTIFIER.fullmatch(code)
        or type(expires_in) is not int
        or expires_in <= 0
    ):
        raise PlexProbeError("Plex returned an invalid PIN response.")
    query = urlencode(
        {
            "clientID": client_id,
            "code": code,
            "context[device][product]": "Beepcorn",
        }
    )
    return PlexPin(pin_id, f"{_PIN_AUTHORIZATION_URL}#?{query}", expires_in)


async def check_pin(
    client_id: str, pin_id: str, *, transport: httpx.AsyncBaseTransport | None = None
) -> PlexPinStatus:
    if not IDENTIFIER.fullmatch(client_id) or not NUMERIC_ID.fullmatch(pin_id):
        raise PlexProbeError("A valid Plex client and PIN identifier are required.")
    async with _http_client(client_id, transport) as client:
        status, raw, _ = await _Connection(client).request(
            "GET", f"{_PINS}/{pin_id}", unavailable=(403, 404, 410)
        )
    if status == 403:
        return PlexPinStatus("denied")
    if raw is None:
        return PlexPinStatus("expired")
    payload = _decode_json(raw)
    if (
        not isinstance(payload, dict)
        or "authToken" not in payload
        or ("id" in payload and _numeric_id(payload["id"], "PIN") != pin_id)
    ):
        raise PlexProbeError("Plex returned an invalid PIN response.")
    token = payload["authToken"]
    if token is None:
        return PlexPinStatus("pending")
    if not isinstance(token, str) or not is_token(token):
        raise PlexProbeError("Plex returned an invalid PIN response.")
    return PlexPinStatus("authorized", token)


def _usable_servers(resources: list[dict[str, Any]]) -> tuple[PlexServer, ...]:
    eligible = [
        (server_id, resource)
        for resource in resources
        if isinstance(server_id := resource.get("clientIdentifier"), str)
        and IDENTIFIER.fullmatch(server_id)
    ]
    counts = Counter(server_id for server_id, _ in eligible)
    servers: list[PlexServer] = []
    for server_id, resource in eligible:
        token = resource.get("accessToken")
        if counts[server_id] != 1 or not isinstance(token, str) or not is_token(token):
            continue
        origins = _server_origins(resource)
        if not origins:
            continue
        name = resource.get("name")
        if not isinstance(name, str) or not name.strip():
            name = server_id
        servers.append(PlexServer(server_id, name, origins))
    return tuple(servers)


def _libraries(raw: bytes | None) -> tuple[PlexLibrary, ...]:
    container = _container(raw)
    entries = container.get("Directory")
    if (
        entries is None
        and type(container.get("size")) is int
        and container["size"] == 0
    ):
        return ()
    if not isinstance(entries, list):
        raise PlexProbeError("Plex returned an invalid library list.")
    libraries: dict[str, PlexLibrary] = {}
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("type"), str):
            raise PlexProbeError("Plex returned an invalid library list.")
        media_type = entry["type"]
        if media_type not in ("movie", "show"):
            continue
        library_id = _numeric_id(entry.get("key"), "library")
        name = entry.get("title")
        if not isinstance(name, str) or not name.strip() or library_id in libraries:
            raise PlexProbeError("Plex returned an invalid library list.")
        libraries[library_id] = PlexLibrary(
            library_id, name, "film" if media_type == "movie" else "series"
        )
    return tuple(libraries.values())


def _catalogue_item(raw: object, library: PlexLibrary) -> CatalogueItem:
    media_type = "movie" if library.kind == "film" else "show"
    if not isinstance(raw, dict) or raw.get("type") != media_type:
        raise PlexProbeError("Plex returned an unexpected catalogue item type.")
    rating_key = _numeric_id(raw.get("ratingKey"), "rating key")
    title, year, guid = raw.get("title"), raw.get("year"), raw.get("guid")
    if not isinstance(title, str) or not title.strip() or len(title) > 1024:
        raise PlexProbeError("Plex returned an invalid catalogue title.")
    if year is not None and (type(year) is not int or not 0 <= year <= 9999):
        raise PlexProbeError("Plex returned an invalid catalogue year.")
    if guid is not None and (not isinstance(guid, str) or len(guid) > 1024):
        raise PlexProbeError("Plex returned an invalid catalogue GUID.")
    return CatalogueItem(
        library.id, rating_key, title, library.kind, year or None, guid or None
    )


def _page_position(value: object, header: str | None) -> int | None:
    if value is not None and (type(value) is not int or value < 0):
        raise PlexProbeError("Plex returned invalid catalogue pagination.")
    if header is not None:
        if not NUMERIC_ID.fullmatch(header):
            raise PlexProbeError("Plex returned invalid catalogue pagination.")
        header_value = int(header)
        if value is not None and value != header_value:
            raise PlexProbeError("Plex returned conflicting catalogue pagination.")
        return header_value
    return value if type(value) is int else None


async def _read_catalogue_library(
    connection: _Connection,
    origin: str,
    server_token: str,
    library: PlexLibrary,
    items: dict[str, CatalogueItem],
) -> None:
    offset = 0
    total: int | None = None
    for _ in range(_MAX_CATALOGUE_PAGES):
        _, raw, headers = await connection.request(
            "GET",
            f"{origin}/library/sections/{library.id}/all",
            token=server_token,
            params={
                "type": 1 if library.kind == "film" else 2,
                "X-Plex-Container-Start": offset,
                "X-Plex-Container-Size": _CATALOGUE_PAGE_SIZE,
            },
        )
        container = _container(raw)
        size = container.get("size")
        entries = container.get("Metadata", [])
        if (
            type(size) is not int
            or not isinstance(entries, list)
            or size != len(entries)
        ):
            raise PlexProbeError("Plex returned an invalid catalogue page size.")
        start = _page_position(
            container.get("offset"), headers.get("X-Plex-Container-Start")
        )
        reported_total = _page_position(
            container.get("totalSize"), headers.get("X-Plex-Container-Total-Size")
        )
        if (start is not None or offset) and start != offset:
            raise PlexProbeError("Plex returned an unexpected catalogue page offset.")
        if reported_total is not None:
            if total is not None and reported_total != total:
                raise PlexProbeError("The Plex library changed during catalogue sync.")
            total = reported_total
        next_offset = offset + size
        if total is not None and (next_offset > total or (not size and offset < total)):
            raise PlexProbeError("Plex returned an incomplete catalogue page.")
        if (total is not None and total > _MAX_CATALOGUE_ITEMS) or len(
            items
        ) + size > _MAX_CATALOGUE_ITEMS:
            raise PlexProbeError("The Plex catalogue exceeds the sync item limit.")
        for entry in entries:
            item = _catalogue_item(entry, library)
            if item.rating_key in items:
                raise PlexProbeError("Plex returned a duplicate catalogue rating key.")
            items[item.rating_key] = item
        if not size or next_offset == total:
            return
        if start is None and total is None and size < _CATALOGUE_PAGE_SIZE:
            return
        offset = next_offset
    raise PlexProbeError("The Plex catalogue exceeds the sync page limit.")


async def fetch_catalogue(
    token: str,
    client_id: str,
    *,
    account_profile_id: str,
    server_id: str,
    server_url: str,
    library_ids: tuple[str, ...],
    transport: httpx.AsyncBaseTransport | None = None,
) -> tuple[CatalogueItem, ...]:
    if not is_token(token):
        raise PlexAuthenticationError("The Plex account token has an invalid format.")
    if not IDENTIFIER.fullmatch(client_id):
        raise PlexProbeError("A stable Plex client identifier is required.")
    origin = normalize_origin(server_url)
    if (
        origin is None
        or not IDENTIFIER.fullmatch(server_id)
        or not NUMERIC_ID.fullmatch(account_profile_id)
        or not library_ids
        or len(set(library_ids)) != len(library_ids)
        or not all(NUMERIC_ID.fullmatch(library_id) for library_id in library_ids)
    ):
        raise PlexSelectionError("A valid Plex catalogue selection is required.")
    items: dict[str, CatalogueItem] = {}
    try:
        async with asyncio.timeout(120), _http_client(client_id, transport) as client:
            connection = _Connection(client)
            if await connection.account_profile(token) != account_profile_id:
                raise PlexSelectionError(
                    "The Plex account differs from the saved selection."
                )
            resources = await connection.resources(token)
            server_token = await connection.server_token(resources, server_id, origin)
            available = _libraries(
                await connection.get(f"{origin}/library/sections", token=server_token)
            )
            libraries = {library.id: library for library in available}
            if not libraries.keys() >= set(library_ids):
                raise PlexSelectionError("A selected Plex library is unavailable.")
            for library_id in library_ids:
                await _read_catalogue_library(
                    connection, origin, server_token, libraries[library_id], items
                )
    except TimeoutError:
        raise PlexProbeError("The Plex catalogue sync timed out.") from None
    return tuple(items.values())


@asynccontextmanager
async def _poster_connection(
    token: str,
    client_id: str,
    account_profile_id: str,
    server_id: str,
    server_url: str,
    rating_key: str,
    transport: httpx.AsyncBaseTransport | None,
) -> AsyncIterator[tuple[httpx.AsyncClient, _Connection, str, str]]:
    if not is_token(token):
        raise PlexAuthenticationError("The Plex account token has an invalid format.")
    if not IDENTIFIER.fullmatch(client_id):
        raise PlexProbeError("A stable Plex client identifier is required.")
    origin = normalize_origin(server_url)
    if (
        origin is None
        or not IDENTIFIER.fullmatch(server_id)
        or not NUMERIC_ID.fullmatch(account_profile_id)
        or not NUMERIC_ID.fullmatch(rating_key)
    ):
        raise PlexSelectionError("A valid Plex artwork selection is required.")

    async with _http_client(client_id, transport) as client:
        connection = _Connection(client)
        if await connection.account_profile(token) != account_profile_id:
            raise PlexSelectionError(
                "The Plex account differs from the saved selection."
            )
        resources = await connection.resources(token)
        server_token = await connection.server_token(resources, server_id, origin)
        yield client, connection, origin, server_token


def _poster_path(rating_key: str, thumb: str | None) -> str | None:
    if thumb is None or len(thumb) > 1024 or not thumb.isascii():
        return None
    if any(not "!" <= char <= "~" for char in thumb) or "#" in thumb:
        return None

    item_path = f"/library/metadata/{rating_key}"
    if re.fullmatch(rf"{item_path}/(?:thumb|poster)(?:/[0-9]{{1,20}})?", thumb):
        return thumb
    path, _, query = thumb.partition("?")
    if path != f"{item_path}/file":
        return None
    try:
        parameters = parse_qs(query, strict_parsing=True, max_num_fields=1)
    except ValueError:
        return None
    sources = parameters.get("url", [])
    if len(sources) != 1 or not _POSTER_BUNDLE_URL.fullmatch(sources[0]):
        return None
    # Rebuild the query so only a recognised Plex-local bundle URL is sent.
    return f"{path}?{urlencode({'url': sources[0]})}"


async def _poster_options(
    connection: _Connection,
    origin: str,
    server_token: str,
    server_id: str,
    rating_key: str,
) -> dict[str, tuple[PlexPoster, str]]:
    raw = await connection.get(
        f"{origin}/library/metadata/{rating_key}/posters",
        token=server_token,
        accept="application/xml",
        unavailable=(404,),
    )
    if raw is None:
        raise PlexPosterUnavailableError("Plex artwork is unavailable for this item.")
    root = _xml(raw)
    if root.tag != "MediaContainer":
        raise PlexProbeError("Plex returned an invalid artwork list.")

    options: dict[str, tuple[PlexPoster, str]] = {}
    for row in root.findall("Photo"):
        path = _poster_path(rating_key, row.get("thumb")) or _poster_path(
            rating_key, row.get("key")
        )
        if path is None:
            continue
        poster_id = sha256(f"{server_id}\0{path}".encode()).hexdigest()
        selected = row.get("selected") in ("1", "true")
        if poster_id not in options or selected:
            options[poster_id] = PlexPoster(poster_id, selected), path
    return options


async def fetch_posters(
    token: str,
    client_id: str,
    *,
    account_profile_id: str,
    server_id: str,
    server_url: str,
    rating_key: str,
    transport: httpx.AsyncBaseTransport | None = None,
) -> tuple[PlexPoster, ...]:
    async with _poster_connection(
        token,
        client_id,
        account_profile_id,
        server_id,
        server_url,
        rating_key,
        transport,
    ) as (_, connection, origin, server_token):
        options = await _poster_options(
            connection, origin, server_token, server_id, rating_key
        )
        return tuple(poster for poster, _ in options.values())


async def fetch_poster(
    token: str,
    client_id: str,
    *,
    account_profile_id: str,
    server_id: str,
    server_url: str,
    rating_key: str,
    poster_id: str,
    transport: httpx.AsyncBaseTransport | None = None,
) -> bytes:
    if not _POSTER_ID.fullmatch(poster_id):
        raise PlexPosterUnavailableError("The selected Plex poster is unavailable.")
    async with _poster_connection(
        token,
        client_id,
        account_profile_id,
        server_id,
        server_url,
        rating_key,
        transport,
    ) as (client, connection, origin, server_token):
        options = await _poster_options(
            connection, origin, server_token, server_id, rating_key
        )
        choice = options.get(poster_id)
        if choice is None:
            raise PlexPosterUnavailableError("The selected Plex poster is unavailable.")
        raw = await _Connection(client, MAX_IMAGE_BYTES).get(
            f"{origin}{choice[1]}",
            token=server_token,
            accept="image/png, image/jpeg, image/webp",
            unavailable=(404,),
        )
        if not raw:
            raise PlexPosterUnavailableError("The selected Plex poster is unavailable.")
        return raw


async def discover(
    token: str,
    client_id: str,
    *,
    server_id: str | None = None,
    server_url: str | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> PlexDiscovery:
    if not is_token(token):
        raise PlexAuthenticationError("The Plex account token has an invalid format.")
    if not IDENTIFIER.fullmatch(client_id):
        raise PlexProbeError("A stable Plex client identifier is required.")
    origin = normalize_origin(server_url) if server_url is not None else None
    if (server_id is None) != (server_url is None) or (
        server_id is not None
        and (not IDENTIFIER.fullmatch(server_id) or origin is None)
    ):
        raise PlexSelectionError(
            "Supply a valid Plex server identifier and HTTPS origin."
        )
    async with _http_client(client_id, transport) as client:
        connection = _Connection(client)
        profile = await connection.account_profile(token)
        resources = await connection.resources(token)
        server_token = None
        if server_id is not None and origin is not None:
            server_token = await connection.server_token(resources, server_id, origin)
        home_profiles = await connection.home_profiles(token)
        libraries = (
            _libraries(
                await connection.get(f"{origin}/library/sections", token=server_token)
            )
            if server_token is not None
            else None
        )
        return PlexDiscovery(
            profile, home_profiles, _usable_servers(resources), libraries
        )
