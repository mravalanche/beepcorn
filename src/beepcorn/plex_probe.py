# SPDX-License-Identifier: AGPL-3.0-only

import argparse
import asyncio
import json
import logging
import os
import re
import sys
from dataclasses import asdict, dataclass, field
from typing import Any, Literal
from xml.etree import ElementTree

import httpx

ACCOUNT_USER = "https://plex.tv/api/v2/user"
HOME_USERS = "https://plex.tv/api/v2/home/users"
RESOURCES = "https://clients.plex.tv/api/v2/resources"
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
IDENTIFIER = re.compile(r"[A-Za-z0-9._-]{1,128}")
NUMERIC_ID = re.compile(r"[0-9]{1,20}")
TOKEN = re.compile(r"[!-~]{1,8192}")


class PlexProbeError(RuntimeError):
    """An error that can be reported without exposing Plex requests or bodies."""


@dataclass(frozen=True, slots=True)
class ProbeConfig:
    server_url: str
    server_id: str
    client_id: str
    token: str = field(repr=False)
    profile_id: str | None = None
    rating_key: str | None = None


@dataclass(frozen=True, slots=True)
class ProbeResult:
    server_id: str
    account_profile_id: str
    home_profile_ids: tuple[str, ...] | None
    visibility: Literal["not_requested", "profile_mismatch", "visible", "not_visible"]
    observed_session_count: int | None


def _https_origin(value: str) -> str | None:
    try:
        url = httpx.URL(value)
    except httpx.InvalidURL:
        return None
    if (
        url.scheme != "https"
        or not url.host
        or url.userinfo
        or "?" in value
        or "#" in value
        or url.raw_path != b"/"
    ):
        return None
    return str(url).rstrip("/")


def _server_origin(config: ProbeConfig) -> str:
    if not config.token:
        raise PlexProbeError("Set BEEPCORN_PLEX_TOKEN to a Plex account token.")
    if not TOKEN.fullmatch(config.token):
        raise PlexProbeError("The Plex account token has an invalid format.")
    if not IDENTIFIER.fullmatch(config.client_id):
        raise PlexProbeError(
            "Set BEEPCORN_PLEX_CLIENT_ID to a stable client identifier."
        )
    if not IDENTIFIER.fullmatch(config.server_id):
        raise PlexProbeError("An explicit Plex server identifier is required.")
    if config.profile_id is not None and not NUMERIC_ID.fullmatch(config.profile_id):
        raise PlexProbeError("Invalid Plex profile identifier.")
    if config.rating_key is not None and (
        not NUMERIC_ID.fullmatch(config.rating_key) or config.profile_id is None
    ):
        raise PlexProbeError(
            "Supply a profile identifier and numeric Plex target rating key."
        )
    origin = _https_origin(config.server_url)
    if origin is None:
        raise PlexProbeError(
            "Use a trusted HTTPS Plex server origin without a path or credentials."
        )
    return origin


async def _get(
    client: httpx.AsyncClient,
    url: str,
    *,
    token: str | None = None,
    accept: str = "application/json",
    unavailable: tuple[int, ...] = (),
    params: dict[str, int] | None = None,
) -> bytes | None:
    headers = {"Accept": accept, "Accept-Encoding": "identity"}
    if token is not None:
        headers["X-Plex-Token"] = token
    try:
        async with (
            asyncio.timeout(15),
            client.stream("GET", url, params=params, headers=headers) as response,
        ):
            if response.status_code in unavailable:
                return None
            if response.status_code in (401, 403):
                raise PlexProbeError("Plex denied access for the supplied credentials.")
            if response.status_code != 200:
                raise PlexProbeError(
                    "The Plex endpoint returned an unexpected response."
                )
            if (
                response.headers.get("Content-Encoding", "identity").lower()
                != "identity"
            ):
                raise PlexProbeError("Plex returned an unexpected content encoding.")
            body = bytearray()
            async for chunk in response.aiter_bytes():
                if len(body) + len(chunk) > MAX_RESPONSE_BYTES:
                    raise PlexProbeError(
                        "The Plex response exceeded the probe size limit."
                    )
                body.extend(chunk)
            return bytes(body)
    except (httpx.HTTPError, TimeoutError):
        raise PlexProbeError(
            "Could not reach the configured Plex endpoint securely."
        ) from None


def _json(raw: bytes | None) -> Any:
    try:
        return json.loads(raw or b"")
    except (ValueError, RecursionError):
        raise PlexProbeError("Plex returned an invalid JSON response.") from None


def _container(raw: bytes | None) -> dict[str, Any]:
    payload = _json(raw)
    container = payload.get("MediaContainer") if isinstance(payload, dict) else None
    if not isinstance(container, dict):
        raise PlexProbeError("Plex returned an invalid media container.")
    return container


def _profile_id(value: object) -> str:
    if isinstance(value, str) and NUMERIC_ID.fullmatch(value):
        return value
    if type(value) is int and 0 <= value < 10**20:
        return str(value)
    raise PlexProbeError("Plex returned an invalid profile identifier.")


def _xml(raw: bytes | None) -> ElementTree.Element:
    try:
        document = (raw or b"").decode("utf-8")
        if "<!DOCTYPE" in document.upper():
            raise ValueError
        return ElementTree.fromstring(document)
    except (ValueError, ElementTree.ParseError):
        raise PlexProbeError("Plex returned an invalid XML response.") from None


