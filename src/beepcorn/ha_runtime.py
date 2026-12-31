# SPDX-License-Identifier: AGPL-3.0-only
"""Bind the household adapters to one application lifespan and configuration."""

import asyncio
from dataclasses import dataclass
from random import uniform

from anyio import create_task_group
from fastapi import FastAPI
from pydantic import BaseModel
from sqlalchemy import select
from websockets.exceptions import WebSocketException

from beepcorn.ha_bus import Bus, connect_bus
from beepcorn.ha_player import Player
from beepcorn.ha_readers import Readers
from beepcorn.home_assistant import HomeAssistantAuthenticationError, HomeAssistantError
from beepcorn.plex_settings import read_stored_settings
from beepcorn.readers import (
    DestinationView,
    ReaderView,
    destinations,
    readers,
    registry_pins,
)
from beepcorn.settings import Settings, read_settings


@dataclass(frozen=True)
class Configuration:
    settings: Settings
    destinations: dict[str, DestinationView]
    readers: dict[str, ReaderView]
    plex_revision: int
    profile_id: str | None

    @classmethod
    def load(cls, app: FastAPI) -> "Configuration":
        with app.state.database.connect() as db:
            plex = read_stored_settings(db)
            return cls(
                read_settings(db, app.state.settings_overrides),
                {
                    row["id"]: DestinationView.model_validate(row)
                    for row in db.execute(select(destinations)).mappings()
                },
                {
                    row["id"]: ReaderView.model_validate(row)
                    for row in db.execute(select(readers)).mappings()
                },
                plex.revision,
                plex.selection.account_profile_id if plex.selection else None,
            )


class Readiness(BaseModel):
    connected: bool
    destinations: dict[str, list[str]]
    readers: dict[str, list[str]]


def verify_mapping(app: FastAPI, bus: Bus, config: DestinationView) -> bool:
    """Pin registry identities on first complete discovery after an explicit save."""
    roles = (
        config.tv_entity_id,
        config.input_entity_id,
        config.player_entity_id,
        config.remote_entity_id,
        config.plex_entity_id,
        config.scan_entity_id,
    )
    if not config.plex_entity_id:
        return False
    identities = {}
    for name in roles:
        if not name:
            continue
        entry = bus.registry.get(name, {})
        if (
            not entry.get("unique_id")
            or not entry.get("platform")
            or entry.get("disabled_by")
        ):
            return False
        identities[name] = [
            entry.get(field)
            for field in ("platform", "unique_id", "device_id", "config_entry_id")
        ]
    key = str(config.id)
    with app.state.database.begin() as db:
        row = (
            db.execute(select(destinations).where(destinations.c.id == key))
            .mappings()
            .one_or_none()
        )
        if not row or DestinationView.model_validate(row) != config:
            return False
        pinned = db.scalar(
            select(registry_pins.c.identities).where(
                registry_pins.c.destination_id == key
            )
        )
        if pinned is not None:
            return identities == pinned
        db.execute(
            registry_pins.insert().values(destination_id=key, identities=identities)
        )
    return True


class Household:
    def __init__(self, app: FastAPI):
        self.app = app
        self.config = Configuration.load(app)
        self.reload = asyncio.Event()
        self.bus: Bus | None = None
        self.readers: Readers | None = None
        self.players: dict[str, Player] = {}
        self.problem = "Save a Home Assistant URL and token."

    def reconfigure(self, *, remap: bool = False) -> None:
        config = Configuration.load(self.app)
        if remap or config != self.config:
            self.config = config
            if self.bus:
                self.bus.invalidate()
            self.reload.set()

    def readiness(self) -> Readiness:
        config = self.config
        connected = bool(self.bus and self.bus.connected)

        def reader_reasons(reader: ReaderView) -> list[str]:
            if not connected:
                return [self.problem]
            if not self.readers:
                return [
                    "Home Assistant denied tag_scanned access. Web playback remains available with a verified profile."
                ]
            reasons = self.readers.reasons(reader)
            if reader.destination_id and reader.plex_profile_id != config.profile_id:
                reasons.append(
                    "Use the numeric profile ID of the signed-in Plex account."
                )
            return reasons

        return Readiness(
            connected=connected,
            destinations={
                key: (
                    self.players[key].reasons()
                    if key in self.players
                    else [
                        "Check all entity IDs and the Plex client. If hardware changed, verify the replacement and save this destination again."
                    ]
                )
                if connected
                else [self.problem]
                for key in config.destinations
            },
            readers={
                key: reader_reasons(reader) for key, reader in config.readers.items()
            },
        )

    async def run(self) -> None:
        delay = 0.5
        while True:
            self.reload.clear()
            config = self.config
            settings = config.settings
            if (
                not settings.home_assistant_url
                or not settings.home_assistant_token
                or not (config.readers or config.destinations)
            ):
                self.problem = (
                    "Save Home Assistant credentials and a destination or reader."
                )
                await self.reload.wait()
                continue
            self.problem = "Connecting to Home Assistant."
            try:
                client = self.app.state.ha_client(settings)

                def current(config: Configuration = config) -> bool:
                    return self.config is config and config == Configuration.load(
                        self.app
                    )

                async with connect_bus(client, current) as bus:
                    if current():
                        delay = 0.5
                        await self.serve(bus, config)
            except HomeAssistantAuthenticationError:
                self.problem = (
                    "Home Assistant rejected the token. Update it in Settings."
                )
                await self.reload.wait()
                continue
            except (HomeAssistantError, WebSocketException, OSError, ExceptionGroup):
                self.problem = (
                    "Check Home Assistant connectivity, registry and event permissions."
                )
            if not self.reload.is_set():
                try:
                    await asyncio.wait_for(
                        self.reload.wait(), uniform(delay / 2, delay)
                    )
                except TimeoutError:
                    delay = min(30, delay * 2)

    async def serve(self, bus: Bus, config: Configuration) -> None:
        pipeline = self.app.state.playback
        self.bus = bus
        try:
            if bus.tags_available:
                self.readers = Readers(bus, self.app)
                bus.tag = self.readers.tag
                pipeline.feedback = self.readers.feedback
            for key, destination in config.destinations.items():
                if verify_mapping(self.app, bus, destination):
                    self.players[key] = Player(bus, destination, self.app)

            def changed(keys: set[str]) -> None:
                for player in self.players.values():
                    player.changed(keys)
                if self.readers:
                    self.readers.changed(keys)

            bus.changed = changed
            async with create_task_group() as group:

                async def receive() -> None:
                    try:
                        await bus.receive()
                    finally:
                        group.cancel_scope.cancel()

                group.start_soon(receive)
                if self.readers:
                    group.start_soon(self.readers.run)
                for player in self.players.values():
                    group.start_soon(player.monitor)
                await self.reload.wait()
                group.cancel_scope.cancel()
        finally:
            bus.invalidate()
            self.bus = None
            pipeline.feedback = None
            for player in self.players.values():
                player.close()
            self.players.clear()
            if self.readers:
                self.readers.close()
                self.readers = None
            self.app.state.pairing_ports.clear()
