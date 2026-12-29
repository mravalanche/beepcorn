# SPDX-License-Identifier: AGPL-3.0-only

from decimal import Decimal
from io import BytesIO

import pytest
from PIL import Image
from pypdf import PageObject, PdfReader

from beepcorn.cards import DesignSpec
from beepcorn.pdf_render import PrintableCard, render_calibration_pdf, render_pdf
from beepcorn.sheet_geometry import Size, layout_sheet

PT = 72 / 25.4
CARD = PrintableCard("Winter", "film", DesignSpec(), None)


def operands(page: PageObject, operator: bytes) -> list[list[float]]:
    stream = page.get_contents()
    assert stream is not None
    return [
        [float(n) for n in args] for args, op in stream.operations if op == operator
    ]


@pytest.mark.parametrize("paper", ["A4", "Letter"])
def test_actual_size_grid_and_marks(paper: str) -> None:
    layout = layout_sheet(Size(58, 87), "Letter" if paper == "Letter" else "A4")
    pdf = PdfReader(BytesIO(render_pdf([CARD] * 10, layout)))
    assert len(pdf.pages) == 2
    for page, count in zip(pdf.pages, [9, 1], strict=True):
        assert float(page.mediabox.width) == pytest.approx(
            float(layout.paper.width_mm) * PT
        )
        assert float(page.mediabox.height) == pytest.approx(
            float(layout.paper.height_mm) * PT
        )
        transforms = operands(page, b"cm")[1:]
        assert len(transforms) == count
        for i, transform in enumerate(transforms):
            assert transform == pytest.approx(
                [
                    1,
                    0,
                    0,
                    1,
                    (5 + i % 3 * 60) * PT,
                    (float(layout.paper.height_mm) - 92 - i // 3 * 89) * PT,
                ]
            )
        assert operands(page, b"re")[0] == pytest.approx([0, 0, 58 * PT, 87 * PT])
        assert len(operands(page, b"l")) == count * 8
        assert operands(page, b"m")[0] == pytest.approx(
            [4.5 * PT, (float(layout.paper.height_mm) - 5) * PT]
        )
        assert operands(page, b"l")[0] == pytest.approx(
            [2 * PT, (float(layout.paper.height_mm) - 5) * PT]
        )


def test_rotated_offset_no_marks_and_clipping_refused() -> None:
    layout = layout_sheet(Size(58, 87), orientation="landscape")
    page = PdfReader(
        BytesIO(
            render_pdf(
                [CARD],
                layout,
                offset_x_mm=Decimal(2),
                offset_y_mm=Decimal(-3),
                cut_marks=False,
            )
        )
    ).pages[0]
    assert operands(page, b"cm")[1] == pytest.approx([0, 1, -1, 0, 94 * PT, 150 * PT])
    assert not operands(page, b"l")
    with pytest.raises(ValueError, match="outside"):
        render_pdf([CARD], layout, offset_y_mm=Decimal("-5.001"))


def test_calibration_rulers() -> None:
    page = PdfReader(BytesIO(render_calibration_pdf(Size(210, 297)))).pages[0]
    assert operands(page, b"m")[0] == pytest.approx([10 * PT, 282 * PT])
    assert operands(page, b"l")[0] == pytest.approx([110 * PT, 282 * PT])
    assert operands(page, b"l")[1] == pytest.approx([10 * PT, 182 * PT])


def test_templates_artwork_crop_and_fonts() -> None:
    image = BytesIO()
    Image.new("RGB", (32, 32), "red").save(image, "PNG")
    cards = [
        PrintableCard(title, "series", design, image.getvalue())
        for title, design in [
            ("Winter", DesignSpec(crop="fit")),
            ("Summer", DesignSpec(template="framed", font="dm-sans")),
            ("Autumn", DesignSpec(template="branded")),
        ]
    ]
    page = PdfReader(BytesIO(render_pdf(cards, layout_sheet(Size(58, 87))))).pages[0]
    text = page.extract_text()
    assert text.split() == ["Winter", "Summer", "Autumn", "Series"]
    assert len(page.images) == 2  # shared artwork and brand mark
    resources = page["/Resources"]
    assert isinstance(resources, dict) and len(resources["/Font"]) == 3
    scales = [matrix[0] for matrix in operands(page, b"cm") if matrix[0] > 1]
    assert scales == pytest.approx(
        [58 * PT, (87 - 13 - 2.4) * PT, (87 - 16) * PT, 8.8 * PT], abs=0.001
    )
