# SPDX-License-Identifier: AGPL-3.0-only
"""Join a committed Activity row by request and row identity, never by timestamp."""

from collections.abc import Callable
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import select

from beepcorn.activity import events
from beepcorn.readers import readers
from dev.living_room.vocabulary import Operation, Outcome

if TYPE_CHECKING:
    from dev.living_room.host import Room


class Evidence:
    def __init__(self, room: "Room"):
        self.room = room
        self.world = room.world

    def _reader(self, reader: str) -> str:
        return reader if reader in self.room.readers.slots else "app"

    def suppressed(self, device: str) -> None:
        self.world.emit(
            "app",
            self._reader(device),
            "gate",
            "ignored",
            reason="held_or_provisioning",
        )

    def begin(self, reader_id: UUID, continuation: bool) -> Callable[[], None]:
        if not self.room.app:
            raise RuntimeError("Detached")
        with self.room.app.state.database.connect() as db:
            reader = db.scalar(
                select(readers.c.ha_device_id).where(readers.c.id == str(reader_id))
            )
        return self.world.request(self._reader(reader), continuation)

    def committed(self, request_id: UUID, entry: int) -> None:
        if not self.room.app or self.world is not self.room.world:
            return
        with self.room.app.state.database.connect() as db:
            row = db.execute(
                select(
                    events.c.kind,
                    events.c.destination_id,
                    events.c.outcome,
                    events.c.details,
                ).where(events.c.request_id == str(request_id), events.c.id == entry)
            ).one_or_none()
        if row is None:
            return
        activities: dict[str, Operation] = {
            "scan": "activity_scan",
            "connection": "activity_connection",
            "playback_request": "activity_request",
            "playback_outcome": "activity_result",
        }
        outcomes: dict[str, Outcome] = {
            "success": "success",
            "failure": "failed",
            "pending": "pending",
            "ignored": "ignored",
        }
        port = self.room.registry.players.get(row.destination_id)
        self.world.emit(
            "app",
            port.television.room if port else "app",
            activities[row.kind],
            outcomes[row.outcome],
            reason=row.details.get("reason"),
        )
