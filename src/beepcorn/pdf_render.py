# SPDX-License-Identifier: AGPL-3.0-only

from collections.abc import Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
from io import BytesIO
from itertools import islice
from pathlib import Path
from threading import Lock
from typing import Literal

from PIL import Image
from reportlab.lib.colors import HexColor, white
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

from beepcorn.artwork import MAX_IMAGE_PIXELS, MAX_IMAGE_SIDE
from beepcorn.cards import DesignSpec
from beepcorn.sheet_geometry import Placement, SheetLayout, Size

PDF_RENDER_VERSION = 1
_ASSETS = Path(__file__).with_name("fonts")
_FONTS = {"fredoka": "BeepcornFredoka", "dm-sans": "BeepcornDMSans"}
_FONT_LOCK = Lock()
_INK = HexColor("#241F33")
_MUTED = HexColor("#62596C")
_BORDER = HexColor("#897D8A")
_PAPER = HexColor("#FFF9EF")
_MARK_LENGTH_MM = Decimal(3)
_MARK_GAP_MM = Decimal("0.5")


@dataclass(frozen=True, slots=True)
class PrintableCard:
    title: str
    kind: Literal["film", "series"]
    design: DesignSpec
    artwork: bytes | None


def _points(mm: Decimal | float) -> float:
    return float(mm) * 72 / 25.4


def _canvas(output: BytesIO, paper: Size, title: str) -> Canvas:
    canvas = Canvas(
        output,
        pagesize=(_points(paper.width_mm), _points(paper.height_mm)),
        invariant=True,
    )
    canvas.setTitle(title)
    canvas.setSubject(f"Beepcorn print layout v{PDF_RENDER_VERSION}")
    canvas.setViewerPreference("PrintScaling", "None")
    return canvas


def _font(style: str) -> TTFont:
    name = _FONTS[style]
    with _FONT_LOCK:
        if name not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont(name, str(_ASSETS / f"{style}.ttf")))
        font = pdfmetrics.getFont(name)
        if not isinstance(font, TTFont):
            raise TypeError("Expected an embedded TrueType font.")
        return font


def _title_lines(title: str, font: TTFont, size: float, width: float) -> list[str]:
    # ReportLab substitutes invisible glyphs for missing characters in a TTF.
    glyphs = font.face.charToGlyph
    text = "".join(
        char if glyphs.get(ord(char)) else "?" for char in " ".join(title.split())
    )
    ellipsis = "…" if glyphs.get(ord("…")) else "..."
    name = font.fontName

    def fits(line: str) -> bool:
        return pdfmetrics.stringWidth(line, name, size) <= width

    if not text:
        return []
    if fits(text):
        return [text]
    first = ""
    for char in text:
        if not fits(first + char):
            break
        first += char
    if not first:
        return [ellipsis] if fits(ellipsis) else []
    if " " in first:
        first = first.rsplit(" ", 1)[0]
    remainder = text[len(first) :].lstrip()
    if not fits(remainder):
        tail = ""
        for char in remainder:
            if not fits(tail + char + ellipsis):
                break
            tail += char
        remainder = tail.rstrip() + ellipsis
    return [first, remainder] if fits(remainder) else [first]


def _artwork(
    canvas: Canvas,
    artwork: bytes | None,
    crop: str,
    x: float,
    y: float,
    width: float,
    height: float,
) -> None:
    canvas.setFillColor(_PAPER)
    canvas.rect(x, y, width, height, stroke=0, fill=1)
    if artwork is None:
        return

    with Image.open(BytesIO(artwork), formats=("PNG",)) as image:
        original_width, original_height = image.size
        if (
            max(image.size) > MAX_IMAGE_SIDE
            or original_width * original_height > MAX_IMAGE_PIXELS
        ):
            raise ValueError("Stored artwork exceeds the decoded size limit.")
        # Bound embedded image data at print resolution without changing the layout.
        image.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
        scales = (width / image.width, height / image.height)
        scale = max(scales) if crop == "fill" else min(scales)
        scaled_width, scaled_height = image.width * scale, image.height * scale

        canvas.saveState()
        clip = canvas.beginPath()
        clip.rect(x, y, width, height)
        canvas.clipPath(clip, stroke=0)
        canvas.drawImage(
            ImageReader(image),
            x + (width - scaled_width) / 2,
            y + (height - scaled_height) / 2,
            scaled_width,
            scaled_height,
            mask="auto",
        )
        canvas.restoreState()


