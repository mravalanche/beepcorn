# SPDX-License-Identifier: AGPL-3.0-only

from collections.abc import Iterator
from dataclasses import dataclass
from decimal import Context, Decimal, InvalidOperation, localcontext
from typing import Literal

Measurement = Decimal | int | float | str
LengthUnit = Literal["mm", "in"]
PaperPreset = Literal["A4", "A3", "Letter", "Legal"]
PaperOrientation = Literal["auto", "portrait", "landscape"]

_MAX_LENGTH_MM = Decimal(2_000)
_GEOMETRY_CONTEXT = Context(prec=28)


def to_mm(value: Measurement, unit: LengthUnit = "mm") -> Decimal:
    """Convert a nonnegative length to exact decimal millimetres."""
    try:
        magnitude = Decimal(str(value))
    except InvalidOperation:
        raise ValueError("A numeric length is required.") from None
    if not magnitude.is_finite() or not 0 <= magnitude <= _MAX_LENGTH_MM:
        raise ValueError("Length must be between 0 and 2,000 mm.")
    match unit:
        case "mm":
            scale, precision = Decimal(1), Decimal("0.0000001")
        case "in":
            scale, precision = Decimal("25.4"), Decimal("0.000001")
        case _:
            raise ValueError("Length unit must be mm or in.")
    with localcontext(_GEOMETRY_CONTEXT):
        rounded = magnitude.quantize(precision)
        if rounded != magnitude:
            raise ValueError("Length has more decimal places than the unit supports.")
        converted = rounded * scale
        if converted > _MAX_LENGTH_MM:
            raise ValueError("Length must be between 0 and 2,000 mm.")
        return converted.normalize()


@dataclass(frozen=True, init=False, slots=True)
class Size:
    width_mm: Decimal
    height_mm: Decimal

    def __init__(
        self, width: Measurement, height: Measurement, *, unit: LengthUnit = "mm"
    ) -> None:
        width_mm, height_mm = to_mm(width, unit), to_mm(height, unit)
        if width_mm <= 0 or height_mm <= 0:
            raise ValueError("Width and height must be positive.")
        object.__setattr__(self, "width_mm", width_mm)
        object.__setattr__(self, "height_mm", height_mm)

    def rotated(self) -> "Size":
        return Size(self.height_mm, self.width_mm)


_PAPER_SIZES: dict[PaperPreset, Size] = {
    "A4": Size(210, 297),
    "A3": Size(297, 420),
    "Letter": Size("8.5", 11, unit="in"),
    "Legal": Size("8.5", 14, unit="in"),
}


@dataclass(frozen=True, slots=True)
class Placement:
    """Upper-left origin with x increasing to the right and y downward."""

    x_mm: Decimal
    y_mm: Decimal
    width_mm: Decimal
    height_mm: Decimal


@dataclass(frozen=True, slots=True)
class SheetLayout:
    paper: Size
    insert: Size
    rotated: bool
    margin_mm: Decimal
    gap_mm: Decimal
    columns: int
    rows: int

    @property
    def count(self) -> int:
        return self.columns * self.rows

    def placement(self, row: int, column: int) -> Placement:
        """Return a zero-based grid cell at the insert's actual size."""
        if not 0 <= row < self.rows or not 0 <= column < self.columns:
            raise IndexError("Placement is outside the sheet grid.")
        with localcontext(_GEOMETRY_CONTEXT):
            return Placement(
                self.margin_mm + column * (self.insert.width_mm + self.gap_mm),
                self.margin_mm + row * (self.insert.height_mm + self.gap_mm),
                self.insert.width_mm,
                self.insert.height_mm,
            )

    def placements(self) -> Iterator[Placement]:
        for row in range(self.rows):
            for column in range(self.columns):
                yield self.placement(row, column)


def _fit(span: Decimal, size: Decimal, margin: Decimal, gap: Decimal) -> int:
    usable = span - 2 * margin
    if usable < size:
        return 0
    return int((usable + gap) // (size + gap))


def layout_sheet(
    insert: Size,
    paper: PaperPreset | Size = "A4",
    *,
    margin_mm: Measurement = 5,
    gap_mm: Measurement = 2,
    orientation: PaperOrientation = "auto",
    allow_rotation: bool = True,
) -> SheetLayout:
    """Find the largest uniform grid, preferring upright inserts then portrait."""
    if orientation not in ("auto", "portrait", "landscape"):
        raise ValueError("Paper orientation must be auto, portrait or landscape.")
    try:
        sheet = paper if isinstance(paper, Size) else _PAPER_SIZES[paper]
    except KeyError:
        raise ValueError("Unknown paper preset.") from None
    portrait = sheet if sheet.width_mm <= sheet.height_mm else sheet.rotated()
    landscape = portrait.rotated()
    papers = (portrait, landscape)
    if orientation == "portrait":
        papers = (portrait,)
    elif orientation == "landscape":
        papers = (landscape,)

    margin, gap = to_mm(margin_mm), to_mm(gap_mm)
    inserts = (
        ((insert, False), (insert.rotated(), True))
        if allow_rotation
        else ((insert, False),)
    )
    layouts: list[SheetLayout] = []
    with localcontext(_GEOMETRY_CONTEXT):
        for card, rotated in inserts:
            for sheet in papers:
                columns = _fit(sheet.width_mm, card.width_mm, margin, gap)
                rows = _fit(sheet.height_mm, card.height_mm, margin, gap)
                if not columns or not rows:
                    columns = rows = 0
                layouts.append(
                    SheetLayout(sheet, card, rotated, margin, gap, columns, rows)
                )
    return max(layouts, key=lambda candidate: candidate.count)
