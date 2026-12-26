# SPDX-License-Identifier: AGPL-3.0-only

from decimal import Decimal, localcontext
from typing import cast

import pytest

from beepcorn.sheet_geometry import (
    LengthUnit,
    Measurement,
    PaperOrientation,
    PaperPreset,
    Placement,
    Size,
    layout_sheet,
    to_mm,
)


@pytest.mark.parametrize("paper", ["A4", "Letter"])
def test_print_preset_fits_nine_cards_without_scaling(paper: PaperPreset) -> None:
    layout = layout_sheet(Size(58, 87), paper)

    assert (layout.columns, layout.rows, layout.count) == (3, 3, 9)
    assert not layout.rotated
    assert layout.paper.width_mm < layout.paper.height_mm
    placements = list(layout.placements())
    assert placements[0] == Placement(Decimal(5), Decimal(5), Decimal(58), Decimal(87))
    assert placements[1].x_mm == Decimal(65)
    assert placements[3].y_mm == Decimal(94)
    assert placements[-1] == Placement(
        Decimal(125), Decimal(183), Decimal(58), Decimal(87)
    )
    assert all(
        entry.x_mm + entry.width_mm <= layout.paper.width_mm - layout.margin_mm
        and entry.y_mm + entry.height_mm <= layout.paper.height_mm - layout.margin_mm
        for entry in placements
    )


@pytest.mark.parametrize(
    ("paper", "expected"),
    [
        ("A3", Size(297, 420)),
        ("Letter", Size("215.9", "279.4")),
        ("Legal", Size("215.9", "355.6")),
    ],
)
def test_print_paper_preset_dimensions(paper: PaperPreset, expected: Size) -> None:
    layout = layout_sheet(Size(58, 87), paper, orientation="portrait")
    assert layout.paper == expected


def test_custom_inch_sizes_and_gap_keep_exact_coordinates() -> None:
    with localcontext() as caller_context:
        caller_context.prec = 4
        assert to_mm("0.125", "in") == Decimal("3.175")
        layout = layout_sheet(
            Size(2, 3, unit="in"),
            Size(5, 3, unit="in"),
            orientation="landscape",
            margin_mm=0,
            gap_mm=to_mm("0.125", "in"),
        )
        assert layout.paper == Size(127, "76.2")
        assert layout.count == 2
        assert layout.placement(0, 1) == Placement(
            Decimal("53.975"), Decimal(0), Decimal("50.8"), Decimal("76.2")
        )


def test_orientation_and_rotation_improve_fit_with_deterministic_ties() -> None:
    insert, paper = Size(65, 45), Size(100, 150)
    upright_portrait = layout_sheet(
        insert,
        paper,
        margin_mm=0,
        gap_mm=0,
        orientation="portrait",
        allow_rotation=False,
    )
    rotated_portrait = layout_sheet(
        insert, paper, margin_mm=0, gap_mm=0, orientation="portrait"
    )
    automatic = layout_sheet(insert, paper, margin_mm=0, gap_mm=0)

    assert upright_portrait.count == 3
    assert rotated_portrait.count == 4
    assert rotated_portrait.rotated
    assert rotated_portrait.placement(1, 1) == Placement(
        Decimal(45), Decimal(65), Decimal(45), Decimal(65)
    )
    assert automatic.count == 4
    assert automatic.paper == Size(150, 100)
    assert not automatic.rotated


def test_exact_fit_charges_gap_only_between_cards() -> None:
    insert = Size(20, 30)
    layout = layout_sheet(
        insert,
        Size(73, 70),
        margin_mm=5,
        gap_mm="1.5",
        orientation="landscape",
        allow_rotation=False,
    )
    assert (layout.columns, layout.rows) == (3, 1)
    assert layout.placement(0, 2).x_mm + insert.width_mm == Decimal(68)
    narrower = layout_sheet(
        insert,
        Size("72.9999999", 70),
        margin_mm=5,
        gap_mm="1.5",
        orientation="landscape",
        allow_rotation=False,
    )
    assert narrower.columns == 2
    with pytest.raises(IndexError, match="outside"):
        layout.placement(0, 3)


@pytest.mark.parametrize("paper, margin", [(Size(57, 86), 0), (Size(100, 100), 50)])
def test_impossible_geometry_reports_zero_capacity(paper: Size, margin: int) -> None:
    layout = layout_sheet(Size(58, 87), paper, margin_mm=margin)
    assert (layout.rows, layout.columns, layout.count) == (0, 0, 0)
    assert list(layout.placements()) == []


@pytest.mark.parametrize(
    "length",
    [-1, float("inf"), Decimal("NaN"), "not a length", "2000.01", "0.00000001"],
)
def test_invalid_length_fails(length: Measurement) -> None:
    with pytest.raises(ValueError):
        to_mm(length)


def test_invalid_dimensions_units_and_options_fail() -> None:
    with pytest.raises(ValueError, match="positive"):
        Size(0, 1)
    with pytest.raises(ValueError, match="2,000"):
        Size(100, 1, unit="in")
    with pytest.raises(ValueError, match="unit"):
        to_mm(1, cast(LengthUnit, "cm"))
    with pytest.raises(ValueError, match="orientation"):
        layout_sheet(Size(10, 20), orientation=cast(PaperOrientation, "square"))
    with pytest.raises(ValueError, match="preset"):
        layout_sheet(Size(10, 20), cast(PaperPreset, "a00"))
    with pytest.raises(ValueError, match="between"):
        layout_sheet(Size(10, 20), margin_mm=-1)
    with pytest.raises(ValueError, match="between"):
        layout_sheet(Size(10, 20), gap_mm=-1)
