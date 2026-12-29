# SPDX-License-Identifier: AGPL-3.0-only
"""Browser commands cannot submit scans, tag IDs or verification results."""

from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select

from beepcorn.activity import PositiveId
from beepcorn.pairing import Action, Method, Pairing, Session, Start
from beepcorn.readers import readers

router = APIRouter(prefix="/api/v1/pairing")


class Choice(BaseModel):
    id: UUID
    name: str
    methods: tuple[Method, ...]


class Step(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: PositiveId


@router.get("/readers")
def choices(request: Request) -> list[Choice]:
    service: Pairing = request.app.state.pairing
    query = (
        select(readers)
        .where(readers.c.role != "playback")
        .order_by(readers.c.name, readers.c.id)
    )
    result = []
    with service.engine.connect() as db:
        for row in db.execute(query):
            port = service.ports.get(row.ha_device_id)
            result.append(
                Choice(id=row.id, name=row.name, methods=port.methods if port else ())
            )
    return result


@router.post("/sessions", status_code=201)
def start(selection: Start, request: Request) -> Session:
    return request.app.state.pairing.start(selection)


@router.get("/sessions/{key}")
def status(key: UUID, request: Request) -> Session:
    return request.app.state.pairing.status(key)


@router.post("/sessions/{key}/{action}")
def change(key: UUID, action: Action, step: Step, request: Request) -> Session:
    return request.app.state.pairing.act(key, step.version, action)
