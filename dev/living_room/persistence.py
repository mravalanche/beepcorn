# SPDX-License-Identifier: AGPL-3.0-only
"""Private durable state for a single retained demo, never a replay or export."""

import hashlib
import os
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from random import Random
from typing import TYPE_CHECKING, Annotated, Literal
from uuid import UUID, uuid4

from pydantic import Field, SecretStr

from beepcorn.media_selector import MediaProgress
from beepcorn.tag_events import TAG_URL_PREFIX
from dev.living_room.ha_peer import PRESENCE, ROOMS
from dev.living_room.library import PROFILES, Artwork, Library
from dev.living_room.readers import CAPABILITIES, PROPS, Slot, Sticker
from dev.living_room.scenario import Prop, Reader
from dev.living_room.scenario import Room as Destination
from dev.living_room.sessions import Stream
from dev.living_room.television import TV, Shield
from dev.living_room.world import Alias, Record

if TYPE_CHECKING:
    from dev.living_room.host import Room

SNAPSHOT = "snapshot.json"
MAX_BYTES = 2 * 1024 * 1024
RandomState = Annotated[
    tuple[Annotated[int, Field(ge=0, lt=2**32)], ...],
    Field(min_length=625, max_length=625),
]
_PROFILES = frozenset(item.id for item in PROFILES.values())


class _Client(Record):
    profile: str | None
    single_item: bool
    breached: bool
    unavailable: tuple[str, ...]
    blocked: tuple[str, ...]
    denied: tuple[str, ...]


class _Display(Record):
    tv: TV
    shield: Shield
    tv_online: bool
    player_online: bool
    automatic_wake: bool
    automatic_ready: bool
    client: _Client
    stream: Stream | None


class _World(Record):
    version: Literal[1]
    identity: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,128}$", repr=False)
    fixture: str
    seed: int
    now_ms: int = Field(ge=0, lt=2**53)
    selection: RandomState
    delays: RandomState
    retry: RandomState
    ha_online: bool
    plex_online: bool
    props: dict[Prop, Sticker] = Field(repr=False)
    slots: dict[Reader, Slot]
    displays: dict[Destination, _Display]
    film_count: int
    edits: tuple[tuple[str, str, Artwork], ...]
    removed: tuple[str, ...]
    history: tuple[tuple[str, MediaProgress], ...]
    password: str | None = Field(pattern=r"^[a-zA-Z0-9_-]{43}$", repr=False)
    cards: dict[Alias, Annotated[int, Field(gt=0)]]
    readers: dict[Reader, UUID]
    destinations: dict[Destination, UUID]


class _Envelope(Record):
    # Detect accidental corruption. Trust comes from the private directory.
    digest: str
    state: _World


def _digest(state: _World) -> str:
    return hashlib.sha256(state.model_dump_json().encode()).hexdigest()


def _random(generator: Random) -> tuple[int, ...]:
    state = generator.getstate()
    if state[0] != 3 or state[2] is not None:
        raise ValueError("Unsupported generator")
    return state[1]


def _capture(room: "Room", identity: str) -> _World:
    house = room.household
    if house is None:
        raise ValueError("Expected a bound household")
    clock = room.world.clock
    displays = {}
    for alias, tv in room.televisions.items():
        stream = room.sessions.current(alias)
        if stream:
            stream = replace(
                stream, offset_ms=stream.position(clock.now_ms), since_ms=clock.now_ms
            )
        client = room.clients[alias]
        displays[alias] = _Display(
            tv=tv.tv,
            shield=tv.shield,
            tv_online=tv.tv_online,
            player_online=tv.player_online,
            automatic_wake=tv.automatic_wake,
            automatic_ready=tv.automatic_ready,
            stream=stream,
            client=_Client(
                profile=client.profile_id,
                single_item=client.single_item,
                breached=client.breached,
                unavailable=tuple(sorted(client.unavailable_profiles)),
                blocked=tuple(sorted(client.blocked_profiles)),
                denied=tuple(sorted(client.denied_items)),
            ),
        )
    library = room.plex.library
    edits, removed = library.changes()
    return _World.model_validate(
        {
            "version": 1,
            "identity": identity,
            "fixture": library.version,
            "seed": room.config.seed,
            "now_ms": clock.now_ms,
            "selection": _random(clock.selection),
            "delays": _random(clock.delays),
            "retry": _random(clock.retry),
            "ha_online": room.peer.online,
            "plex_online": room.plex.online,
            "props": room.readers.props,
            "slots": room.readers.slots,
            "displays": displays,
            "film_count": library.film_count,
            "edits": edits,
            "removed": removed,
            "history": room.sessions.history(),
            "password": house.password.get_secret_value() if house.password else None,
            "cards": house.cards,
            "readers": {key: UUID(value) for key, value in house.readers.items()},
            "destinations": {
                key: UUID(value) for key, value in house.destinations.items()
            },
        }
    )


