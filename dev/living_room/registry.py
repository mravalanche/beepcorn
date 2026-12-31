# SPDX-License-Identifier: AGPL-3.0-only
"""Publish device ports as one immutable snapshot after committed configuration changes."""

import asyncio
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING
from uuid import UUID

from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from beepcorn.playback_settings import Preferences
from beepcorn.plex_settings import StoredPlexSettings, read_stored_settings
from beepcorn.readers import DestinationView, ReaderView, destinations, readers
from beepcorn.settings import Settings, read_settings
from dev.living_room.destination import Destination
from dev.living_room.ha_bus import HABus
from dev.living_room.ha_peer import HA_TOKEN, HA_URL, PRESENCE, ROOMS
from dev.living_room.library import PROFILES, SERVER
from dev.living_room.player import Client
from dev.living_room.plex_transport import ACCOUNT_TOKEN, RESTRICTED_TOKEN
from dev.living_room.readers import Capabilities
from dev.living_room.television import Television
from dev.living_room.writer import Writer

if TYPE_CHECKING:
    from dev.living_room.host import Room


class _View[T](Mapping[str, T]):
    """Keep the mapping object passed into create_app stable for its lifetime."""

    def __init__(self, snapshot: Callable[[], Mapping[str, T]]):
        self._snapshot = snapshot

    def __getitem__(self, key: str) -> T:
        return self._snapshot()[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self._snapshot())

    def __len__(self) -> int:
        return len(self._snapshot())


@dataclass(frozen=True, slots=True)
class _Reader:
    id: UUID
    device: str
    role: str
    key: str | None
    profile: str | None
    capabilities: Capabilities
    epoch: int


@dataclass(frozen=True, slots=True)
class _Route:
    alias: str
    account: str
    revision: int
    libraries: tuple[str, ...]
    readers: frozenset[_Reader]
    preferences: Preferences
    epoch: int


@dataclass(frozen=True, slots=True)
class _Config:
    enabled: bool
    readers: Mapping[str, _Reader]
    routes: Mapping[str, _Route]


@dataclass(frozen=True, slots=True)
class _Snapshot:
    app: FastAPI | None
    config: _Config
    writers: Mapping[str, Writer]
    players: Mapping[str, Destination]


_EMPTY = _Config(False, MappingProxyType({}), MappingProxyType({}))


def _profiles(saved: StoredPlexSettings) -> frozenset[str]:
    selected = saved.selection
    if (
        not selected
        or not saved.token
        or selected.server_id != SERVER.id
        or selected.server_url not in SERVER.https_origins
        or len(selected.library_ids) != len(set(selected.library_ids))
    ):
        return frozenset()
    credential = saved.token.get_secret_value()
    account = selected.account_profile_id
    if (
        credential == RESTRICTED_TOKEN
        and account == PROFILES["restricted"].id
        and selected.library_ids == ["2"]
    ):
        return frozenset((account,))
    if (
        credential == ACCOUNT_TOKEN
        and account == PROFILES["account"].id
        and set(selected.library_ids) <= {"1", "2"}
    ):
        return frozenset(profile.id for profile in PROFILES.values())
    return frozenset()


def _room(destination: DestinationView) -> str | None:
    for alias, entities in ROOMS.items():
        if (
            destination.tv_entity_id == entities.tv_entity_id
            and destination.input_entity_id == entities.input_entity_id
            and destination.input_source == entities.input_source
            and destination.player_entity_id == entities.player_entity_id
        ):
            return alias
    return None


