# SPDX-License-Identifier: AGPL-3.0-only

from dataclasses import asdict
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import JSON, Column, Connection, Integer, Table, Text, and_, select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.exc import IntegrityError

from beepcorn import cards
from beepcorn.pdf_render import cut_marks_for, sheet_slots
from beepcorn.print_pdf import PrintCardReference, PrintRequest, SheetSettings
from beepcorn.sheet_geometry import Placement, SheetLayout

router = APIRouter(prefix="/api/v1/print")
preferences = Table(
    "print_preferences",
    cards.metadata,
    Column("id", Integer, primary_key=True),
    Column("sheet", JSON, nullable=False),
    Column("unit", Text, nullable=False),
)
queue = Table(
    "print_queue",
    cards.metadata,
    Column("position", Integer, primary_key=True),
    Column("card_id", Integer, nullable=False),
    Column("revision", Integer, nullable=False),
)


class Queue(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cards: Annotated[list[PrintCardReference], Field(max_length=100)]
    sheet: SheetSettings
    unit: Literal["mm", "in"]


class QueueItem(BaseModel):
    title: str
    kind: Literal["film", "series"]
    design: cards.DesignSpec
    has_artwork: bool
    printed: bool


class QueueView(Queue):
    items: list[QueueItem]


class BatchState(cards.PrintState):
    cards: Annotated[list[PrintCardReference], Field(min_length=1, max_length=100)]


def _read_queue(connection: Connection) -> QueueView:
    saved = connection.execute(select(preferences)).one_or_none()
    design = cards.designs
    query = (
        select(
            queue.c.card_id,
            queue.c.revision,
            cards.cards.c.title,
            cards.cards.c.kind,
            design.c.spec,
            cards.has_artwork,
            cards.printed,
        )
        .select_from(
            queue.join(
                design,
                and_(
                    queue.c.card_id == design.c.card_id,
                    queue.c.revision == design.c.revision,
                ),
            )
            .join(cards.cards, cards.cards.c.id == queue.c.card_id)
            .outerjoin(cards.print_states, cards.print_join)
        )
        .order_by(queue.c.position)
    )
    references = []
    items = []
    for row in connection.execute(query):
        references.append(
            PrintCardReference(card_id=row.card_id, revision=row.revision)
        )
        items.append(
            QueueItem(
                title=row.title,
                kind=row.kind,
                design=row.spec,
                has_artwork=row.has_artwork,
                printed=row.printed,
            )
        )
    return QueueView(
        cards=references,
        items=items,
        sheet=SheetSettings.model_validate(saved.sheet) if saved else SheetSettings(),
        unit=saved.unit if saved else "mm",
    )


@router.get("/queue")
def get_queue(request: Request) -> QueueView:
    with request.app.state.database.connect() as connection:
        return _read_queue(connection)


def _validated_layout(
    sheet: SheetSettings, count: int
) -> tuple[SheetLayout, list[Placement]]:
    layout = sheet.layout()
    try:
        slots = sheet_slots(layout, count, sheet.offset_x_mm, sheet.offset_y_mm)
    except ValueError:
        raise HTTPException(
            422, "The cards do not fit on the selected paper."
        ) from None
    return layout, slots


@router.put("/queue")
def save_queue(request: Request, selection: Queue) -> QueueView:
    if selection.cards:
        _validated_layout(selection.sheet, len(selection.cards))
    with request.app.state.database.begin() as connection:
        values = {
            "sheet": selection.sheet.model_dump(mode="json"),
            "unit": selection.unit,
        }
        connection.execute(
            insert(preferences)
            .values(id=1, **values)
            .on_conflict_do_update(index_elements=["id"], set_=values)
        )
        connection.execute(queue.delete())
        if selection.cards:
            try:
                connection.execute(
                    queue.insert(),
                    [
                        {"position": index, **ref.model_dump()}
                        for index, ref in enumerate(selection.cards)
                    ],
                )
            except IntegrityError:
                raise HTTPException(
                    404, "A selected card revision was not found."
                ) from None
        return _read_queue(connection)


@router.post("/printed", status_code=204)
def mark_printed(request: Request, selection: BatchState) -> Response:
    with request.app.state.database.begin() as connection:
        for card_id, revision in dict.fromkeys(
            (ref.card_id, ref.revision) for ref in selection.cards
        ):
            cards.update_print_state(connection, card_id, revision, selection.printed)
    return Response(status_code=204)


@router.post("/preview")
def preview(selection: PrintRequest) -> dict[str, object]:
    layout, slots = _validated_layout(selection.sheet, len(selection.cards))
    return {
        "width_mm": float(layout.paper.width_mm),
        "height_mm": float(layout.paper.height_mm),
        "count": layout.count,
        "rotated": layout.rotated,
        "placements": [
            {k: float(v) for k, v in asdict(slot).items()} for slot in slots
        ],
        "cut_marks": [
            [
                {k: float(v) for k, v in asdict(mark).items()}
                for mark in cut_marks_for(layout, index, slot)
            ]
            for index, slot in enumerate(slots)
        ]
        if selection.sheet.cut_marks
        else [],
    }