def _validate(room: "Room", identity: str, state: _World) -> Library:
    """Resolve every reference against an untouched fixture before mutating the room."""
    library = Library(room.config.fixture, film_count=state.film_count)
    if (
        state.identity != identity
        or state.fixture != library.version
        or state.seed != room.config.seed
        or set(state.slots) != set(CAPABILITIES)
        or set(state.props) != set(PROPS)
        or set(state.displays) != set(ROOMS)
        or (room.config.fixture == "family" and not state.password)
    ):
        raise ValueError("Mismatched snapshot")
    for mapping in (state.cards, state.readers, state.destinations):
        if len(set(mapping.values())) != len(mapping):
            raise ValueError("Duplicate alias")
    for data in (state.selection, state.delays, state.retry):
        if data[-1] > 624 or not any(data[:-1]):
            raise ValueError("Invalid generator")
    held = set()
    for slot in state.slots.values():
        if (
            slot.generation < 0
            or (slot.substituted and not slot.card)
            or slot.card
            and (slot.card not in state.props or slot.card in held)
        ):
            raise ValueError("Invalid slot")
        if slot.card:
            held.add(slot.card)
    for alias, sticker in state.props.items():
        if sticker.alias != alias:
            raise ValueError("Invalid sticker")
        if sticker.content is not None:
            value = UUID(sticker.content.removeprefix(TAG_URL_PREFIX))
            if value.version != 4 or sticker.content != TAG_URL_PREFIX + str(value):
                raise ValueError("Invalid sticker contents")

    # A title can disappear during a stream. Validate the history and current
    # duration before applying any removals to the pristine inventory.
    episodes = {
        ep.rating_key: title.rating_key
        for title in library.page("2", 0)
        for season in title.seasons or ()
        for ep in season.episodes
    }

    def duration(key: str) -> int:
        title = episodes.get(key, key)
        for item in library.progress(PROFILES["account"].id, title):
            if item.media_key == key and item.duration_ms:
                return item.duration_ms
        raise ValueError("Unknown playback item")

    histories = set()
    for profile, item in state.history:
        pair = profile, item.media_key
        if (
            profile not in _PROFILES
            or pair in histories
            or duration(item.media_key) != item.duration_ms
        ):
            raise ValueError("Invalid progress")
        histories.add(pair)
    streams = set()
    for display in state.displays.values():
        client = display.client
        if (
            display.tv.input_source not in ("HDMI 1", "HDMI 2")
            or (client.profile is not None and client.profile not in _PROFILES)
            or not _PROFILES.issuperset(client.blocked)
            or not _PROFILES.issuperset(client.unavailable)
        ):
            raise ValueError("Invalid device")
        for key in client.denied:
            duration(key)
        if stream := display.stream:
            pair = stream.profile_id, stream.media_key
            if (
                UUID(stream.id).version != 4
                or stream.id in streams
                or pair not in histories
                or stream.since_ms != state.now_ms
                or not 0 <= stream.offset_ms <= stream.duration_ms
                or duration(stream.media_key) != stream.duration_ms
                or stream.title_key != episodes.get(stream.media_key, stream.media_key)
            ):
                raise ValueError("Invalid stream")
            histories.remove(pair)
            streams.add(stream.id)
    for key, title, artwork in state.edits:
        library.rename(key, title)
        library.set_artwork(key, artwork)
    for key in state.removed:
        library.set_available(key, False)
    if library.changes() != (state.edits, state.removed):
        raise ValueError("Invalid inventory")
    return library


