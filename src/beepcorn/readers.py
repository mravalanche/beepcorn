# SPDX-License-Identifier: AGPL-3.0-only

from typing import Annotated, Literal, Self
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, StringConstraints, model_validator
from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    ForeignKey,
    MetaData,
    String,
    Table,
    delete,
    insert,
    select,
    update,
)
from sqlalchemy.exc import IntegrityError

from beepcorn.activity import ActivityDetails, ActivityEvent, record_activity

Label = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)
]
Identifier = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)
]
EntityID = Annotated[
    str, StringConstraints(pattern=r"^[a-z0-9_]+\.[a-z0-9_]+$", max_length=255)
]
ReaderRole = Literal["programming", "playback", "both"]

metadata = MetaData()
destinations = Table(
    "playback_destinations",
    metadata,
    Column("id", String, primary_key=True),
    Column("name", String, nullable=False),
    Column("tv_entity_id", String, nullable=False),
    Column("input_entity_id", String, nullable=False),
    Column("input_source", String, nullable=False),
    Column("player_entity_id", String, nullable=False),
    Column("remote_entity_id", String),
    Column("plex_entity_id", String),
    Column("scan_entity_id", String),
)
registry_pins = Table(
    "destination_registry",
    metadata,
    Column(
        "destination_id",
        String,
        ForeignKey(destinations.c.id, ondelete="CASCADE"),
        primary_key=True,
    ),
    Column("identities", JSON, nullable=False),
)
readers = Table(
    "readers",
    metadata,
    Column("id", String, primary_key=True),
    Column("name", String, nullable=False),
    Column("ha_device_id", String, nullable=False),
    Column("apollo_verified", Boolean, nullable=False, server_default="0"),
    Column("role", String, nullable=False),
    Column("destination_id", String, ForeignKey(destinations.c.id)),
    Column("plex_profile_id", String),
)


class DestinationConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Label
    tv_entity_id: EntityID
    input_entity_id: EntityID
    input_source: Label
    player_entity_id: EntityID
    remote_entity_id: EntityID | None = None
    plex_entity_id: EntityID | None = None
    scan_entity_id: EntityID | None = None

    @model_validator(mode="after")
    def validate_controls(self) -> Self:
        for value, prefix in (
            (self.remote_entity_id, "remote."),
            (self.plex_entity_id, "media_player."),
            (self.scan_entity_id, "button."),
        ):
            if value is not None and not value.startswith(prefix):
                raise ValueError("Wrong Home Assistant domain for this role.")
        if self.plex_entity_id in (
            self.player_entity_id,
            self.tv_entity_id,
            self.input_entity_id,
        ):
            raise ValueError("Select the separate Plex client for playback.")
        return self


class DestinationView(DestinationConfig):
    id: UUID


class ReaderConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Label
    ha_device_id: Identifier
    role: ReaderRole
    apollo_verified: bool = False
    destination_id: UUID | None = None
    plex_profile_id: Identifier | None = None

    @model_validator(mode="after")
    def validate_role_configuration(self) -> Self:
        if self.role == "programming":
            if self.destination_id is not None or self.plex_profile_id is not None:
                raise ValueError(
                    "Programming-only readers cannot have playback settings."
                )
        elif self.destination_id is None or self.plex_profile_id is None:
            raise ValueError("Playback readers require a destination and Plex profile.")
        return self


class ReaderView(ReaderConfig):
    id: UUID


router = APIRouter(prefix="/api/v1")


@router.get("/playback-destinations")
def list_destinations(request: Request) -> list[DestinationView]:
    with request.app.state.database.connect() as connection:
        rows = connection.execute(
            select(destinations).order_by(destinations.c.name, destinations.c.id)
        ).mappings()
        return [DestinationView.model_validate(row) for row in rows]


@router.post("/playback-destinations", status_code=201)
def create_destination(config: DestinationConfig, request: Request) -> DestinationView:
    return _save_destination(config, request, destination_id=None)


@router.put("/playback-destinations/{destination_id}")
def replace_destination(
    destination_id: UUID, config: DestinationConfig, request: Request
) -> DestinationView:
    return _save_destination(config, request, destination_id)


