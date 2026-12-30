# SPDX-License-Identifier: AGPL-3.0-only
"""Shared physical commands for the scene and the headless interpreter."""

from types import MappingProxyType
from typing import TYPE_CHECKING, get_args

from beepcorn.plex_playback import PlaybackError
from dev.living_room import scenario
from dev.living_room.library import PROFILES, Library

if TYPE_CHECKING:
    from dev.living_room.host import Room

Device = (
    scenario.Placement
    | scenario.ReaderButton
    | scenario.Connection
    | scenario.RemoteButton
    | scenario.Seek
    | scenario.ManualStart
    | scenario.SelectProfile
    | scenario.Television
    | scenario.Inventory
    | scenario.Fault
    | scenario.Clear
    | scenario.Release
)


def _items() -> dict[str, str]:
    # Inventory edits must still address a missing item. Resolve aliases from
    # the unmodified fixture, using Plex numbers rather than list positions.
    library = Library()
    keys = {}
    for alias in (*get_args(scenario.Film), *get_args(scenario.Series)):
        title = library.by_alias(alias)
        keys[alias] = title.rating_key
        for season in title.seasons or ():
            for episode in season.episodes:
                name = f"{alias}-{season.number}-{episode.number}"
                keys[name] = episode.rating_key
    return keys


ITEM_KEYS = MappingProxyType(_items())
ITEM_ALIASES = MappingProxyType({key: alias for alias, key in ITEM_KEYS.items()})


def _inventory(room: "Room", step: scenario.Inventory) -> None:
    library = room.plex.library
    key = ITEM_KEYS[step.item]
    match step.change:
        case "restore" | "remove":
            library.set_available(key, step.change == "restore")
        case "rename":
            original = Library().title(key)
            library.rename(key, f"{original.title} (Revised)")
        case _:
            library.set_artwork(key, step.change)
    room.world.changed("plex")
    room.world.emit("plex", "plex", "inventory", "applied")


def _plex(room: "Room", online: bool) -> None:
    room.plex.online = online
    room.world.changed("plex")
    room.world.emit("plex", "plex", "connect" if online else "disconnect", "applied")
    for port in room.registry.players.values():
        if not online:
            # Retain the physical session. Reconnect must not recover its grant.
            port.player.invalidate()
        elif port.player.uncertain:
            port.player.reconcile()


async def _connection(room: "Room", step: scenario.Connection) -> None:
    online = step.op == "connect"
    target = step.target
    if target == "ha":
        room.peer.online = online
        room.world.changed("ha")
        if online:
            await room.reconnect_ha()
        else:
            await room.peer.disconnect()
    elif target == "plex":
        _plex(room, online)
    elif target in room.readers.slots:
        await room.ingress.connect(target, online)
    elif target in room.televisions:
        await room.televisions[target].set_online("tv", online)
    else:
        for tv in room.televisions.values():
            if tv.player == target:
                await tv.set_online("shield", online)
                return
        raise ValueError("Unknown device")


def _phone(room: "Room", step: scenario.Placement) -> None:
    writer = room.registry.writers.get(step.reader)
    if not writer:
        raise ValueError("Reader unavailable")
    session = writer.pairing.current(writer.reader_id)
    if not session:
        raise ValueError("No active pairing")
    writer.phone(session.id, session.version, step.card)


def _remote(
    room: "Room",
    step: scenario.RemoteButton
    | scenario.Seek
    | scenario.ManualStart
    | scenario.SelectProfile,
) -> None:
    # Plex and the Shield can operate while the television or HA is offline.
    alias = step.room
    tv = room.televisions[alias]
    if not room.plex.online or not tv.player_online or not tv.shield.network:
        raise PlaybackError("player_unavailable")
    remote = room.lifecycle
    if isinstance(step, scenario.ManualStart):
        title = (
            step.item.rsplit("-", 2)[0]
            if step.item in get_args(scenario.Episode)
            else step.item
        )
        remote.manual_start(
            alias,
            PROFILES[step.profile].id,
            ITEM_KEYS[title],
            ITEM_KEYS[step.item],
            step.position_ms,
        )
    elif isinstance(step, scenario.SelectProfile):
        remote.profile(alias, PROFILES[step.profile].id)
    elif isinstance(step, scenario.Seek):
        remote.control(alias, "seek", position_ms=step.position_ms)
    else:
        remote.control(alias, step.op)


async def operate(room: "Room", step: Device) -> None:
    """Execute one admitted command. The caller controls virtual time."""
    if isinstance(step, scenario.Placement):
        if step.op == "phone":
            _phone(room, step)
        else:
            await room.ingress.present(
                step.reader, step.card, substitute=step.op == "substitute"
            )
    elif isinstance(step, scenario.ReaderButton):
        match step.op:
            case "lift":
                await room.ingress.lift(step.reader)
            case "rescan":
                await room.ingress.rescan(step.reader)
            case "report":
                await room.ingress.report(step.reader)
    elif isinstance(step, scenario.Connection):
        await _connection(room, step)
    elif isinstance(step, scenario.Television):
        await room.televisions[step.room].manual(step.control, step.value)
    elif isinstance(step, scenario.Inventory):
        _inventory(room, step)
    elif isinstance(step, scenario.Fault):
        room.world.faults.arm(step)
    elif isinstance(step, scenario.Clear):
        room.world.faults.clear(step.target, step.on)
    elif isinstance(step, scenario.Release):
        room.world.faults.release(step.barrier)
    else:
        _remote(room, step)