def _apply(room: "Room", state: _World, library: Library) -> None:
    house = room.household
    clock = room.world.clock
    if (
        not house
        or room.app
        or room.peer.bus
        or room.sessions.on_end
        or clock.next_ms is not None
        or room.sessions.history()
        or room.world.sequence
    ):
        raise ValueError("Restore requires a new room")
    clock.now_ms = state.now_ms
    clock.selection.setstate((3, state.selection, None))
    clock.delays.setstate((3, state.delays, None))
    clock.retry.setstate((3, state.retry, None))
    room.plex.library = room.sessions.library = library
    room.plex.online = state.plex_online
    room.peer.online = state.ha_online
    room.readers.slots.update(state.slots.items())
    room.readers.props.update(state.props.items())
    sensors: dict[str, str | None] = {}
    for device, slot in state.slots.items():
        sensors[PRESENCE[device]] = (
            ("on" if slot.card else "off")
            if slot.connected and slot.capabilities.removal
            else None
        )
    streams = {}
    for alias, display in state.displays.items():
        tv = room.televisions[alias]
        tv.tv, tv.shield = display.tv, display.shield
        tv.tv_online, tv.player_online = display.tv_online, display.player_online
        tv.automatic_wake, tv.automatic_ready = (
            display.automatic_wake,
            display.automatic_ready,
        )
        sensors.update(tv.entities_now())
        client = room.clients[alias]
        client.profile_id = display.client.profile
        client.single_item, client.breached = (
            display.client.single_item,
            display.client.breached,
        )
        client.unavailable_profiles = set(display.client.unavailable)
        client.blocked_profiles = set(display.client.blocked)
        client.denied_items = set(display.client.denied)
        if display.stream:
            streams[alias] = display.stream
    room.peer.restore(sensors)
    room.sessions.restore(state.history, streams)
    house.password = SecretStr(state.password) if state.password else None
    house.cards.update(state.cards)
    house.readers.update({key: str(value) for key, value in state.readers.items()})
    house.destinations.update(
        {key: str(value) for key, value in state.destinations.items()}
    )


@contextmanager
def _directory(path: Path) -> Iterator[int]:
    if path.parent.is_symlink():
        raise ValueError("Unsafe parent")
    handle = os.open(path, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
    try:
        info = os.fstat(handle)
        if info.st_mode & 0o077 or info.st_uid != os.getuid():
            raise ValueError("Unsafe directory")
        yield handle
    finally:
        os.close(handle)


def _check(info: os.stat_result) -> None:
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_nlink != 1
        or info.st_uid != os.getuid()
        or info.st_mode & 0o077
        or not 0 < info.st_size <= MAX_BYTES
    ):
        raise ValueError("Unsafe file")


def _write(parent: int, data: bytes) -> None:
    try:
        _check(os.stat(SNAPSHOT, dir_fd=parent, follow_symlinks=False))
    except FileNotFoundError:
        pass
    name = f".new-{uuid4().hex}"
    fd = os.open(
        name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=parent
    )
    try:
        with os.fdopen(fd, "wb") as output:
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        os.replace(name, SNAPSHOT, src_dir_fd=parent, dst_dir_fd=parent)
        os.fsync(parent)
    except BaseException:
        try:
            os.unlink(name, dir_fd=parent)
        except FileNotFoundError:
            pass
        raise


def save(room: "Room", identity: str) -> None:
    try:
        state = _capture(room, identity)
        _validate(room, identity, state)
        data = _Envelope(digest=_digest(state), state=state).model_dump_json().encode()
        if len(data) > MAX_BYTES:
            raise ValueError("Snapshot too large")
        with _directory(room.config.world) as parent:
            _write(parent, data)
    except (ValueError, KeyError, TypeError, OSError, OverflowError):
        raise RuntimeError("Cannot save the private room snapshot") from None


def restore(room: "Room", identity: str) -> None:
    """Load a complete private snapshot before starting the child or HA listener."""
    try:
        with _directory(room.config.world) as parent:
            fd = os.open(
                SNAPSHOT, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent
            )
            with os.fdopen(fd, "rb") as source:
                _check(os.fstat(fd))
                data = source.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise ValueError("Snapshot too large")
        envelope = _Envelope.model_validate_json(data)
        if (
            envelope.digest != _digest(envelope.state)
            or data != envelope.model_dump_json().encode()
        ):
            raise ValueError("Invalid snapshot")
        library = _validate(room, identity, envelope.state)
        _apply(room, envelope.state, library)
        room.restored = True
    except (ValueError, KeyError, TypeError, OSError, OverflowError):
        raise RuntimeError("Cannot restore the private room snapshot") from None
