# SPDX-License-Identifier: AGPL-3.0-only
"""Reject a partial Release Please update before building anything."""

import json
import re
import sys
import tomllib
from pathlib import Path


def check(root: Path, tag: str | None = None) -> str:
    def read(name: str) -> str:
        return (root / name).read_text()

    version = tomllib.loads(read("pyproject.toml"))["project"]["version"]
    if not re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", version):
        raise ValueError("Invalid release version")
    if tag is not None and tag != f"v{version}":
        raise ValueError("Tag differs from package version")
    lock = json.loads(read("frontend/package-lock.json"))
    (project,) = (
        p for p in tomllib.loads(read("uv.lock"))["package"] if p["name"] == "beepcorn"
    )
    versions = {
        "uv.lock": project["version"],
        "frontend/package.json": json.loads(read("frontend/package.json"))["version"],
        "frontend/package-lock.json": lock["version"],
        "npm root package": lock["packages"][""]["version"],
        "release manifest": json.loads(read(".release-please-manifest.json"))["."],
    }
    for name, value in versions.items():
        if value != version:
            raise ValueError(f"{name} differs from {version}")
    if re.findall(r"^ARG BEEPCORN_VERSION=(.*)$", read("Dockerfile"), re.MULTILINE) != [
        f'"{version}"'
    ]:
        raise ValueError("Docker version mismatch")
    return version


if __name__ == "__main__":
    print(check(Path.cwd(), *sys.argv[1:]))
