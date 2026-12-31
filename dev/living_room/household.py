# SPDX-License-Identifier: AGPL-3.0-only
"""Authenticated, local household intents shared by family setup and replay.

Aliases outlive child restarts. Transient confirmations and pairing leases do
not. Only the caller owns persistence of the private demo sign-in.
"""

import secrets
from typing import TYPE_CHECKING, Any
from uuid import UUID

import httpx
from pydantic import SecretStr
from starlette.types import ASGIApp

from beepcorn.auth import issue_bootstrap_secret
from beepcorn.pairing import Session, Status
from beepcorn.playback_api import Outcome
from dev.living_room import scenario as s
from dev.living_room.access import LOCAL_ORIGIN
from dev.living_room.devices import ITEM_KEYS
from dev.living_room.ha_peer import HA_TOKEN, HA_URL, READERS, ROOMS
from dev.living_room.library import PROFILES, SERVER
from dev.living_room.plex_transport import ACCOUNT_TOKEN, RESTRICTED_TOKEN

if TYPE_CHECKING:
    from dev.living_room.host import Room

Intent = (
    s.Claim
    | s.Local
    | s.ConnectPlex
    | s.Destination
    | s.Configure
    | s.ReaderIntent
    | s.CreateCard
    | s.CardIntent
    | s.Pair
    | s.Defaults
    | s.Overrides
    | s.WebPlay
)
DESTINATIONS = "/playback-destinations"
SESSIONS = "/pairing/sessions"


class HouseholdError(RuntimeError):
    """Do not surface a response, request, session identifier or credential."""


