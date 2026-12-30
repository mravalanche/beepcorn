# SPDX-License-Identifier: AGPL-3.0-only
"""Development-only host. Importing this package starts no services."""

from dataclasses import dataclass
from pathlib import Path
from typing import Literal


@dataclass(frozen=True, slots=True)
class RoomConfig:
    """Explicit runtime inputs. Never inherit the household data directory."""

    root: Path
    fixture: Literal["clean", "family"] = "clean"
    seed: int = 27

    def __post_init__(self) -> None:
        if (
            not self.root.is_absolute()
            or ".." in self.root.parts
            or self.root == Path("/")
        ):
            raise ValueError("Expected a dedicated absolute room directory")
        if self.fixture not in ("clean", "family"):
            raise ValueError("Unknown fixture")
        if type(self.seed) is not int or not 0 <= self.seed < 2**32:
            raise ValueError("Invalid seed")

    @property
    def data(self) -> Path:
        return self.root / "household"

    @property
    def world(self) -> Path:
        return self.root / "world"
