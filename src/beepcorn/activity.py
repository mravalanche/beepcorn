# SPDX-License-Identifier: AGPL-3.0-only

import time
from collections.abc import AsyncIterator
from typing import Annotated, Literal
from uuid import UUID

import anyio
from anyio.abc import TaskStatus
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import (
    JSON,
    Column,
    Connection,
    Engine,
    Integer,
    MetaData,
    String,
    Table,
    delete,
    insert,
    select,
    update,
)
from sqlalchemy.sql.elements import ColumnElement

from beepcorn.auth import require_access

MAX_SQLITE_INTEGER = 2**63 - 1
MAX_PAGE_SIZE = 100
DAY_MS = 86_400_000
POLL_SECONDS = 1
HEARTBEAT_SECONDS = 15
PURGE_SECONDS = 3_600

ActivityKind = Literal[
    "scan",
    "playback_request",
    "playback_outcome",
    "pairing",
    "card_edit",
    "reader_edit",
    "configuration_edit",
    "connection",
]
ActivityOutcome = Literal["pending", "success", "failure", "ignored"]
PositiveId = Annotated[int, Field(strict=True, ge=1, le=MAX_SQLITE_INTEGER)]
Timestamp = Annotated[int, Field(strict=True, ge=0, le=MAX_SQLITE_INTEGER)]

metadata = MetaData()
events = Table(
    "activity_events",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("occurred_at_ms", Integer, nullable=False),
    Column("kind", String, nullable=False),
    Column("outcome", String, nullable=False),
    Column("card_id", Integer),
    Column("reader_id", String),
    Column("destination_id", String),
    Column("request_id", String),
    Column("details", JSON, nullable=False),
)
retention = Table(
    "activity_retention",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("days", Integer, nullable=False),
)


class ActivityDetails(BaseModel):
    """Structured details without user text, credentials or external payloads."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    operation: (
        Literal[
            "created",
            "updated",
            "deleted",
            "design_added",
            "print_marked",
            "print_cleared",
        ]
        | None
    ) = None
    reason: (
        Literal[
            "unavailable",
            "unrecognized_card",
            "confirmation_required",
            "destination_busy",
            "session_mismatch",
            "authentication_failed",
            "timeout",
            "disconnected",
            "invalid_configuration",
            "conflict",
            "cancelled",
            "expired",
        ]
        | None
    ) = None
    integration: Literal["home_assistant", "plex"] | None = None
    season: Annotated[int, Field(strict=True, ge=0, le=MAX_SQLITE_INTEGER)] | None = (
        None
    )
    episode: PositiveId | None = None


class ActivityEvent(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    kind: ActivityKind
    outcome: ActivityOutcome
    card_id: PositiveId | None = None
    reader_id: UUID | None = None
    destination_id: UUID | None = None
    request_id: UUID | None = None
    details: ActivityDetails = Field(default_factory=ActivityDetails)


class ActivityEntry(ActivityEvent):
    id: PositiveId
    occurred_at_ms: Timestamp


class ActivityFilters(BaseModel):
    kind: ActivityKind | None = None
    outcome: ActivityOutcome | None = None
    card_id: Annotated[int, Field(ge=1, le=MAX_SQLITE_INTEGER)] | None = None
    reader_id: UUID | None = None
    destination_id: UUID | None = None
    request_id: UUID | None = None
    since_ms: Annotated[int, Field(ge=0, le=MAX_SQLITE_INTEGER)] | None = None
    before_ms: Annotated[int, Field(ge=0, le=MAX_SQLITE_INTEGER)] | None = None


class ActivityPage(BaseModel):
    entries: list[ActivityEntry]
    next_before_id: int | None


class RetentionPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")

    days: Annotated[int, Field(strict=True, ge=1, le=3650)]


def _now_ms() -> int:
    return time.time_ns() // 1_000_000


def record_activity(
    connection: Connection, event: ActivityEvent, *, occurred_at_ms: int | None = None
) -> int:
    """Record an event in the caller's transaction."""
    timestamp = _now_ms() if occurred_at_ms is None else occurred_at_ms
    if type(timestamp) is not int or not 0 <= timestamp <= MAX_SQLITE_INTEGER:
        raise ValueError("Activity timestamp must be a non-negative Unix millisecond.")
    values = event.model_dump(mode="json")
    return connection.execute(
        insert(events).values(occurred_at_ms=timestamp, **values).returning(events.c.id)
    ).scalar_one()