def _profiles(raw: bytes) -> tuple[str, ...]:
    root = _xml(raw)
    users = root.find("users") if root.tag == "home" else None
    if users is None:
        raise PlexProbeError("Plex returned an invalid home profile list.")
    return tuple(_profile_id(user.get("id")) for user in users.findall("user"))


def _server_token(raw: bytes | None, server_id: str, origin: str) -> str:
    resources = _json(raw)
    if not isinstance(resources, list):
        raise PlexProbeError("Plex returned an invalid server resource list.")
    matches = [
        resource
        for resource in resources
        if isinstance(resource, dict)
        and resource.get("clientIdentifier") == server_id
        and isinstance(resource.get("provides"), str)
        and "server" in resource["provides"].split(",")
    ]
    token = matches[0].get("accessToken") if len(matches) == 1 else None
    if not isinstance(token, str) or not TOKEN.fullmatch(token):
        raise PlexProbeError(
            "Plex did not provide one authorised resource for the selected server."
        )
    connections = matches[0].get("connections")
    if not isinstance(connections, list) or not any(
        isinstance(connection, dict)
        and isinstance(connection.get("uri"), str)
        and _https_origin(connection["uri"]) == origin
        for connection in connections
    ):
        raise PlexProbeError(
            "The configured HTTPS origin is absent from the selected Plex resource."
        )
    return token


async def _visibility(
    client: httpx.AsyncClient,
    origin: str,
    server_token: str,
    config: ProbeConfig,
    account_profile: str,
) -> Literal["not_requested", "profile_mismatch", "visible", "not_visible"]:
    if config.rating_key is None:
        return "not_requested"
    if config.profile_id != account_profile:
        return "profile_mismatch"
    target = await _get(
        client,
        f"{origin}/library/metadata/{config.rating_key}",
        token=server_token,
        unavailable=(403, 404),
        params={"skipRefresh": 1},
    )
    if target is None:
        return "not_visible"
    container = _container(target)
    items = container.get("Metadata")
    if isinstance(items, list) and len(items) == 1 and isinstance(items[0], dict):
        key = items[0].get("ratingKey")
        if isinstance(key, (str, int)) and str(key) == config.rating_key:
            return "visible"
    if items == [] or (
        items is None and type(container.get("size")) is int and container["size"] == 0
    ):
        return "not_visible"
    raise PlexProbeError("Plex returned unexpected target metadata.")


async def probe(
    config: ProbeConfig, *, transport: httpx.AsyncBaseTransport | None = None
) -> ProbeResult:
    origin = _server_origin(config)
    async with httpx.AsyncClient(
        headers={
            "X-Plex-Client-Identifier": config.client_id,
            "X-Plex-Product": "Beepcorn",
        },
        timeout=10.0,
        follow_redirects=False,
        trust_env=False,
        transport=transport,
    ) as client:
        account = _json(await _get(client, ACCOUNT_USER, token=config.token))
        if not isinstance(account, dict):
            raise PlexProbeError("Plex returned an invalid account profile.")
        account_profile = _profile_id(account.get("id"))
        resources = await _get(
            client, RESOURCES, token=config.token, params={"includeHttps": 1}
        )
        server_token = _server_token(resources, config.server_id, origin)

        identity = _xml(
            await _get(client, f"{origin}/identity", accept="application/xml")
        )
        if (
            identity.tag != "MediaContainer"
            or identity.get("machineIdentifier") != config.server_id
        ):
            raise PlexProbeError(
                "The configured Plex endpoint does not match the selected server."
            )
        home = await _get(
            client,
            HOME_USERS,
            token=config.token,
            accept="application/xml",
            unavailable=(403, 404),
        )
        visibility = await _visibility(
            client, origin, server_token, config, account_profile
        )
        sessions = await _get(
            client,
            f"{origin}/status/sessions",
            token=server_token,
            unavailable=(401, 403),
        )
        count = None
        if sessions is not None:
            count = _container(sessions).get("size")
            if type(count) is not int or count < 0:
                raise PlexProbeError("Plex returned an invalid session count.")
        return ProbeResult(
            config.server_id,
            account_profile,
            _profiles(home) if home is not None else None,
            visibility,
            count,
        )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Inspect Plex access using read-only requests."
    )
    parser.add_argument("--server-url", required=True)
    parser.add_argument("--server-id", required=True)
    parser.add_argument("--profile-id")
    parser.add_argument("--target")
    args = parser.parse_args()
    config = ProbeConfig(
        server_url=args.server_url,
        server_id=args.server_id,
        token=os.getenv("BEEPCORN_PLEX_TOKEN", ""),
        client_id=os.getenv("BEEPCORN_PLEX_CLIENT_ID", ""),
        profile_id=args.profile_id,
        rating_key=args.target,
    )
    # HTTP core's debug trace includes raw response headers.
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    try:
        result = asyncio.run(probe(config))
    except PlexProbeError as error:
        print(f"Plex probe: {error}", file=sys.stderr)
        raise SystemExit(1) from None
    print(json.dumps(asdict(result), sort_keys=True))


if __name__ == "__main__":
    main()
