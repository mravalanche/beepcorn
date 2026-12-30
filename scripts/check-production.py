# SPDX-License-Identifier: AGPL-3.0-only
"""Check every built asset and wheel entry before packaging the household."""

import argparse
import zipfile
from pathlib import Path

MARKERS = (
    b"/room/api/",
    b"Virtual Living Room",
    b"room-ha-token",
    b"room-catalogue",
    b"__Host-beepcorn-room",
)


def frontend(folder: Path) -> None:
    if not (folder / "index.html").is_file():
        raise ValueError("Missing household build")
    for file in folder.rglob("*"):
        if file.is_file():
            data = file.read_bytes()
            if any(marker in data for marker in MARKERS):
                raise ValueError(f"Room content in {file}")


def wheel(path: Path) -> None:
    with zipfile.ZipFile(path) as package:
        metadata = path.name.split("-")
        info = f"{metadata[0]}-{metadata[1]}.dist-info/"
        if "beepcorn/app.py" not in package.namelist():
            raise ValueError("Missing household package")
        for entry in package.namelist():
            if not entry.startswith(("beepcorn/", info)) or "living_room" in entry:
                raise ValueError(f"Unexpected wheel entry {entry}")
            if entry.endswith(".py") and any(
                marker in package.read(entry) for marker in MARKERS
            ):
                raise ValueError(f"Development controls in {entry}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("artifacts", nargs="+", type=Path)
    for artifact in parser.parse_args().artifacts:
        if artifact.is_dir():
            frontend(artifact)
        else:
            wheel(artifact)
