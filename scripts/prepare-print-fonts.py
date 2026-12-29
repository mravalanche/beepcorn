# SPDX-License-Identifier: AGPL-3.0-only
"""Derive static print title fonts from the locked Fontsource packages."""

from pathlib import Path

from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont

ROOT = Path(__file__).resolve().parents[1]
PACKAGES = ROOT / "frontend/node_modules/@fontsource-variable"
OUTPUT = ROOT / "src/beepcorn/fonts"


def main() -> None:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    for name in ("fredoka", "dm-sans"):
        package = PACKAGES / name
        input_path = package / "files" / f"{name}-latin-wght-normal.woff2"
        with TTFont(input_path, recalcTimestamp=False) as variable:
            static = instantiateVariableFont(variable, {"wght": 700}, inplace=True)
            static.flavor = None
            static.save(OUTPUT / f"{name}.ttf")
        lines = (package / "LICENSE").read_text().splitlines()
        (OUTPUT / f"LICENSE-{name}.txt").write_text(
            "".join(line.rstrip() + "\n" for line in lines)
        )


if __name__ == "__main__":
    main()