class Household:
    def __init__(
        self,
        room: "Room",
        app: ASGIApp,
        *,
        origin: str = LOCAL_ORIGIN,
        password: SecretStr | None = None,
    ) -> None:
        self.room = room
        self.password = password
        self.cards: dict[str, int] = {}
        self.readers: dict[str, str] = {}
        self.destinations: dict[str, str] = {}
        self._leases: dict[str, UUID] = {}
        self._confirmations: dict[str, tuple[str, UUID]] = {}
        self._client = httpx.AsyncClient(
            base_url=origin,
            transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
            headers={"Origin": origin, "X-Beepcorn-Request": "1"},
            trust_env=False,
        )

    def restarted(self) -> None:
        self._leases.clear()
        self._confirmations.clear()

    async def close(self) -> None:
        self.restarted()
        self._client.cookies.clear()
        await self._client.aclose()

    async def _request(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        *,
        query: dict[str, str] | None = None,
    ) -> Any:
        response = await self._client.request(
            method, "/api/v1" + path, json=body, params=query
        )
        if not response.is_success:
            raise HouseholdError(f"Household rejected request ({response.status_code})")
        return response.json() if response.content else None

    async def _claim(self, mode: str) -> None:
        app = self.room.app
        if not app:
            raise HouseholdError("App unavailable")
        secret = issue_bootstrap_secret(app.state.database)
        if not secret:
            raise HouseholdError("Household already claimed")
        body = {"mode": mode, "bootstrap_secret": secret}
        if mode == "password":
            body["password"] = secrets.token_urlsafe(32)
        await self._request("POST", "/auth/setup", body)
        if mode == "password":
            self.password = SecretStr(body["password"])
            await self.login()

    async def login(self) -> None:
        if not self.password:
            raise HouseholdError("No demo sign-in")
        await self._request(
            "POST", "/auth/login", {"password": self.password.get_secret_value()}
        )

    async def _connect_plex(self, step: s.ConnectPlex) -> None:
        selection = {
            "server_id": SERVER.id,
            "server_url": SERVER.https_origins[0],
            "token": ACCOUNT_TOKEN if step.account == "account" else RESTRICTED_TOKEN,
        }
        await self._request("POST", "/settings/plex/discover", selection)
        libraries = {"both": ["1", "2"], "films": ["1"], "series": ["2"]}
        await self._request(
            "PUT",
            "/settings/plex",
            selection | {"library_ids": libraries[step.libraries]},
        )

    async def _save(
        self, path: str, mapping: dict[str, str], alias: str, body: dict[str, Any]
    ) -> None:
        if previous := mapping.get(alias):
            saved = await self._request("PUT", f"{path}/{previous}", body)
        else:
            saved = await self._request("POST", path, body)
        mapping[alias] = saved["id"]

    async def _destination(self, step: s.Destination) -> None:
        if step.op == "delete_destination":
            await self._request(
                "DELETE", f"{DESTINATIONS}/{self.destinations[step.room]}"
            )
            del self.destinations[step.room]
            return
        entities = ROOMS[step.room]
        await self._save(
            DESTINATIONS,
            self.destinations,
            step.room,
            {
                "name": step.room.title(),
                "tv_entity_id": entities.tv_entity_id,
                "input_entity_id": entities.input_entity_id,
                "input_source": entities.input_source,
                "player_entity_id": entities.player_entity_id,
            },
        )

    async def _configure(self, step: s.Configure) -> None:
        body = {
            "name": READERS[step.reader],
            "ha_device_id": step.reader,
            "role": step.role,
        }
        if step.room and step.profile:
            body["destination_id"] = self.destinations[step.room]
            body["plex_profile_id"] = PROFILES[step.profile].id
        await self._save("/readers", self.readers, step.reader, body)

    async def _create(self, step: s.CreateCard) -> None:
        if step.card in self.cards:
            raise HouseholdError("Duplicate card")
        # The saved catalogue may intentionally differ from the external
        # inventory. Resolve by stable rating key even after an offline rename.
        offset = 0
        while offset is not None:
            page = await self._request(
                "GET", "/catalogue", query={"limit": "100", "offset": str(offset)}
            )
            for item in page["items"]:
                if (
                    item["server_id"] == SERVER.id
                    and item["rating_key"] == ITEM_KEYS[step.title]
                ):
                    target = {
                        field: item[field] for field in ("title", "kind", "server_id")
                    }
                    target["media_key"] = item["rating_key"]
                    saved = await self._request("POST", "/cards", {"target": target})
                    self.cards[step.card] = saved["id"]
                    return
            offset = page["next_offset"]
        raise HouseholdError("Title absent from the saved catalogue")

    async def _card(self, step: s.Overrides | s.CardIntent) -> None:
        path = f"/cards/{self.cards[step.card]}"
        if isinstance(step, s.Overrides):
            await self._request(
                "PATCH",
                path,
                {"playback_overrides": step.overrides.model_dump(mode="json")},
            )
        elif step.op == "delete_card":
            await self._request("DELETE", path)
            del self.cards[step.card]
            for reader, (card, _) in tuple(self._confirmations.items()):
                if card == step.card:
                    del self._confirmations[reader]
        else:
            path += "/plex-artwork"
            posters = await self._request("GET", path)
            if not posters:
                raise HouseholdError("No available poster")
            await self._request("POST", f"{path}/{posters[0]['id']}")

    async def pairing(self, reader: str) -> Status | None:
        key = self._leases.get(reader)
        if key is None:
            return None
        state = await self._request("GET", f"{SESSIONS}/{key}")
        return Session.model_validate(state).status

    async def _reader(self, step: s.ReaderIntent | s.Pair) -> None:
        alias = step.reader
        if isinstance(step, s.Pair):
            started = await self._request(
                "POST",
                SESSIONS,
                {
                    "reader_id": self.readers[alias],
                    "card_ids": [self.cards[card] for card in step.cards],
                    "method": step.method,
                },
            )
            self._leases[alias] = UUID(started["id"])
        elif step.op == "delete_reader":
            await self._request("DELETE", f"/readers/{self.readers[alias]}")
            self._confirmations.pop(self.readers[alias], None)
            del self.readers[alias]
            self._leases.pop(alias, None)
        else:
            path = f"{SESSIONS}/{self._leases[alias]}"
            state = await self._request("GET", path)
            action = step.op.removesuffix("_pairing")
            await self._request(
                "POST", f"{path}/{action}", {"version": state["version"]}
            )

    async def _play(self, step: s.WebPlay) -> str:
        reader = self.readers[step.reader]
        body: dict[str, Any] = {"reader_id": reader, "card_id": self.cards[step.card]}
        pending = self._confirmations.pop(reader, None)
        if step.op == "stop_card":
            body["action"] = "stop"
        elif step.op == "approve_switch":
            if not pending or pending[0] != step.card:
                raise HouseholdError("No pending switch")
            body["confirmation"] = str(pending[1])
        result = Outcome.model_validate(await self._request("POST", "/play", body))
        if result.outcome == "confirm" and result.confirmation:
            self._confirmations[reader] = (step.card, result.confirmation)
        self.room.world.emit(
            "app",
            step.reader,
            "outcome",
            "success" if result.outcome == "submitted" else result.outcome,
        )
        return result.outcome

    async def execute(self, step: Intent) -> str | None:
        """Run a validated intent. Return only a safe web playback outcome."""
        try:
            if isinstance(step, s.Claim):
                await self._claim(step.mode)
            elif isinstance(step, s.ConnectPlex):
                await self._connect_plex(step)
            elif isinstance(step, s.Destination):
                await self._destination(step)
            elif isinstance(step, s.Configure):
                await self._configure(step)
            elif isinstance(step, s.CreateCard):
                await self._create(step)
            elif isinstance(step, (s.CardIntent, s.Overrides)):
                await self._card(step)
            elif isinstance(step, (s.ReaderIntent, s.Pair)):
                await self._reader(step)
            elif isinstance(step, s.Defaults):
                await self._request(
                    "PUT",
                    "/settings/playback",
                    step.preferences.model_dump(mode="json"),
                )
                self._confirmations.clear()
            elif isinstance(step, s.WebPlay):
                return await self._play(step)
            elif step.op == "connect_ha":
                await self._request(
                    "PATCH",
                    "/settings",
                    {
                        "home_assistant_url": HA_URL,
                        "home_assistant_token": HA_TOKEN,
                    },
                )
                await self._request("POST", "/settings/home-assistant/check")
            elif step.op == "refresh":
                await self._request("POST", "/catalogue/sync")
            else:
                raise HouseholdError("Unsupported household intent")
        except (KeyError, ValueError, httpx.HTTPError):
            raise HouseholdError("Cannot resolve household intent") from None
        return None

    async def seed(self) -> None:
        """Only for a new household, before its scenario epoch begins."""
        if self.room.config.fixture != "family":
            return
        steps: tuple[Intent, ...] = (
            s.Claim(at_ms=0, op="claim", mode="password"),
            s.Local(at_ms=0, op="connect_ha"),
            s.ConnectPlex(at_ms=0, op="connect_plex"),
            s.Local(at_ms=0, op="refresh"),
            s.Destination(at_ms=0, op="save_destination", room="lounge"),
            s.Destination(at_ms=0, op="save_destination", room="study"),
            s.Configure(
                at_ms=0,
                op="save_reader",
                reader="desk",
                role="both",
                room="lounge",
                profile="alex",
            ),
            s.Configure(
                at_ms=0,
                op="save_reader",
                reader="hall",
                role="both",
                room="lounge",
                profile="sam",
            ),
            s.Configure(
                at_ms=0,
                op="save_reader",
                reader="den",
                role="playback",
                room="study",
                profile="alex",
            ),
            s.Configure(at_ms=0, op="save_reader", reader="phone", role="programming"),
            s.CreateCard(at_ms=0, op="create_card", card="film", title="film"),
            s.CreateCard(at_ms=0, op="create_card", card="series", title="series"),
            s.CardIntent(at_ms=0, op="save_poster", card="film"),
            s.CardIntent(at_ms=0, op="save_poster", card="series"),
            s.Pair(
                at_ms=0,
                op="pair",
                reader="desk",
                cards=("film", "series"),
                method="writer",
            ),
        )
        for step in steps:
            await self.execute(step)
        writer = self.room.registry.writers["desk"]
        for card, expected in (("film", "remove"), ("series", "complete")):
            await self.room.ingress.present("desk", card)
            await self.room.world.clock.advance(writer.write_ms + writer.readback_ms)
            if await self.pairing("desk") != expected:
                raise HouseholdError("Family pairing verification failed")
            await self.room.ingress.lift("desk")
        self._leases.clear()
