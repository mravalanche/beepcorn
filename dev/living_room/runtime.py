# SPDX-License-Identifier: AGPL-3.0-only
"""Only the private gateway can reach this ASGI socket."""

import asyncio
import os
import re
from pathlib import Path
from typing import Literal

import uvicorn
from pydantic import Field
from starlette.types import Receive, Scope, Send

from dev.living_room import RoomConfig, persistence
from dev.living_room.admin import serve_admin
from dev.living_room.host import Room, create_host
from dev.living_room.vocabulary import Record

SOCKET = Path("/run/gateway/room.sock")


class Run(Record):
    fixture: Literal["clean", "family"]
    seed: int = Field(ge=0, lt=2**32)
    project: str


def prepare(root: Path, project: str, requested: str) -> Room:
    if not re.fullmatch(r"beepcornvlr[a-f0-9]{24}", project) or requested not in (
        "clean",
        "family",
    ):
        raise ValueError("Unknown room")
    folder = root / "world"
    folder.mkdir(mode=0o700, exist_ok=True)
    if folder.is_symlink() or folder.stat().st_mode & 0o077:
        raise RuntimeError("Unsafe state directory")
    dirty = folder / "running"
    saved = folder / "run.json"
    if dirty.exists() or saved.is_symlink():
        raise RuntimeError("Interrupted room or reset. Check the private volume.")
    if saved.exists():
        if saved.stat().st_size > 256:
            raise RuntimeError("Invalid run descriptor")
        previous = Run.model_validate_json(saved.read_bytes())
        config = RoomConfig(root, previous.fixture, previous.seed)
        marker = config.data / ".room-owner"
        if (
            previous.project != project
            or config.data.is_symlink()
            or marker.is_symlink()
            or marker.read_text() != project
            or not (config.data / "beepcorn.db").is_file()
        ):
            raise RuntimeError("Unexpected room identity")
    else:
        if (root / "household").exists() or any(folder.iterdir()):
            raise RuntimeError("Unrecognised existing data")
        config = RoomConfig(root, "family" if requested == "family" else "clean")
    room = Room(config, Path("/app/web/assets/fixture-posters.webp"))
    room._owner = project
    return room


def resume(room: Room) -> None:
    folder = room.config.world
    saved = folder / "run.json"
    dirty = folder / "running"
    if saved.exists():
        persistence.restore(room, room._owner)
    dirty.touch(mode=0o600, exist_ok=False)

    def checkpoint() -> None:
        persistence.save(room, room._owner)
        descriptor = Run(
            fixture=room.config.fixture, seed=room.config.seed, project=room._owner
        )
        new = folder / "run.new"
        with new.open("x") as stream:
            stream.write(descriptor.model_dump_json())
            stream.flush()
            os.fsync(stream.fileno())
        new.replace(saved)
        dirty.unlink()

    room.checkpoint = checkpoint


async def serve() -> None:
    os.umask(0o077)
    room = prepare(
        Path("/data"), os.environ["ROOM_PROJECT"], os.environ["ROOM_FIXTURE"]
    )
    host = create_host(room, static=Path("/app/dashboard"))
    resume(room)

    async def private(scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            scope = dict(scope, scheme="https")
        await host(scope, receive, send)

    SOCKET.unlink(missing_ok=True)
    config = uvicorn.Config(
        private,
        uds=str(SOCKET),
        proxy_headers=False,
        access_log=False,
        ws="none",
        timeout_graceful_shutdown=5,
        log_level="warning",
    )
    async with serve_admin(room):
        await uvicorn.Server(config).serve()


if __name__ == "__main__":
    asyncio.run(serve())
