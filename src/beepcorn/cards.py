# SPDX-License-Identifier: AGPL-3.0-only

from collections.abc import Iterator
from contextlib import contextmanager
from sqlite3 import Connection as SQLiteConnection
from typing import Annotated, Literal, cast

from anyio import CapacityLimiter, WouldBlock, to_thread
from fastapi import APIRouter, HTTPException, Path, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import (
    JSON,
    Column,
    Connection,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    LargeBinary,
    MetaData,
    RowMapping,
    Table,
    Text,
    and_,
    delete,
    func,
    insert,
    literal,
    select,
    update,
)
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from beepcorn.activity import ActivityDetails, ActivityEvent, record_activity
from beepcorn.artwork import MAX_IMAGE_BYTES, ArtworkError, normalize_artwork
from beepcorn.playback_policy import PlaybackOverrides
from beepcorn.plex_settings import plex_settings

Identifier = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=256)
]
Title = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1024)
]
MAX_SQLITE_INTEGER = 2**63 - 1
ResourceId = Annotated[int, Path(ge=1, le=MAX_SQLITE_INTEGER)]
_artwork_uploads = CapacityLimiter(2)


class MediaTarget(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["film", "series"]
    server_id: Identifier
    media_key: Identifier
    title: Title


class DesignSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    template: Literal["borderless", "framed", "branded"] = "borderless"
    template_version: Annotated[int, Field(strict=True, ge=1, le=1)] = 1
    crop: Literal["fill", "fit"] = "fill"
    font: Literal["fredoka", "dm-sans"] = "fredoka"


class CardCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target: MediaTarget
    design: DesignSpec = Field(default_factory=DesignSpec)
    playback_overrides: PlaybackOverrides = Field(default_factory=PlaybackOverrides)


class CardBatchCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cards: Annotated[list[CardCreate], Field(min_length=1, max_length=100)]


class CardPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    playback_overrides: PlaybackOverrides | None


class PrintState(BaseModel):
    model_config = ConfigDict(extra="forbid")

    printed: Annotated[bool, Field(strict=True)]


class DesignRevision(BaseModel):
    revision: int
    design: DesignSpec
    printed: bool
    has_artwork: bool = False


class CardView(BaseModel):
    id: int
    target: MediaTarget
    playback_overrides: PlaybackOverrides
    current_design: DesignRevision
    paired: bool = False


metadata = MetaData()
cards = Table(
    "card",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("kind", Text, nullable=False),
    Column("server_id", Text, nullable=False),
    Column("media_key", Text, nullable=False),
    Column("title", Text, nullable=False),
    Column("playback_overrides", JSON, nullable=False),
    sqlite_autoincrement=True,
)
bindings = Table(
    "tag_binding",
    metadata,
    Column("tag_id", Text, primary_key=True),
    Column(
        "card_id", Integer, ForeignKey("card.id", ondelete="CASCADE"), nullable=False
    ),
)
has_binding = select(bindings.c.tag_id).where(bindings.c.card_id == cards.c.id).exists()
designs = Table(
    "card_design_revision",
    metadata,
    Column(
        "card_id", Integer, ForeignKey("card.id", ondelete="CASCADE"), primary_key=True
    ),
    Column("revision", Integer, primary_key=True),
    Column("spec", JSON, nullable=False),
    Column("artwork_png", LargeBinary),
)
print_states = Table(
    "card_print_state",
    metadata,
    Column("card_id", Integer, primary_key=True),
    Column("revision", Integer, primary_key=True),
    ForeignKeyConstraint(
        ["card_id", "revision"],
        ["card_design_revision.card_id", "card_design_revision.revision"],
        ondelete="CASCADE",
    ),
)

print_join = and_(
    print_states.c.card_id == designs.c.card_id,
    print_states.c.revision == designs.c.revision,
)
printed = print_states.c.card_id.is_not(None).label("printed")
has_artwork = designs.c.artwork_png.is_not(None).label("has_artwork")
revision_query = select(
    designs.c.revision, designs.c.spec, printed, has_artwork
).select_from(designs.outerjoin(print_states, print_join))
latest_revision = (
    select(func.max(designs.c.revision))
    .where(designs.c.card_id == cards.c.id)
    .correlate(cards)
    .scalar_subquery()
)
latest_artwork = (
    select(designs.c.artwork_png)
    .where(designs.c.card_id == cards.c.id)
    .order_by(designs.c.revision.desc())
    .limit(1)
    .correlate(cards)
    .scalar_subquery()
)
latest_spec = (
    select(designs.c.spec)
    .where(designs.c.card_id == cards.c.id)
    .order_by(designs.c.revision.desc())
    .limit(1)
    .correlate(cards)
    .scalar_subquery()
)
card_query = select(
    cards,
    designs.c.revision,
    designs.c.spec,
    printed,
    has_artwork,
    has_binding.label("paired"),
).select_from(
    cards.join(
        designs,
        and_(designs.c.card_id == cards.c.id, designs.c.revision == latest_revision),
    ).outerjoin(print_states, print_join)
)


def _design_revision(row: RowMapping) -> DesignRevision:
    return DesignRevision(
        revision=row["revision"],
        design=DesignSpec.model_validate(row["spec"]),
        printed=row["printed"],
        has_artwork=row["has_artwork"],
    )


def _card_view(row: RowMapping) -> CardView:
    return CardView(
        id=row["id"],
        target=MediaTarget(
            kind=row["kind"],
            server_id=row["server_id"],
            media_key=row["media_key"],
            title=row["title"],
        ),
        playback_overrides=PlaybackOverrides.model_validate(row["playback_overrides"]),
        current_design=_design_revision(row),
        paired=row["paired"],
    )


def _read_card(connection: Connection, card_id: int) -> CardView:
    row = (
        connection.execute(card_query.where(cards.c.id == card_id))
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Card not found.")
    return _card_view(row)


def _read_revision(
    connection: Connection, card_id: int, revision: int
) -> DesignRevision:
    row = (
        connection.execute(
            revision_query.where(
                designs.c.card_id == card_id, designs.c.revision == revision
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Design revision not found.")
    return _design_revision(row)


def _insert_card(connection: Connection, card: CardCreate) -> CardView:
    card_id = connection.execute(
        insert(cards)
        .values(
            **card.target.model_dump(),
            playback_overrides=card.playback_overrides.model_dump(
                mode="json", exclude_none=True
            ),
        )
        .returning(cards.c.id)
    ).scalar_one()
    connection.execute(
        insert(designs).values(
            card_id=card_id, revision=1, spec=card.design.model_dump(mode="json")
        )
    )
    _record_card_edit(connection, card_id, ActivityDetails(operation="created"))
    return CardView(
        id=card_id,
        target=card.target,
        playback_overrides=card.playback_overrides,
        current_design=DesignRevision(revision=1, design=card.design, printed=False),
    )


def _record_card_edit(
    connection: Connection, card_id: int, details: ActivityDetails
) -> None:
    record_activity(
        connection,
        ActivityEvent(
            kind="card_edit", outcome="success", card_id=card_id, details=details
        ),
    )


router = APIRouter(prefix="/api/v1/cards")


@router.get("")
def list_cards(
    request: Request,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0, le=MAX_SQLITE_INTEGER)] = 0,
    q: Annotated[str, Query(max_length=200)] = "",
    kind: Literal["film", "series"] | None = None,
    printed: bool | None = None,
    paired: bool | None = None,
) -> list[CardView]:
    statement = card_query
    query = q.strip().casefold()
    if kind is not None:
        statement = statement.where(cards.c.kind == kind)
    if paired is not None:
        statement = statement.where(has_binding == paired)
    if printed is not None:
        statement = statement.where(print_states.c.card_id.is_not(None) == printed)
    with request.app.state.database.connect() as connection:
        if query:
            # SQLite's lower() folds ASCII only. Use the same Unicode fold as the catalogue.
            driver = cast(SQLiteConnection, connection.connection.driver_connection)
            driver.create_function(
                "beepcorn_casefold", 1, str.casefold, deterministic=True
            )
            statement = statement.where(
                func.instr(func.beepcorn_casefold(cards.c.title), query) > 0
            )
        rows = connection.execute(
            statement.order_by(cards.c.id).limit(limit).offset(offset)
        ).mappings()
        return [_card_view(row) for row in rows]


@router.post("", status_code=201)
def create_card(card: CardCreate, request: Request) -> CardView:
    with request.app.state.database.begin() as connection:
        return _insert_card(connection, card)


@router.post("/batch", status_code=201)
def create_batch(batch: CardBatchCreate, request: Request) -> list[CardView]:
    with request.app.state.database.begin() as connection:
        return [_insert_card(connection, card) for card in batch.cards]


@router.get("/{card_id}")
def get_card(card_id: ResourceId, request: Request) -> CardView:
    with request.app.state.database.connect() as connection:
        return _read_card(connection, card_id)


@router.patch("/{card_id}")
def update_card(card_id: ResourceId, patch: CardPatch, request: Request) -> CardView:
    overrides = patch.playback_overrides or PlaybackOverrides()
    with request.app.state.database.begin() as connection:
        connection.execute(
            update(cards)
            .where(cards.c.id == card_id)
            .values(
                playback_overrides=overrides.model_dump(mode="json", exclude_none=True)
            )
        )
        saved = _read_card(connection, card_id)
        _record_card_edit(connection, card_id, ActivityDetails(operation="updated"))
        return saved


@router.delete("/{card_id}", status_code=204)
def delete_card(card_id: ResourceId, request: Request) -> Response:
    with request.app.state.database.begin() as connection:
        deleted = connection.execute(
            delete(cards).where(cards.c.id == card_id).returning(cards.c.id)
        ).scalar_one_or_none()
        if deleted is None:
            raise HTTPException(status_code=404, detail="Card not found.")
        _record_card_edit(connection, card_id, ActivityDetails(operation="deleted"))
    return Response(status_code=204)


@router.get("/{card_id}/design-revisions")
def list_revisions(card_id: ResourceId, request: Request) -> list[DesignRevision]:
    with request.app.state.database.connect() as connection:
        rows = connection.execute(
            revision_query.where(designs.c.card_id == card_id).order_by(
                designs.c.revision
            )
        ).mappings()
        revisions = [_design_revision(row) for row in rows]
    if not revisions:
        raise HTTPException(status_code=404, detail="Card not found.")
    return revisions


@router.post("/{card_id}/design-revisions", status_code=201)
def create_revision(
    card_id: ResourceId, design: DesignSpec, request: Request
) -> DesignRevision:
    # Allocate the next revision and insert it in a single write statement.
    candidate = select(
        cards.c.id,
        func.coalesce(latest_revision, 0) + 1,
        literal(design.model_dump(mode="json"), JSON),
        latest_artwork,
    ).where(cards.c.id == card_id)
    with request.app.state.database.begin() as connection:
        revision = connection.execute(
            insert(designs)
            .from_select(["card_id", "revision", "spec", "artwork_png"], candidate)
            .returning(designs.c.revision)
        ).scalar_one_or_none()
        if revision is None:
            raise HTTPException(status_code=404, detail="Card not found.")
        _record_card_edit(
            connection, card_id, ActivityDetails(operation="design_added")
        )
        return _read_revision(connection, card_id, revision)


def save_artwork(
    request: Request, card_id: int, image: bytes, settings_revision: int | None = None
) -> DesignRevision:
    candidate = select(
        cards.c.id, latest_revision + 1, latest_spec, literal(image, LargeBinary)
    ).where(cards.c.id == card_id)
    with request.app.state.database.begin() as connection:
        if settings_revision is not None:
            matched = connection.execute(
                update(plex_settings)
                .where(
                    plex_settings.c.id == 1,
                    plex_settings.c.revision == settings_revision,
                )
                .values(revision=settings_revision)
            )
            if matched.rowcount != 1:
                raise HTTPException(409, "Plex settings changed. Choose artwork again.")
        revision = connection.execute(
            insert(designs)
            .from_select(["card_id", "revision", "spec", "artwork_png"], candidate)
            .returning(designs.c.revision)
        ).scalar_one_or_none()
        if revision is None:
            raise HTTPException(status_code=404, detail="Card not found.")
        _record_card_edit(
            connection, card_id, ActivityDetails(operation="design_added")
        )
        return _read_revision(connection, card_id, revision)


@contextmanager
def artwork_slot() -> Iterator[None]:
    try:
        _artwork_uploads.acquire_nowait()
    except WouldBlock:
        raise HTTPException(
            status_code=429, detail="Artwork requests are busy."
        ) from None
    try:
        yield
    finally:
        _artwork_uploads.release()


@router.post("/{card_id}/artwork", status_code=201)
async def upload_artwork(card_id: ResourceId, request: Request) -> DesignRevision:
    with artwork_slot():
        content = bytearray()
        async for chunk in request.stream():
            if len(content) + len(chunk) > MAX_IMAGE_BYTES:
                raise HTTPException(status_code=413, detail="Artwork is too large.")
            content.extend(chunk)
        try:
            image = await to_thread.run_sync(normalize_artwork, bytes(content))
        except ArtworkError:
            raise HTTPException(
                status_code=422, detail="Invalid or unsupported artwork."
            ) from None
        return await to_thread.run_sync(save_artwork, request, card_id, image)


@router.get("/{card_id}/design-revisions/{revision}/artwork", response_class=Response)
def get_artwork(
    card_id: ResourceId, revision: ResourceId, request: Request
) -> Response:
    with request.app.state.database.connect() as connection:
        image = connection.execute(
            select(designs.c.artwork_png).where(
                designs.c.card_id == card_id, designs.c.revision == revision
            )
        ).scalar_one_or_none()
    if image is None:
        raise HTTPException(status_code=404, detail="Artwork not found.")
    return artwork_response(image)


def artwork_response(image: bytes) -> Response:
    return Response(
        image, media_type="image/png", headers={"X-Content-Type-Options": "nosniff"}
    )


@router.put("/{card_id}/design-revisions/{revision}/print-state")
def set_print_state(
    card_id: ResourceId, revision: ResourceId, state: PrintState, request: Request
) -> DesignRevision:
    with request.app.state.database.begin() as connection:
        return update_print_state(connection, card_id, revision, state.printed)


def update_print_state(
    connection: Connection, card_id: int, revision: int, is_printed: bool
) -> DesignRevision:
    if is_printed:
        candidate = select(designs.c.card_id, designs.c.revision).where(
            designs.c.card_id == card_id, designs.c.revision == revision
        )
        changed = connection.execute(
            sqlite_insert(print_states)
            .from_select(["card_id", "revision"], candidate)
            .on_conflict_do_nothing()
        )
    else:
        changed = connection.execute(
            delete(print_states).where(
                print_states.c.card_id == card_id,
                print_states.c.revision == revision,
            )
        )
    result = _read_revision(connection, card_id, revision)
    if changed.rowcount:
        _record_card_edit(
            connection,
            card_id,
            ActivityDetails(
                operation="print_marked" if is_printed else "print_cleared"
            ),
        )
    return result
