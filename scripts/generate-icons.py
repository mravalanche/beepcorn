# SPDX-License-Identifier: AGPL-3.0-only
"""Generate the browser icons from the application mascot."""

import json
from io import BytesIO
from pathlib import Path

from PIL import Image
from resvg_py import svg_to_bytes

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "frontend/public"
ICONS = PUBLIC / "assets/icons"


def main() -> None:
    ICONS.mkdir(parents=True, exist_ok=True)
    svg = (ROOT / "frontend/src/ui/brand-mark.svg").read_text()
    # Give the cream outline on the contactless arcs room at the top right.
    svg = svg.replace('viewBox="0 0 64 64"', 'viewBox="-1 -3 68 68"')
    # Keep the eyes and smile legible at 16px.
    small = svg.replace('stroke-width="3"', 'stroke-width="4"')
    (ICONS / "favicon.svg").write_text(small)
    favicon = render(small)
    favicon.save(PUBLIC / "favicon.ico", sizes=[(16, 16), (32, 32), (48, 48)])
    favicon.resize((32, 32), Image.Resampling.LANCZOS).save(ICONS / "favicon-32.png")

    # Keep the artwork clear of rounded home screen corners.
    mark = render(svg)
    cream = json.loads((ROOT / "design/tokens.json").read_text())["palette"]["cream"]
    for size in (180, 192, 512):
        border = size // 10
        side = size - 2 * border
        logo = mark.resize((side, side), Image.Resampling.LANCZOS)
        tile = Image.new("RGB", (size, size), cream)
        tile.paste(logo, (border, border), logo)
        name = "apple-touch-icon" if size == 180 else f"icon-{size}"
        tile.save(ICONS / f"{name}.png")


def render(svg: str) -> Image.Image:
    png = svg_to_bytes(svg_string=svg, width=1024, skip_system_fonts=True)
    with Image.open(BytesIO(png)) as image:
        return image.convert("RGBA")


if __name__ == "__main__":
    main()
