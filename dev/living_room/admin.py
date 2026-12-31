# SPDX-License-Identifier: AGPL-3.0-only
"""Private command socket, never shared with the HTTPS gateway."""

import argparse
import asyncio
import os
import socket
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import TYPE_CHECKING

from beepcorn.auth import issue_bootstrap_secret

if TYPE_CHECKING:
    from dev.living_room.host import Room

SOCKET = Path("/run/room-admin/control.sock")


@asynccontextmanager
async def serve_admin(room: "Room", path: Path = SOCKET) -> AsyncIterator[None]:
    async def serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            async with asyncio.timeout(35):
                command = await reader.readline()
                result = None
                if room.app and room.ready:
                    if command == b"access\n":
                        result = room.access.issue()
                    elif command == b"status\n":
                        result = (
                            f"{room.config.fixture} @ {room.world.clock.now_ms} ms"
                            f" | HA {'ready' if room.bus.ready else 'disconnected' if room.registry.enabled else 'unconfigured'}"
                            f" | Plex {'online' if room.plex.online else 'offline'}"
                        )
                    elif (
                        command == b"login\n"
                        and room.household
                        and room.household.password
                    ):
                        result = room.household.password.get_secret_value()
                    elif command == b"restart-app\n":
                        await room.restart_app()
                        result = "Restarted"
                    elif command in (b"reset-clean\n", b"reset-family\n"):
                        await room.reset(
                            "clean" if command == b"reset-clean\n" else "family"
                        )
                        result = "Reset"
                    elif command == b"bootstrap\n":
                        result = issue_bootstrap_secret(room.app.state.database)
                writer.write(((result or "") + "\n").encode("ascii"))
                await writer.drain()
        except (OSError, ValueError, RuntimeError):
            pass
        finally:
            writer.close()
            await writer.wait_closed()

    if path.parent.stat().st_mode & 0o077 or path.parent.stat().st_uid != os.getuid():
        raise PermissionError("Expected a private command directory")
    async with await asyncio.start_unix_server(serve, path=path, limit=128):
        path.chmod(0o600)
        try:
            yield
        finally:
            path.unlink(missing_ok=True)


def command(name: str, path: Path = SOCKET) -> str:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(40)
        client.connect(str(path))
        client.sendall((name + "\n").encode("ascii"))
        with client.makefile("r", encoding="ascii") as source:
            return source.readline(256).strip()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "action",
        choices=(
            "access",
            "bootstrap",
            "restart-app",
            "reset-clean",
            "reset-family",
            "status",
            "login",
        ),
    )
    args = parser.parse_args()
    try:
        response = command(args.action)
    except OSError:
        parser.error("Room is unavailable")
    if not response:
        parser.error("Room is unavailable or already claimed")
    print(response)


if __name__ == "__main__":
    main()
