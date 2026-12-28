# SPDX-License-Identifier: AGPL-3.0-only

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Annotated, Self
from uuid import UUID

from anyio import to_thread
from fastapi import APIRouter, HTTPException, Request
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    field_validator,
    model_validator,
)
from sqlalchemy import (
    JSON,
    Column,
    Connection,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    select,
    update,
)

from beepcorn import plex
from beepcorn.activity import ActivityDetails, ActivityEvent, record_activity
from beepcorn.auth import session_digest
from beepcorn.plex_sign_in import (
    MAX_SIGN_IN_SECONDS,
    PlexSignIn,
    SignInAttempt,
    SignInStatus,
)

TOKEN_VARIABLE = "BEEPCORN_PLEX_TOKEN"
ServerId = Annotated[str, Field(pattern=r"^[A-Za-z0-9._-]{1,128}$")]
LibraryId = Annotated[str, Field(pattern=r"^[0-9]{1,20}$")]
LibraryIds = Annotated[list[LibraryId], Field(min_length=1, max_length=100)]
ServerUrl = Annotated[str, Field(max_length=2048)]

plex_settings = Table(
    "plex_settings",
    MetaData(),
    Column("id", Integer, primary_key=True),
    Column("client_id", String, nullable=False),
    Column("token", Text),
    Column("selection", JSON(none_as_null=True)),
    Column("revision", Integer, nullable=False),
)


class PlexSelection(BaseModel):
    account_profile_id: str
    server_id: ServerId
    server_url: ServerUrl
    library_ids: LibraryIds


class PlexSettingsView(BaseModel):
    token_configured: bool
    locked: dict[str, str]
    selection: PlexSelection | None


class _TokenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    token: SecretStr | None = None
    sign_in_id: UUID | None = None

    @model_validator(mode="after")
    def validate_credential_source(self) -> Self:
        if self.token is not None and self.sign_in_id is not None:
            raise ValueError("Choose one Plex credential source.")
        return self

    @field_validator("token")
    @classmethod
    def validate_token(cls, token: SecretStr | None) -> SecretStr:
        if token is None or not plex.is_token(token.get_secret_value()):
            raise ValueError("Supply a Plex token or omit the token field.")
        return token


def _validate_origin(value: str | None) -> str | None:
    if value is None:
        return None
    origin = plex.normalize_origin(value)
    if origin is None:
        raise ValueError("Supply an HTTPS server origin.")
    return origin


class PlexDiscoveryRequest(_TokenRequest):
    server_id: ServerId | None = None
    server_url: ServerUrl | None = None

    _origin = field_validator("server_url")(_validate_origin)

    @model_validator(mode="after")
    def validate_server(self) -> Self:
        if (self.server_id is None) != (self.server_url is None):
            raise ValueError("Supply both the Plex server ID and origin.")
        return self


class PlexSelectionRequest(_TokenRequest):
    server_id: ServerId
    server_url: ServerUrl
    library_ids: LibraryIds

    _origin = field_validator("server_url")(_validate_origin)

    @field_validator("library_ids")
    @classmethod
    def validate_unique_library_ids(cls, library_ids: list[str]) -> list[str]:
        if len(set(library_ids)) != len(library_ids):
            raise ValueError("Select each Plex library once.")
        return library_ids


@dataclass(frozen=True, slots=True)
class StoredPlexSettings:
    client_id: str
    token: SecretStr | None
    selection: PlexSelection | None
    revision: int


def read_environment() -> SecretStr | None:
    value = os.environ.get(TOKEN_VARIABLE)
    if value is None:
        return None
    if not plex.is_token(value):
        raise RuntimeError(f"Invalid setting in {TOKEN_VARIABLE}.")
    return SecretStr(value)


