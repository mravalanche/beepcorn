# SPDX-License-Identifier: AGPL-3.0-only
"""Only the private gateway can reach this ASGI socket."""

import asyncio
import os
from pathlib import Path

import uvicorn
from starlette.types import Receive, Scope, Send

from dev.living_room import RoomConfig
from dev.living_room.admin import serve_admin
from dev.living_room.host import Room, create_host

SOCKET = Path("/run/gateway/room.sock")


async def serve() -> None:
    os.umask(0o077)
    room = Room(RoomConfig(Path("/data")), Path("/app/web/assets/fixture-posters.webp"))
    host = create_host(room, static=Path("/app/dashboard"))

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
