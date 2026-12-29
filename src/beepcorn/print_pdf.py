# SPDX-License-Identifier: AGPL-3.0-only

from decimal import Decimal
from typing import Annotated, Literal

from anyio import CapacityLimiter, WouldBlock, to_thread
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, PlainSerializer
from sqlalchemy import Connection, func, select

from beepcorn import cards
from beepcorn.pdf_render import PrintableCard, render_calibration_pdf, render_pdf
from beepcorn.sheet_geometry import (
    PaperOrientation,
    PaperPreset,
    SheetLayout,
    Size,
    layout_sheet,
)

router = APIRouter(prefix="/api/v1/print")
Id = Annotated[int, Field(strict=True, ge=1, le=cards.MAX_SQLITE_INTEGER)]
Length = Annotated[
    Decimal,
    PlainSerializer(float, return_type=float, when_used="json"),
    Field(ge=0, le=2000, decimal_places=7),
]
PositiveLength = Annotated[
    Decimal,
    PlainSerializer(float, return_type=float, when_used="json"),
    Field(gt=0, le=2000, decimal_places=7),
]
Offset = Annotated[
    Decimal,
    PlainSerializer(float, return_type=float, when_used="json"),
    Field(ge=-50, le=50, decimal_places=7),
]
_MAX_ARTWORK_TOTAL = 48 * 1024 * 1024
_exports = CapacityLimiter(1)


class CustomPaper(BaseModel):
    model_config = ConfigDict(extra="forbid")

    width_mm: PositiveLength
    height_mm: PositiveLength


class SheetSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    paper: PaperPreset | CustomPaper = "A4"
    orientation: PaperOrientation = "auto"
    insert_width_mm: PositiveLength = Decimal(58)
    insert_height_mm: PositiveLength = Decimal(87)
    margin_mm: Length = Decimal(5)
    gap_mm: Length = Decimal(2)
    allow_rotation: bool = True
    cut_marks: bool = True
    offset_x_mm: Offset = Decimal(0)
    offset_y_mm: Offset = Decimal(0)

    def layout(self) -> SheetLayout:
        paper = self.paper
        if isinstance(paper, CustomPaper):
            paper = Size(paper.width_mm, paper.height_mm)
        return layout_sheet(
            Size(self.insert_width_mm, self.insert_height_mm),
            paper,
            orientation=self.orientation,
            margin_mm=self.margin_mm,
            gap_mm=self.gap_mm,
            allow_rotation=self.allow_rotation,
        )


class PrintCardReference(BaseModel):
    model_config = ConfigDict(extra="forbid")

    card_id: Id
    revision: Id


class PrintRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cards: Annotated[list[PrintCardReference], Field(min_length=1, max_length=100)]
    sheet: SheetSettings = Field(default_factory=SheetSettings)


def _read_cards(
    connection: Connection, references: list[PrintCardReference]
) -> list[PrintableCard]:
    design = cards.designs
    card = cards.cards
    by_reference: dict[tuple[int, int], PrintableCard] = {}
    total_bytes = 0
    for reference in references:
        key = (reference.card_id, reference.revision)
        if key in by_reference:
            continue
        target = (design.c.card_id == key[0], design.c.revision == key[1])
        saved = connection.execute(
            select(
                card.c.title,
                card.c.kind,
                design.c.spec,
                func.length(design.c.artwork_png),
            )
            .join_from(design, card, card.c.id == design.c.card_id)
            .where(*target)
        ).one_or_none()
        if saved is None:
            raise HTTPException(404, "A selected card revision was not found.")
        title, kind, spec, image_bytes = saved
        total_bytes += image_bytes or 0
        if total_bytes > _MAX_ARTWORK_TOTAL:
            raise HTTPException(
                413, "Selected artwork exceeds the PDF batch size limit."
            )
        image = (
            connection.execute(select(design.c.artwork_png).where(*target)).scalar_one()
            if image_bytes
            else None
        )
        by_reference[key] = PrintableCard(
            title, kind, cards.DesignSpec.model_validate(spec), image
        )
    return [
        by_reference[(reference.card_id, reference.revision)]
        for reference in references
    ]


def _export_pdf(request: Request, selection: PrintRequest) -> bytes:
    sheet = selection.sheet
    layout = sheet.layout()
    if not layout.count:
        raise ValueError("The card does not fit on the selected paper.")
    with request.app.state.database.connect() as connection:
        snapshots = _read_cards(connection, selection.cards)
    return render_pdf(
        snapshots,
        layout,
        offset_x_mm=sheet.offset_x_mm,
        offset_y_mm=sheet.offset_y_mm,
        cut_marks=sheet.cut_marks,
    )


def _calibration_pdf(sheet: SheetSettings) -> bytes:
    return render_calibration_pdf(sheet.layout().paper)


def _pdf_response(
    content: bytes, filename: Literal["beepcorn-cards.pdf", "beepcorn-calibration.pdf"]
) -> Response:
    return Response(
        content,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/pdf", response_class=Response)
async def export_pdf(selection: PrintRequest, request: Request) -> Response:
    try:
        _exports.acquire_nowait()
    except WouldBlock:
        raise HTTPException(429, "A PDF export is already running.") from None
    try:
        content = await to_thread.run_sync(_export_pdf, request, selection)
    except ValueError:
        raise HTTPException(
            422, "The cards cannot be rendered with these sheet settings."
        ) from None
    finally:
        _exports.release()
    return _pdf_response(content, "beepcorn-cards.pdf")


@router.post("/calibration", response_class=Response)
async def calibration_pdf(sheet: SheetSettings) -> Response:
    try:
        _exports.acquire_nowait()
    except WouldBlock:
        raise HTTPException(429, "A PDF export is already running.") from None
    try:
        content = await to_thread.run_sync(_calibration_pdf, sheet)
    except ValueError:
        raise HTTPException(
            422, "The paper cannot fit the calibration marks."
        ) from None
    finally:
        _exports.release()
    return _pdf_response(content, "beepcorn-calibration.pdf")