class Registry:
    def __init__(
        self,
        room: "Room",
        bus: HABus,
        televisions: dict[str, Television],
        clients: dict[str, Client],
    ):
        self.room = room
        self.bus = bus
        self.televisions = televisions
        self.clients = clients
        self._retiring: set[asyncio.Task[None]] = set()
        self._snapshot = _Snapshot(
            None, _EMPTY, MappingProxyType({}), MappingProxyType({})
        )
        self.writers = _View(lambda: self._snapshot.writers)
        self.players = _View(lambda: self._snapshot.players)

    @property
    def enabled(self) -> bool:
        """The host can start a bus only after both fixture settings are saved."""
        return self._snapshot.config.enabled

    def _read(self, app: FastAPI) -> _Config:
        # Read one transaction, restricted to the small fixture registry. This
        # also runs in worker threads immediately before pairing operations.
        try:
            with app.state.database.connect() as db:
                ha = read_settings(db, Settings())
                if (
                    str(ha.home_assistant_url) != HA_URL + "/"
                    or not ha.home_assistant_token
                    or ha.home_assistant_token.get_secret_value() != HA_TOKEN
                ):
                    return _EMPTY
                if not self.bus.ready:
                    return _Config(True, _EMPTY.readers, _EMPTY.routes)
                epoch = self.bus.peer.epoch
                devices = {}
                for row in db.execute(
                    select(readers).where(readers.c.ha_device_id.in_(tuple(PRESENCE)))
                ).mappings():
                    reader = ReaderView.model_validate(row)
                    device = reader.ha_device_id
                    slot = self.room.readers.slots[device]
                    if not slot.connected or self.bus.states.get(
                        PRESENCE[device]
                    ) not in ("on", "off"):
                        continue
                    devices[device] = _Reader(
                        reader.id,
                        device,
                        reader.role,
                        str(reader.destination_id) if reader.destination_id else None,
                        reader.plex_profile_id,
                        slot.capabilities,
                        epoch,
                    )
                routes = {}
                saved = read_stored_settings(db)
                profiles = _profiles(saved)
                if saved.selection and profiles:
                    players = tuple(room.player_entity_id for room in ROOMS.values())
                    for row in db.execute(
                        select(destinations).where(
                            destinations.c.player_entity_id.in_(players)
                        )
                    ).mappings():
                        destination = DestinationView.model_validate(row)
                        alias = _room(destination)
                        if not alias or not self.televisions[alias].available:
                            continue
                        key = str(destination.id)
                        allowed = frozenset(
                            reader
                            for reader in devices.values()
                            if reader.key == key
                            and reader.role in ("playback", "both")
                            and reader.profile in profiles
                            and reader.capabilities.read
                            and reader.capabilities.removal
                        )
                        routes[key] = _Route(
                            alias,
                            saved.selection.account_profile_id,
                            saved.revision,
                            tuple(saved.selection.library_ids),
                            allowed,
                            app.state.playback.preferences,
                            epoch,
                        )
                return _Config(
                    True, MappingProxyType(devices), MappingProxyType(routes)
                )
        except (ValueError, SQLAlchemyError):
            # A malformed selection or unreadable database cannot confer a capability.
            return _EMPTY

    def by_room(self, alias: str) -> Destination | None:
        snapshot = self._snapshot
        return next(
            (
                snapshot.players[key]
                for key, route in snapshot.config.routes.items()
                if route.alias == alias
            ),
            None,
        )

    def permits(self, reader_id: str, key: str) -> bool:
        port = self._snapshot.players.get(key)
        if not port or not port.current():
            return False
        return any(
            str(reader.id) == reader_id
            for reader in self._snapshot.config.routes[key].readers
        )

    def _writer(self, app: FastAPI, reader: _Reader) -> Writer:
        def current() -> bool:
            return (
                self._snapshot.writers.get(reader.device) is writer
                and self._read(app).readers.get(reader.device) == reader
            )

        writer = Writer(
            self.room.readers,
            reader.device,
            reader.id,
            app.state.pairing,
            available=current,
        )
        return writer

    def _destination(self, app: FastAPI, key: str, route: _Route) -> Destination:
        def current() -> bool:
            return (
                self._snapshot.players.get(key) is destination
                and self._read(app).routes.get(key) == route
            )

        destination = Destination(
            app.state.database,
            key,
            self.televisions[route.alias],
            self.room.sessions,
            self.room.plex,
            self.clients[route.alias],
            current=current,
            on_loss=lambda: app.state.playback.destination_lost(key),
            reader_allowed=self.permits,
        )
        return destination

    def reconcile(self, app: FastAPI) -> None:
        previous = self._snapshot
        if previous.app is not None and previous.app is not app:
            self.close()
            previous = self._snapshot
        config = self._read(app)
        writers = {}
        players = {}
        for device, reader in config.readers.items():
            if (
                reader.role not in ("programming", "both")
                or not reader.capabilities.methods
            ):
                continue
            old = previous.writers.get(device)
            writers[device] = (
                old
                if old
                and not old.retired
                and previous.config.readers.get(device) == reader
                else self._writer(app, reader)
            )
        for key, route in config.routes.items():
            players[key] = (
                previous.players[key]
                if previous.config.routes.get(key) == route
                else self._destination(app, key, route)
            )
        self._publish(
            _Snapshot(app, config, MappingProxyType(writers), MappingProxyType(players))
        )

    def _publish(self, current: _Snapshot) -> None:
        previous, self._snapshot = self._snapshot, current
        for device, writer in previous.writers.items():
            if current.writers.get(device) is not writer:
                for task in writer.retire():
                    self._retiring.add(task)
                    task.add_done_callback(self._retiring.discard)
        for key, destination in previous.players.items():
            if current.players.get(key) is not destination:
                destination.player.invalidate()

        if current.app:
            for device, reader in current.config.readers.items():
                if previous.config.readers.get(device) == reader:
                    continue
                # A mapping edit never makes an existing held card a fresh tap.
                if (
                    reader.capabilities.removal
                    and self.bus.states.get(PRESENCE[device]) == "off"
                    and self.room.readers.slots[device].card is None
                ):
                    current.app.state.pairing.removed(device)
                else:
                    current.app.state.pairing.disconnect(device)

    def close(self) -> None:
        self._publish(
            _Snapshot(None, _EMPTY, MappingProxyType({}), MappingProxyType({}))
        )

    async def drain(self) -> None:
        """Join writers retired by synchronous state callbacks before app teardown."""
        await asyncio.gather(*self._retiring, return_exceptions=True)
