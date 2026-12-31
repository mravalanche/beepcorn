# SPDX-License-Identifier: AGPL-3.0-only
"""Scoped, read-only Plex evidence for HA playback."""

from dataclasses import dataclass, field
from time import monotonic
from typing import Any

import httpx
from pydantic import SecretStr

from beepcorn import plex
from beepcorn.media_selector import MediaProgress
from beepcorn.plex_playback import PlaybackError
from beepcorn.plex_settings import PlexSelection, StoredPlexSettings
from beepcorn.scan_dispatcher import ObservedSession


def _entries(container: dict[str, Any]) -> list[dict[str, Any]]:
    rows = container.get("Metadata", [])
    size = container.get("size")
    if (
        not isinstance(rows, list)
        or type(size) is not int
        or len(rows) != size
        or not all(isinstance(row, dict) for row in rows)
    ):
        raise PlaybackError("invalid_metadata")
    return rows


def _progress(row: dict[str, Any]) -> MediaProgress:
    count = row.get("viewCount", 0)
    if type(count) is not int or count < 0:
        raise PlaybackError("invalid_progress")
    return MediaProgress(
        plex._numeric_id(row.get("ratingKey"), "item"),
        row.get("viewOffset", 0),
        row.get("duration"),
        count > 0,
        row.get("lastViewedAt"),
    )


@dataclass(frozen=True, slots=True)
class Stream:
    session: ObservedSession
    position_ms: int