def read_stored_settings(connection: Connection) -> StoredPlexSettings:
    row = connection.execute(select(plex_settings)).mappings().one()
    return StoredPlexSettings(
        client_id=row["client_id"],
        token=SecretStr(row["token"]) if row["token"] is not None else None,
        selection=(
            PlexSelection.model_validate(row["selection"])
            if row["selection"] is not None
            else None
        ),
        revision=row["revision"],
    )


def _view(stored: StoredPlexSettings, override: SecretStr | None) -> PlexSettingsView:
    return PlexSettingsView(
        token_configured=override is not None or stored.token is not None,
        locked={"token": TOKEN_VARIABLE} if override is not None else {},
        selection=stored.selection,
    )


def get_stored_settings(request: Request) -> StoredPlexSettings:
    with request.app.state.database.connect() as connection:
        return read_stored_settings(connection)


async def _discover(
    request: Request,
    credentials: _TokenRequest,
    server_id: str | None,
    server_url: str | None,
    guided_token: SecretStr | None,
) -> tuple[StoredPlexSettings, plex.PlexDiscovery]:
    override = request.app.state.plex_token_override
    if override is not None and "token" in credentials.model_fields_set:
        raise HTTPException(409, "The Plex token is locked.")
    stored = await to_thread.run_sync(get_stored_settings, request)
    token = override or guided_token or credentials.token or stored.token
    if token is None:
        raise HTTPException(409, "Supply a Plex token first.")
    try:
        discovery = await plex.discover(
            token.get_secret_value(),
            stored.client_id,
            server_id=server_id,
            server_url=server_url,
            transport=request.app.state.plex_transport,
        )
    except plex.PlexAuthenticationError:
        raise HTTPException(502, "Plex rejected the token.") from None
    except plex.PlexSelectionError:
        raise HTTPException(
            422, "Choose an available Plex server and origin."
        ) from None
    except plex.PlexProbeError:
        raise HTTPException(502, "Plex discovery failed.") from None
    return stored, discovery


def _save_selection(
    request: Request,
    stored: StoredPlexSettings,
    selection: PlexSelection,
    token: SecretStr | None,
) -> PlexSettingsView:
    values = {
        "selection": selection.model_dump(mode="json"),
        "revision": stored.revision + 1,
    }
    if token is not None:
        values["token"] = token.get_secret_value()
    with request.app.state.database.begin() as connection:
        changed = connection.execute(
            update(plex_settings)
            .where(
                plex_settings.c.id == 1,
                plex_settings.c.revision == stored.revision,
            )
            .values(values)
        )
        if changed.rowcount != 1:
            raise HTTPException(409, "Plex settings changed. Retry the selection.")
        record_activity(
            connection,
            ActivityEvent(
                kind="configuration_edit",
                outcome="success",
                details=ActivityDetails(operation="updated", integration="plex"),
            ),
        )
        return _view(
            read_stored_settings(connection), request.app.state.plex_token_override
        )


router = APIRouter(prefix="/api/v1/settings/plex")


class SignInView(BaseModel):
    id: UUID
    status: SignInStatus


class StartedSignIn(SignInView):
    authorization_url: str
    expires_in: int


def _sign_in(request: Request) -> PlexSignIn:
    if request.app.state.plex_token_override is not None:
        raise HTTPException(409, "The Plex token is locked.")
    return request.app.state.plex_sign_in


def _require_attempt(
    sign_in: PlexSignIn, request: Request, attempt_id: UUID
) -> SignInAttempt:
    attempt = sign_in.find(attempt_id, session_digest(request))
    if attempt is None:
        raise HTTPException(404, "Plex sign-in attempt was not found.")
    return attempt


@asynccontextmanager
async def _guided_attempt(
    request: Request, attempt_id: UUID | None
) -> AsyncIterator[SignInAttempt | None]:
    if attempt_id is None:
        yield None
        return
    sign_in = _sign_in(request)
    async with sign_in.lock:
        attempt = _require_attempt(sign_in, request, attempt_id)
        if attempt.status != "authorized" or attempt.token is None:
            raise HTTPException(409, "Complete Plex sign-in first.")
        yield attempt