def _save_destination(
    config: DestinationConfig, request: Request, destination_id: UUID | None
) -> DestinationView:
    values = config.model_dump()
    if destination_id is None:
        statement = (
            insert(destinations)
            .values(id=str(uuid4()), **values)
            .returning(destinations)
        )
    else:
        statement = (
            update(destinations)
            .where(destinations.c.id == str(destination_id))
            .values(**values)
            .returning(destinations)
        )
    try:
        with request.app.state.database.begin() as connection:
            row = connection.execute(statement).mappings().one_or_none()
            if row is None:
                raise HTTPException(
                    status_code=404, detail="Playback destination not found."
                )
            saved = DestinationView.model_validate(row)
            if destination_id:
                connection.execute(
                    delete(registry_pins).where(
                        registry_pins.c.destination_id == str(destination_id)
                    )
                )
            record_activity(
                connection,
                ActivityEvent(
                    kind="configuration_edit",
                    outcome="success",
                    destination_id=saved.id,
                    details=ActivityDetails(
                        operation="created" if destination_id is None else "updated"
                    ),
                ),
            )
            return saved
    except IntegrityError as error:
        if getattr(error.orig, "sqlite_errorname", None) == "SQLITE_CONSTRAINT_UNIQUE":
            raise HTTPException(
                status_code=409, detail="This player already has a destination."
            ) from None
        raise


@router.delete("/playback-destinations/{destination_id}", status_code=204)
def delete_destination(destination_id: UUID, request: Request) -> None:
    try:
        with request.app.state.database.begin() as connection:
            removed = connection.execute(
                delete(destinations).where(destinations.c.id == str(destination_id))
            ).rowcount
            if not removed:
                raise HTTPException(
                    status_code=404, detail="Playback destination not found."
                )
            record_activity(
                connection,
                ActivityEvent(
                    kind="configuration_edit",
                    outcome="success",
                    destination_id=destination_id,
                    details=ActivityDetails(operation="deleted"),
                ),
            )
    except IntegrityError as error:
        # SQLite RESTRICT can report a trigger constraint as well as a foreign key.
        if getattr(error.orig, "sqlite_errorname", None) in {
            "SQLITE_CONSTRAINT_FOREIGNKEY",
            "SQLITE_CONSTRAINT_TRIGGER",
        }:
            raise HTTPException(
                status_code=409, detail="This destination is assigned to a reader."
            ) from None
        raise


@router.get("/readers")
def list_readers(request: Request) -> list[ReaderView]:
    with request.app.state.database.connect() as connection:
        rows = connection.execute(
            select(readers).order_by(readers.c.name, readers.c.id)
        ).mappings()
        return [ReaderView.model_validate(row) for row in rows]


@router.post("/readers", status_code=201)
def create_reader(config: ReaderConfig, request: Request) -> ReaderView:
    return _save_reader(config, request, reader_id=None)


@router.put("/readers/{reader_id}")
def replace_reader(
    reader_id: UUID, config: ReaderConfig, request: Request
) -> ReaderView:
    return _save_reader(config, request, reader_id)


def _save_reader(
    config: ReaderConfig, request: Request, reader_id: UUID | None
) -> ReaderView:
    values = config.model_dump(mode="json")
    if reader_id is None:
        statement = insert(readers).values(id=str(uuid4()), **values).returning(readers)
    else:
        statement = (
            update(readers)
            .where(readers.c.id == str(reader_id))
            .values(**values)
            .returning(readers)
        )
    try:
        with request.app.state.database.begin() as connection:
            row = connection.execute(statement).mappings().one_or_none()
            if row is None:
                raise HTTPException(status_code=404, detail="Reader not found.")
            saved = ReaderView.model_validate(row)
            record_activity(
                connection,
                ActivityEvent(
                    kind="reader_edit",
                    outcome="success",
                    reader_id=saved.id,
                    destination_id=saved.destination_id,
                    details=ActivityDetails(
                        operation="created" if reader_id is None else "updated"
                    ),
                ),
            )
            return saved
    except IntegrityError as error:
        code = getattr(error.orig, "sqlite_errorname", None)
        if code == "SQLITE_CONSTRAINT_FOREIGNKEY":
            raise HTTPException(
                status_code=409, detail="Playback destination not found."
            ) from None
        if code == "SQLITE_CONSTRAINT_UNIQUE":
            raise HTTPException(
                status_code=409,
                detail="This Home Assistant device is already assigned.",
            ) from None
        raise


@router.delete("/readers/{reader_id}", status_code=204)
def delete_reader(reader_id: UUID, request: Request) -> None:
    with request.app.state.database.begin() as connection:
        removed = connection.execute(
            delete(readers).where(readers.c.id == str(reader_id))
        ).rowcount
        if not removed:
            raise HTTPException(status_code=404, detail="Reader not found.")
        record_activity(
            connection,
            ActivityEvent(
                kind="reader_edit",
                outcome="success",
                reader_id=reader_id,
                details=ActivityDetails(operation="deleted"),
            ),
        )