def _filter_conditions(filters: ActivityFilters) -> list[ColumnElement[bool]]:
    if (
        filters.since_ms is not None
        and filters.before_ms is not None
        and filters.since_ms >= filters.before_ms
    ):
        raise HTTPException(status_code=422, detail="Invalid activity time range.")
    criteria = [
        events.c[name] == value
        for name, value in filters.model_dump(
            mode="json", exclude_none=True, exclude={"since_ms", "before_ms"}
        ).items()
    ]
    if filters.since_ms is not None:
        criteria.append(events.c.occurred_at_ms >= filters.since_ms)
    if filters.before_ms is not None:
        criteria.append(events.c.occurred_at_ms < filters.before_ms)
    return criteria


def _purge_activity(connection: Connection, now_ms: int) -> int:
    days = select(retention.c.days).where(retention.c.id == 1).scalar_subquery()
    return connection.execute(
        delete(events).where(events.c.occurred_at_ms < now_ms - days * DAY_MS)
    ).rowcount


def purge_activity(engine: Engine, *, now_ms: int | None = None) -> int:
    """Remove events strictly older than the persisted retention window."""
    with engine.begin() as connection:
        return _purge_activity(connection, _now_ms() if now_ms is None else now_ms)


async def maintain_activity(engine: Engine, *, task_status: TaskStatus[None]) -> None:
    """Purge at startup and hourly until the service task is cancelled."""
    await anyio.to_thread.run_sync(purge_activity, engine)
    task_status.started()
    while True:
        await anyio.sleep(PURGE_SECONDS)
        await anyio.to_thread.run_sync(purge_activity, engine)


router = APIRouter(prefix="/api/v1/activity")


@router.get("")
def list_activity(
    request: Request,
    filters: Annotated[ActivityFilters, Depends()],
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 50,
    before_id: Annotated[int | None, Query(ge=1, le=MAX_SQLITE_INTEGER)] = None,
) -> ActivityPage:
    criteria = _filter_conditions(filters)
    if before_id is not None:
        criteria.append(events.c.id < before_id)
    with request.app.state.database.connect() as connection:
        rows = (
            connection.execute(
                select(events)
                .where(*criteria)
                .order_by(events.c.id.desc())
                .limit(limit + 1)
            )
            .mappings()
            .all()
        )
    entries = [ActivityEntry.model_validate(row) for row in rows[:limit]]
    next_id = entries[-1].id if len(rows) > limit else None
    return ActivityPage(entries=entries, next_before_id=next_id)


@router.get("/retention")
def get_retention(request: Request) -> RetentionPolicy:
    with request.app.state.database.connect() as connection:
        days = connection.execute(
            select(retention.c.days).where(retention.c.id == 1)
        ).scalar_one()
    return RetentionPolicy(days=days)


@router.put("/retention")
def update_retention(policy: RetentionPolicy, request: Request) -> RetentionPolicy:
    with request.app.state.database.begin() as connection:
        connection.execute(
            update(retention).where(retention.c.id == 1).values(days=policy.days)
        )
        _purge_activity(connection, _now_ms())
    return policy


def _read_live_batch(
    request: Request, criteria: list[ColumnElement[bool]], after_id: int
) -> list[ActivityEntry]:
    # A stream already open during sign-out must stop exposing events.
    require_access(request)
    with request.app.state.database.connect() as connection:
        rows = (
            connection.execute(
                select(events)
                .where(*criteria, events.c.id > after_id)
                .order_by(events.c.id)
                .limit(MAX_PAGE_SIZE)
            )
            .mappings()
            .all()
        )
    return [ActivityEntry.model_validate(row) for row in rows]


async def _live_events(
    request: Request, criteria: list[ColumnElement[bool]], cursor: int
) -> AsyncIterator[str]:
    heartbeat = time.monotonic()
    while True:
        try:
            entries = await anyio.to_thread.run_sync(
                _read_live_batch, request, criteria, cursor
            )
        except HTTPException:
            return
        if entries:
            for entry in entries:
                cursor = entry.id
                yield f"id: {cursor}\nevent: activity\ndata: {entry.model_dump_json()}\n\n"
            heartbeat = time.monotonic() + HEARTBEAT_SECONDS
        elif time.monotonic() >= heartbeat:
            yield ": heartbeat\n\n"
            heartbeat = time.monotonic() + HEARTBEAT_SECONDS
        if len(entries) < MAX_PAGE_SIZE:
            await anyio.sleep(POLL_SECONDS)


@router.get("/stream")
def stream_activity(
    request: Request,
    filters: Annotated[ActivityFilters, Depends()],
    after_id: Annotated[int, Query(ge=0, le=MAX_SQLITE_INTEGER)] = 0,
    last_event_id: Annotated[
        int | None, Header(alias="Last-Event-ID", ge=0, le=MAX_SQLITE_INTEGER)
    ] = None,
) -> StreamingResponse:
    cursor = after_id if last_event_id is None else last_event_id
    return StreamingResponse(
        _live_events(request, _filter_conditions(filters), cursor),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