@dataclass(frozen=True, slots=True)
class Account:
    revision: int
    selection: PlexSelection
    client_id: str
    username: str = field(repr=False)
    owner: bool
    server_token: SecretStr
    transport: httpx.AsyncBaseTransport | None = field(repr=False)
    expires: float = field(default_factory=lambda: monotonic() + 60)

    @classmethod
    async def verify(
        cls,
        stored: StoredPlexSettings,
        override: SecretStr | None,
        transport: httpx.AsyncBaseTransport | None,
    ) -> "Account":
        selection = stored.selection
        secret = override or stored.token
        if (
            not selection
            or not secret
            or not plex.IDENTIFIER.fullmatch(stored.client_id)
            or not plex.NUMERIC_ID.fullmatch(selection.account_profile_id)
            or plex.normalize_origin(selection.server_url) != selection.server_url
        ):
            raise PlaybackError("invalid_selection")
        token = secret.get_secret_value()
        async with plex._http_client(stored.client_id, transport) as client:
            connection = plex._Connection(client)
            account = plex._decode_json(
                await connection.get(plex.ACCOUNT_USER, token=token)
            )
            if (
                not isinstance(account, dict)
                or plex._numeric_id(account.get("id"), "profile")
                != selection.account_profile_id
                or not isinstance(username := account.get("username"), str)
                or not username.strip()
                or account.get("protected")
                or account.get("pin")
            ):
                raise PlaybackError("profile_unavailable")
            resources = await connection.resources(token)
            server_token = await connection.server_token(
                resources, selection.server_id, selection.server_url
            )
            server = next(
                row
                for row in resources
                if row.get("clientIdentifier") == selection.server_id
            )
            return cls(
                stored.revision,
                selection,
                stored.client_id,
                username,
                server.get("owned") is True,
                SecretStr(server_token),
                transport,
            )

    async def stream(self, machine: str) -> Stream | None:
        async with plex._http_client(self.client_id, self.transport) as client:
            connection = plex._Connection(client)
            container = plex._container(
                await connection.get(
                    self.selection.server_url + "/status/sessions",
                    token=self.server_token.get_secret_value(),
                )
            )
        rows = _entries(container)
        if (
            container.get("totalSize", len(rows)) != len(rows)
            or container.get("offset", 0) != 0
        ):
            raise PlaybackError("incomplete_sessions")
        found = None
        for row in rows:
            player = row.get("Player")
            if (
                not isinstance(player, dict)
                or not isinstance(player.get("machineIdentifier"), str)
                or not player["machineIdentifier"].strip()
            ):
                raise PlaybackError("unknown_player")
            if player["machineIdentifier"] != machine:
                continue
            if found:
                raise PlaybackError("ambiguous_session")
            user = row.get("User")
            session = row.get("Session")
            status = player.get("state")
            if (
                not isinstance(user, dict)
                or not isinstance(session, dict)
                or not isinstance(session_id := session.get("id"), str)
                or not session_id.strip()
                or "viewOffset" not in row
                or status not in ("playing", "paused")
            ):
                raise PlaybackError("unknown_session")
            # PMS uses local id 1 for the server owner. Require independent
            # account ownership and an exact username before accepting that alias.
            user_id = plex._numeric_id(user.get("id"), "profile")
            if user.get("title") != self.username or (
                user_id != self.selection.account_profile_id
                and not (self.owner and user_id == "1")
            ):
                raise PlaybackError("profile_mismatch")
            progress = _progress(row)
            found = Stream(
                ObservedSession(
                    session_id,
                    self.selection.account_profile_id,
                    progress.media_key,
                    status,
                ),
                progress.position_ms,
            )
        return found

    async def item(
        self, key: str, kind: str, *, show: str | None = None
    ) -> MediaProgress:
        if not plex.NUMERIC_ID.fullmatch(key):
            raise PlaybackError("invalid_key")
        async with plex._http_client(self.client_id, self.transport) as client:
            container = plex._container(
                await plex._Connection(client).get(
                    f"{self.selection.server_url}/library/metadata/{key}",
                    token=self.server_token.get_secret_value(),
                    params={"skipRefresh": 1},
                )
            )
        rows = _entries(container)
        if (
            len(rows) != 1
            or container.get("totalSize", 1) != 1
            or container.get("offset", 0) != 0
        ):
            raise PlaybackError("ambiguous_item")
        row = rows[0]
        library = row.get("librarySectionID", container.get("librarySectionID"))
        if (
            str(row.get("ratingKey")) != key
            or row.get("type") != kind
            or str(library) not in self.selection.library_ids
            or (show is not None and str(row.get("grandparentRatingKey")) != show)
        ):
            raise PlaybackError("item_unavailable")
        return _progress(row)

    async def episodes(self, show: str) -> tuple[MediaProgress, ...]:
        await self.item(show, "show")
        items: dict[str, MediaProgress] = {}
        total = None
        async with plex._http_client(self.client_id, self.transport) as client:
            connection = plex._Connection(client)
            for _ in range(plex._MAX_CATALOGUE_PAGES):
                _, raw, headers = await connection.request(
                    "GET",
                    f"{self.selection.server_url}/library/metadata/{show}/allLeaves",
                    token=self.server_token.get_secret_value(),
                    params={
                        "X-Plex-Container-Start": len(items),
                        "X-Plex-Container-Size": plex._CATALOGUE_PAGE_SIZE,
                    },
                )
                container = plex._container(raw)
                rows = _entries(container)
                start = plex._page_position(
                    container.get("offset"), headers.get("X-Plex-Container-Start")
                )
                reported = plex._page_position(
                    container.get("totalSize"),
                    headers.get("X-Plex-Container-Total-Size"),
                )
                if (
                    (start is not None or items)
                    and start != len(items)
                    or total is not None
                    and reported != total
                ):
                    raise PlaybackError("inconsistent_page")
                total = reported
                for row in rows:
                    item = _progress(row)
                    if (
                        row.get("type") != "episode"
                        or str(row.get("grandparentRatingKey")) != show
                        or item.media_key in items
                        or len(items) >= plex._MAX_CATALOGUE_ITEMS
                    ):
                        raise PlaybackError("invalid_episode")
                    items[item.media_key] = item
                if (
                    total is not None
                    and len(items) == total
                    or total is None
                    and start is None
                    and len(rows) < plex._CATALOGUE_PAGE_SIZE
                    or total is None
                    and not rows
                ):
                    return tuple(items.values())
                if not rows or total is not None and len(items) > total:
                    raise PlaybackError("incomplete_page")
        raise PlaybackError("too_many_pages")