def _draw_card(
    canvas: Canvas, card: PrintableCard, width: float, height: float
) -> None:
    if card.design.template_version != PDF_RENDER_VERSION:
        raise ValueError("Unsupported card template version.")

    inset = min(_points(2.4), width / 10, height / 10)
    framed = card.design.template == "framed"
    branded = card.design.template == "branded"
    frame = inset if framed else 0.0
    footer = min(_points(16 if branded else 13), height / 3)
    title_size = min(12, width / 13, (footer - inset) / (3 if branded else 2.25))
    art_bottom = (
        0.0
        if card.design.template == "borderless" and card.design.crop == "fill"
        else footer
    )
    canvas.setFillColor(white)
    canvas.rect(0, 0, width, height, stroke=0, fill=1)
    _artwork(
        canvas,
        card.artwork,
        card.design.crop,
        frame,
        art_bottom,
        width - 2 * frame,
        height - art_bottom - frame,
    )

    canvas.setFillColor(white)
    canvas.rect(0, 0, width, footer, stroke=0, fill=1)
    title_x = inset
    if branded:
        mark_size = min(_points(8.8), width / 6, footer - inset)
        canvas.drawImage(
            ImageReader(str(_ASSETS / "brand-mark.png")),
            inset,
            (footer - mark_size) / 2,
            mark_size,
            mark_size,
            mask="auto",
        )
        title_x += mark_size + inset
    font = _font(card.design.font)
    canvas.setFont(font.fontName, title_size)
    canvas.setFillColor(_INK)
    for index, line in enumerate(
        _title_lines(card.title, font, title_size, width - title_x - inset)
    ):
        canvas.drawString(
            title_x, footer - inset - title_size * (0.7 + index * 1.2), line
        )
    if branded:
        canvas.setFillColor(_MUTED)
        canvas.setFont("Helvetica", min(8, title_size * 0.75))
        canvas.drawString(
            title_x, inset / 2, "Film" if card.kind == "film" else "Series"
        )
    if framed:
        canvas.setStrokeColor(_BORDER)
        canvas.setLineWidth(0.4)
        canvas.rect(frame, art_bottom, width - 2 * frame, height - art_bottom - frame)


def _draw_placement(
    canvas: Canvas,
    card: PrintableCard,
    placement: Placement,
    layout: SheetLayout,
) -> None:
    width, height = _points(placement.width_mm), _points(placement.height_mm)
    canvas.saveState()
    canvas.translate(
        _points(placement.x_mm),
        _points(layout.paper.height_mm - placement.y_mm - placement.height_mm),
    )
    if layout.rotated:
        canvas.translate(width, 0)
        canvas.rotate(90)
        width, height = height, width
    _draw_card(canvas, card, width, height)
    canvas.restoreState()


@dataclass(frozen=True, slots=True)
class CutMark:
    x1: Decimal
    y1: Decimal
    x2: Decimal
    y2: Decimal


def cut_marks_for(layout: SheetLayout, index: int, item: Placement) -> list[CutMark]:
    marks: list[CutMark] = []
    half_gap = layout.gap_mm / 2
    paper_width, paper_height = layout.paper.width_mm, layout.paper.height_mm

    def mark(x: Decimal, y: Decimal, dx: int, dy: int, available_mm: Decimal) -> None:
        length = min(_MARK_LENGTH_MM, available_mm)
        if length <= 0:
            return
        start = min(_MARK_GAP_MM, length / 2)
        marks.append(
            CutMark(x + dx * start, y + dy * start, x + dx * length, y + dy * length)
        )

    row, column = divmod(index, layout.columns)
    left, top = item.x_mm, item.y_mm
    right, bottom = left + item.width_mm, top + item.height_mm
    for x, dx, clearance in (
        (left, -1, half_gap if column else left),
        (
            right,
            1,
            half_gap if column < layout.columns - 1 else paper_width - right,
        ),
    ):
        mark(x, top, dx, 0, clearance)
        mark(x, bottom, dx, 0, clearance)
    for y, dy, clearance in (
        (top, -1, half_gap if row else top),
        (bottom, 1, half_gap if row < layout.rows - 1 else paper_height - bottom),
    ):
        mark(left, y, 0, dy, clearance)
        mark(right, y, 0, dy, clearance)
    return marks