@router.post("/sign-in", status_code=201)
async def start_plex_sign_in(request: Request) -> StartedSignIn:
    sign_in = _sign_in(request)
    async with sign_in.lock:
        current = sign_in.attempt
        if current is not None:
            current.expire()
            if current.status in ("pending", "authorized"):
                raise HTTPException(409, "A Plex sign-in attempt is already open.")
        stored = await to_thread.run_sync(get_stored_settings, request)
        try:
            pin = await plex.create_pin(
                stored.client_id, transport=request.app.state.plex_transport
            )
        except plex.PlexProbeError:
            raise HTTPException(502, "Plex sign-in could not start.") from None
        duration = min(pin.expires_in, MAX_SIGN_IN_SECONDS)
        attempt = sign_in.start(session_digest(request), pin.id, duration)
        return StartedSignIn(
            id=attempt.id,
            status=attempt.status,
            authorization_url=pin.authorization_url,
            expires_in=duration,
        )


@router.post("/sign-in/{attempt_id}/check")
async def check_plex_sign_in(attempt_id: UUID, request: Request) -> SignInView:
    sign_in = _sign_in(request)
    async with sign_in.lock:
        attempt = _require_attempt(sign_in, request, attempt_id)
        if attempt.status == "pending":
            stored = await to_thread.run_sync(get_stored_settings, request)
            try:
                outcome = await plex.check_pin(
                    stored.client_id,
                    attempt.pin_id,
                    transport=request.app.state.plex_transport,
                )
            except plex.PlexProbeError:
                raise HTTPException(502, "Plex sign-in check failed.") from None
            attempt.expire()
            if attempt.status == "pending":
                attempt.status = outcome.status
                if outcome.token is not None:
                    attempt.token = SecretStr(outcome.token)
        return SignInView(id=attempt.id, status=attempt.status)


@router.delete("/sign-in/{attempt_id}")
async def cancel_plex_sign_in(attempt_id: UUID, request: Request) -> SignInView:
    sign_in = _sign_in(request)
    async with sign_in.lock:
        attempt = _require_attempt(sign_in, request, attempt_id)
        if attempt.status in ("pending", "authorized"):
            attempt.finish("cancelled")
        return SignInView(id=attempt.id, status=attempt.status)


@router.get("")
def get_plex_settings(request: Request) -> PlexSettingsView:
    return _view(get_stored_settings(request), request.app.state.plex_token_override)


@router.post("/discover")
async def discover_plex(
    candidate: PlexDiscoveryRequest, request: Request
) -> plex.PlexDiscovery:
    async with _guided_attempt(request, candidate.sign_in_id) as attempt:
        _, discovery = await _discover(
            request,
            candidate,
            candidate.server_id,
            candidate.server_url,
            attempt.token if attempt is not None else None,
        )
    return discovery


@router.put("")
async def put_plex_settings(
    chosen: PlexSelectionRequest, request: Request
) -> PlexSettingsView:
    async with _guided_attempt(request, chosen.sign_in_id) as attempt:
        token = attempt.token if attempt is not None else chosen.token
        stored, discovery = await _discover(
            request, chosen, chosen.server_id, chosen.server_url, token
        )
        available = {library.id for library in discovery.libraries or ()}
        if not available.issuperset(chosen.library_ids):
            raise HTTPException(422, "Choose available film or series libraries.")
        selection = PlexSelection(
            account_profile_id=discovery.account_profile_id,
            server_id=chosen.server_id,
            server_url=chosen.server_url,
            library_ids=chosen.library_ids,
        )
        if attempt is not None:
            attempt.expire()
            if attempt.status == "expired":
                raise HTTPException(409, "Plex sign-in expired.")
        saved = await to_thread.run_sync(
            _save_selection, request, stored, selection, token
        )
        if attempt is not None:
            attempt.finish("saved")
        return saved
