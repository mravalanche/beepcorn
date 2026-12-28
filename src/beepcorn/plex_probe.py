# SPDX-License-Identifier: AGPL-3.0-only

import argparse
import asyncio
import json
import os
import sys
from dataclasses import asdict, dataclass, field
from typing import Literal

import httpx

from beepcorn.plex import (
    ACCOUNT_USER,
    IDENTIFIER,
    MAX_RESPONSE_BYTES,
    NUMERIC_ID,
    PlexProbeError,
    _Connection,
    _container,
    _http_client,
    is_token,
    normalize_origin,
    suppress_wire_debug,
)

__all__ = [
    "ACCOUNT_USER",
    "MAX_RESPONSE_BYTES",
    "PlexProbeError",
    "ProbeConfig",
    "ProbeResult",
    "main",
    "probe",
]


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


def _server_origin(config: ProbeConfig) -> str:
    if not config.token:
        raise PlexProbeError("Set BEEPCORN_PLEX_TOKEN to a Plex account token.")
    if not is_token(config.token):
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
    origin = normalize_origin(config.server_url)
    if origin is None:
        raise PlexProbeError(
            "Use a trusted HTTPS Plex server origin without a path or credentials."
        )
    return origin


async def _visibility(
    connection: _Connection,
    origin: str,
    server_token: str,
    config: ProbeConfig,
    account_profile: str,
) -> Literal["not_requested", "profile_mismatch", "visible", "not_visible"]:
    if config.rating_key is None:
        return "not_requested"
    if config.profile_id != account_profile:
        return "profile_mismatch"
    target = await connection.get(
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
    async with _http_client(config.client_id, transport) as client:
        connection = _Connection(client, MAX_RESPONSE_BYTES)
        account_profile = await connection.account_profile(config.token)
        resources = await connection.resources(config.token)
        server_token = await connection.server_token(
            resources, config.server_id, origin
        )
        home_profiles = await connection.home_profiles(config.token)
        visibility = await _visibility(
            connection, origin, server_token, config, account_profile
        )
        sessions = await connection.get(
            f"{origin}/status/sessions", token=server_token, unavailable=(401, 403)
        )
        count = None
        if sessions is not None:
            count = _container(sessions).get("size")
            if type(count) is not int or count < 0:
                raise PlexProbeError("Plex returned an invalid session count.")
        return ProbeResult(
            config.server_id, account_profile, home_profiles, visibility, count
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
    suppress_wire_debug()
    try:
        result = asyncio.run(probe(config))
    except PlexProbeError as error:
        print(f"Plex probe: {error}", file=sys.stderr)
        raise SystemExit(1) from None
    print(json.dumps(asdict(result), sort_keys=True))


if __name__ == "__main__":
    main()