def sheet_slots(
    layout: SheetLayout, card_count: int, offset_x_mm: Decimal, offset_y_mm: Decimal
) -> list[Placement]:
    """Only materialise occupied slots, even for tiny inserts on large sheets."""
    if layout.count <= 0:
        raise ValueError("Cards do not fit on the selected paper.")
    if not offset_x_mm.is_finite() or not offset_y_mm.is_finite():
        raise ValueError("Calibration offsets must be finite.")

    placements = [
        replace(item, x_mm=item.x_mm + offset_x_mm, y_mm=item.y_mm + offset_y_mm)
        for item in islice(layout.placements(), card_count)
    ]
    if any(
        item.x_mm < 0
        or item.y_mm < 0
        or item.x_mm + item.width_mm > layout.paper.width_mm
        or item.y_mm + item.height_mm > layout.paper.height_mm
        for item in placements
    ):
        raise ValueError("Calibration places a card outside the sheet.")

    return placements


def render_pdf(
    cards: Sequence[PrintableCard],
    layout: SheetLayout,
    *,
    offset_x_mm: Decimal = Decimal(0),
    offset_y_mm: Decimal = Decimal(0),
    cut_marks: bool = True,
) -> bytes:
    """Render frozen revisions in row order. Positive offsets move right and down."""
    if not cards:
        raise ValueError("Choose at least one card to print.")
    placements = sheet_slots(layout, len(cards), offset_x_mm, offset_y_mm)
    with BytesIO() as output:
        canvas = _canvas(output, layout.paper, "Beepcorn card sheets")
        for start in range(0, len(cards), len(placements)):
            page_cards = cards[start : start + len(placements)]
            for card, placement in zip(page_cards, placements, strict=False):
                _draw_placement(canvas, card, placement, layout)
            if cut_marks:
                canvas.setStrokeColor(_INK)
                canvas.setLineWidth(0.25)
                for index, placement in enumerate(placements[: len(page_cards)]):
                    for mark in cut_marks_for(layout, index, placement):
                        canvas.line(
                            _points(mark.x1),
                            _points(layout.paper.height_mm - mark.y1),
                            _points(mark.x2),
                            _points(layout.paper.height_mm - mark.y2),
                        )
            canvas.showPage()
        canvas.save()
        return output.getvalue()


def render_calibration_pdf(paper: Size) -> bytes:
    """Produce horizontal and vertical 100 mm reference rulers."""
    if min(paper.width_mm, paper.height_mm) < 120:
        raise ValueError("Calibration requires paper at least 120 mm wide and tall.")
    with BytesIO() as output:
        canvas = _canvas(output, paper, "Beepcorn print calibration")
        x, y = _points(10), _points(paper.height_mm - 15)
        ruler = _points(100)
        tick = _points(2)
        canvas.setStrokeColor(_INK)
        canvas.setFillColor(_INK)
        canvas.setLineWidth(0.5)
        canvas.line(x, y, x + ruler, y)
        canvas.line(x, y, x, y - ruler)
        for mm in range(0, 101, 10):
            step = _points(mm)
            canvas.line(x + step, y, x + step, y - tick)
            canvas.line(x, y - step, x + tick, y - step)
        canvas.setFont("Helvetica", 10)
        canvas.drawString(x, y + _points(5), "Print at actual size (100%)")
        canvas.setFont("Helvetica", 8)
        canvas.drawCentredString(x + ruler / 2, y + _points(1.5), "100 mm")
        canvas.drawString(x + _points(3), y - ruler / 2, "100 mm")
        canvas.showPage()
        canvas.save()
        return output.getvalue()
