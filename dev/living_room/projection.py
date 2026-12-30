# SPDX-License-Identifier: AGPL-3.0-only
"""Public fixture evidence. Reads never probe a player or advance the simulation."""

from typing import TYPE_CHECKING, Literal
from uuid import UUID

from pydantic import ConfigDict, Field
from pydantic.alias_generators import to_camel
from sqlalchemy import select
from sqlalchemy.engine import Connection

from beepcorn.cards import bindings, card_query, cards, designs, printed
from beepcorn.pairing import TERMINAL, Status
from beepcorn.playback_api import Cue
from beepcorn.plex_playback import PlaybackError
from beepcorn.readers import destinations, readers
from beepcorn.tag_events import normalise_tag_id
from dev.living_room.devices import ITEM_ALIASES, ITEM_KEYS
from dev.living_room.ha_bus import ServiceName
from dev.living_room.ha_peer import PRESENCE, READERS, ROOMS
from dev.living_room.library import PROFILES, SERVER, Artwork, Library
from dev.living_room.readers import Capabilities
from dev.living_room.world import Operation, Record

if TYPE_CHECKING:
    from dev.living_room.host import Room

_LABELS = {
    "film": "Film card",
    "series": "Series card",
    "blank": "Blank sticker",
    "spare": "Spare sticker",
    "unknown": "Mystery card",
    "disabled": "Inactive card",
    "unreadable": "Damaged sticker",
}
_PROFILES = {profile.id: alias for alias, profile in PROFILES.items()}
_FIXTURE = Library()
_EPISODES = {
    episode.rating_key: f"S{season.number} E{episode.number} · {episode.title}"
    for title in _FIXTURE.page("2", 0)
    for season in title.seasons or ()
    for episode in season.episodes
}
_INPUTS = ("HDMI 1", "HDMI 2")
_ALLOWED = ("on", "off", "home", "plex", *_INPUTS)


class Public(Record):
    model_config = ConfigDict(
        alias_generator=to_camel, populate_by_name=True, serialize_by_alias=True
    )


def _absent(value: object) -> bool:
    return value is None


class Design(Public):
    title: str
    revision: int
    printed: bool


class Card(Public):
    alias: str
    label: str
    tile: int | None = Field(exclude_if=_absent)
    sticker: Literal["blank", "written", "disabled", "unreadable"]
    binding: Literal["verified", "unpaired", "unknown"]
    design: Design | None = Field(exclude_if=_absent)


class Feedback(Public):
    kind: Cue
    outcome: Literal["requested", "delivered", "muted", "disabled", "failed"]
    at_ms: int
    light: bool
    sound: bool
    volume: int


Write = Literal["queued", "written", "checking", "failed", "lost"]


class Reader(Public):
    alias: str
    name: str
    role: Literal["programming", "playback", "both", "unassigned"]
    profile: str | None = Field(exclude_if=_absent)
    destination: str | None = Field(exclude_if=_absent)
    conflict: bool
    card: str | None
    connected: bool
    presence: str | None
    capabilities: Capabilities
    pairing: Status | None = Field(exclude_if=_absent)
    phone_card: str | None = Field(exclude_if=_absent)
    deadline_ms: int | None
    write: Write | None = Field(exclude_if=_absent)
    cues: tuple[Feedback, ...]


class Shield(Public):
    alias: str
    input: str
    awake: bool
    connected: bool
    plex_open: bool
    ready: bool
    online: bool


class Stream(Public):
    title: str
    item: str | None
    episode: str | None = Field(exclude_if=_absent)
    tile: int | None = Field(exclude_if=_absent)
    position_ms: int
    duration_ms: int
    state: Literal["playing", "paused", "buffering"]
    profile: str | None = Field(exclude_if=_absent)
    source: Literal["manual", "beepcorn", "unknown"]


class Pending(Public):
    action: Literal["home", "off", "confirm"]
    deadline_ms: int
    reader: str | None


class Scene(Public):
    alias: str
    name: str
    powered: bool
    online: bool
    inputs: tuple[str, ...] = _INPUTS
    input: str | None
    shield: Shield
    observation: Literal["current", "stale", "unknown"]
    stream: Stream | None
    client_profile: str | None
    observed_profile: str | None
    observed_item: str | None
    owned_by: str | None
    verified: bool
    remaining_episodes: int | None
    discrepancies: tuple[str, ...]
    pending: tuple[Pending, ...]
    single_item: bool
    breached: bool


class Entity(Public):
    target: str
    kind: Literal["presence", "power", "input", "app", "network", "ready"]
    actual: str | None
    observed: str | None


class Call(Public):
    at_ms: int
    target: str
    command: ServiceName
    cue: Cue | None
    accepted: bool


class HA(Public):
    online: bool
    configured: bool
    ready: bool
    epoch: int
    entity_subscriptions: int
    tag_subscriptions: int
    failure: str | None
    entities: tuple[Entity, ...]
    calls: tuple[Call, ...]


class Profile(Public):
    alias: str
    name: str
    restricted: bool


class Progress(Public):
    profile: str
    item: str
    position_ms: int
    duration_ms: int | None
    watched: bool
    last_watched_at: int | None


class Inventory(Public):
    playable: bool
    kind: Literal["film", "series", "episode"]
    alias: str
    title: str
    tile: int | None
    available: bool
    artwork: Artwork | None


class Fault(Public):
    waiting: bool
    target: str
    on: Operation
    effect: str
    phase: str
    remaining: int
    seen: int
    occurrence: int
    ms: int | None
    conflict: str | None


class Projection(Public):
    rooms: tuple[Scene, ...]
    readers: tuple[Reader, ...]
    cards: tuple[Card, ...]
    profiles: tuple[Profile, ...]
    history: tuple[Progress, ...]
    inventory: tuple[Inventory, ...]
    plex_online: bool
    ha: HA
    faults: tuple[Fault, ...]


def _ha(room: "Room") -> HA:
    peer, bus = room.peer, room.bus
    entities = []

    def add(target: str, kind: str, key: str) -> None:
        actual = peer.states.get(key)
        observed = bus.states.get(key)
        entities.append(
            Entity.model_validate(
                {
                    "target": target,
                    "kind": kind,
                    "actual": actual if actual in _ALLOWED else None,
                    "observed": observed
                    if observed in _ALLOWED and bus.ready
                    else None,
                }
            )
        )

    for alias, sensor in PRESENCE.items():
        add(alias, "presence", sensor)
    for alias, keys in ROOMS.items():
        player = room.televisions[alias].player
        add(alias, "power", keys.tv_entity_id)
        add(alias, "input", keys.input_entity_id)
        add(player, "power", keys.player_entity_id)
        add(player, "app", keys.app_entity_id)
        add(player, "network", keys.network_entity_id)
        add(player, "ready", keys.ready_entity_id)
    return HA(
        online=peer.online,
        configured=room.registry.enabled,
        ready=bus.ready,
        epoch=peer.epoch,
        entity_subscriptions=peer.entity_subscriptions,
        tag_subscriptions=peer.tag_subscriptions,
        failure=bus.failure,
        entities=tuple(entities),
        calls=tuple(
            Call(
                at_ms=at,
                target=service.device,
                command=service.command,
                cue=service.cue,
                accepted=accepted,
            )
            for at, service, accepted in bus.calls
        ),
    )


def _tile(room: "Room", key: str) -> int | None:
    try:
        item = room.plex.library.title(key)
    except KeyError:
        return None
    if item.artwork in ("malformed", "missing"):
        return None
    return item.posters[0] - 1


def _cards(room: "Room", db: Connection | None) -> tuple[Card, ...]:
    tags = {
        alias: normalise_tag_id(sticker.content)
        for alias, sticker in room.readers.props.items()
        if sticker.content
    }
    # Fetch no household names, uploaded artwork, design JSON or user titles.
    saved = {}
    if db is not None and tags:
        rows = db.execute(
            card_query.with_only_columns(
                bindings.c.tag_id,
                cards.c.server_id,
                cards.c.media_key,
                designs.c.revision,
                printed,
            )
            .join(bindings, bindings.c.card_id == cards.c.id)
            .where(bindings.c.tag_id.in_(tags.values()))
        )
        saved = {row.tag_id: row for row in rows}
    result = []
    for alias, label in _LABELS.items():
        prop = room.readers.props[alias]
        design, tile = None, None
        status = "written" if prop.content else "blank"
        if prop.content and alias in ("blank", "spare"):
            # A physical write precedes verification and can outlive cancellation.
            label = "Sticker 1" if alias == "blank" else "Sticker 2"
        if not prop.enabled:
            status = "disabled"
        elif not prop.readable:
            status = "unreadable"
        binding = (
            "unknown"
            if (prop.content and db is None) or alias in ("unknown", "unreadable")
            else "unpaired"
        )
        row = saved.get(tags.get(alias))
        if row:
            binding = "verified"
            title = "Saved card"
            if row.server_id == SERVER.id and row.media_key in ITEM_ALIASES:
                try:
                    reference = _FIXTURE.title(row.media_key)
                except KeyError:
                    pass
                else:
                    title = label = reference.title
                    tile = _tile(room, row.media_key)
            design = Design(title=title, revision=row.revision, printed=row.printed)
        result.append(
            Card(
                alias=alias,
                label=label,
                tile=tile,
                sticker=status,
                binding=binding,
                design=design,
            )
        )
    return tuple(result)


def _write(room: "Room", device: str, status: Status | None) -> Write | None:
    if status not in ("verify", "mismatch", "disconnected", "failed"):
        return None
    for event in reversed(room.world.recent(256)):
        if event.target != device or event.source != "reader":
            continue
        if event.action in ("present", "substitute", "lift"):
            break
        if event.action == "readback":
            if event.outcome == "lost":
                return "lost"
            if event.outcome == "failed":
                return "failed"
        if event.action == "write":
            if event.outcome == "applied":
                return "written"
            if event.outcome in ("failed", "rejected"):
                return "failed"
            return "checking" if event.outcome == "accepted" else None
    return "queued" if status == "verify" else None


def _readers(
    room: "Room", db: Connection | None
) -> tuple[tuple[Reader, ...], dict[str, str]]:
    saved, ids = {}, {}
    if db is not None:
        rows = db.execute(
            select(
                readers.c.id,
                readers.c.ha_device_id,
                readers.c.role,
                readers.c.plex_profile_id,
                destinations.c.tv_entity_id,
                destinations.c.input_entity_id,
                destinations.c.input_source,
                destinations.c.player_entity_id,
            )
            .select_from(readers.outerjoin(destinations))
            .where(readers.c.ha_device_id.in_(tuple(READERS)))
        )
        for row in rows:
            saved[row.ha_device_id] = row
            ids[row.id] = row.ha_device_id
    result = []
    for alias, name in READERS.items():
        slot = room.readers.slots[alias]
        row = saved.get(alias)
        profile, destination, status, deadline = None, None, None, None
        role = "unassigned"
        conflict = False
        if row:
            role = row.role
            profile_alias = _PROFILES.get(row.plex_profile_id)
            profile = PROFILES[profile_alias].name if profile_alias else None
            for key, entities in ROOMS.items():
                if (
                    row.tv_entity_id == entities.tv_entity_id
                    and row.input_entity_id == entities.input_entity_id
                    and row.input_source == entities.input_source
                    and row.player_entity_id == entities.player_entity_id
                ):
                    destination = key.title()
            conflict = role in ("playback", "both") and not (profile and destination)
            if room.app and (latest := room.app.state.pairing.latest(UUID(row.id))):
                session, expiry = latest
                status = session.status
                if status not in TERMINAL:
                    deadline = round(expiry * 1000)
        cues = tuple(
            Feedback(
                kind=cue.cue,
                outcome="requested" if cue.outcome == "attempt" else cue.outcome,
                at_ms=cue.at_ms,
                light=cue.light,
                sound=cue.sound,
                volume=cue.volume,
            )
            for cue in room.ingress.cues
            if cue.device == alias
        )[-10:]
        value = room.bus.states.get(PRESENCE[alias])
        result.append(
            Reader(
                alias=alias,
                name=name,
                role=role,
                profile=profile,
                destination=destination,
                conflict=conflict,
                card=slot.card,
                connected=slot.connected,
                presence=value if value in ("on", "off") else None,
                capabilities=slot.capabilities,
                pairing=status,
                phone_card=room.readers.last_card.get(alias)
                if status == "phone"
                else None,
                deadline_ms=deadline,
                write=_write(room, alias, status),
                cues=cues,
            )
        )
    return tuple(result), ids


def _scene(room: "Room", alias: str, readers_by_id: dict[str, str]) -> Scene:
    tv = room.televisions[alias]
    client = room.clients[alias]
    current = room.sessions.current(alias)
    revision = room.sessions.revision(alias)
    port = room.registry.by_room(alias)
    pipeline = room.app.state.playback if room.app else None
    owner = pipeline.owners.get(port.key) if pipeline and port else None
    owned = owner.current if owner else None
    pending = []
    if port and pipeline and (confirmation := pipeline.dispatcher.pending(port.key)):
        reader, deadline = confirmation
        pending.append(
            Pending(
                action="confirm",
                deadline_ms=round(deadline * 1000),
                reader=readers_by_id.get(reader),
            )
        )
    if owner and owner.pending:
        action, deadline = owner.pending
        pending.append(
            Pending(action=action, deadline_ms=round(deadline * 1000), reader=None)
        )

    discrepancies = []
    if not tv.available:
        discrepancies.append("television")
    if not room.plex.online:
        discrepancies.append("plex")
    if current and current.profile_id != client.profile_id:
        discrepancies.append("profile")
    observed_profile, observed_item = None, None
    if port:
        if port.player.uncertain:
            discrepancies.append("unverified")
        if evidence := port.player.last_observation:
            snapshot = evidence.snapshot
            if evidence.destination_id != port.key:
                discrepancies.append("player")
            if snapshot.revision != revision:
                discrepancies.append("revision")
            if observed := snapshot.session:
                observed_profile = _PROFILES.get(observed.profile_id)
                observed_item = ITEM_ALIASES.get(observed.media_key)
                if current and observed.profile_id != current.profile_id:
                    discrepancies.append("observed_profile")
                if current and observed.media_key != current.media_key:
                    discrepancies.append("item")
                if not current or observed.id != current.id:
                    discrepancies.append("session")
            elif current:
                discrepancies.append("session")

    verified = bool(
        owned
        and current
        and owned.observed.session
        and owned.observed.session.id == current.id
        and owned.observed.revision == revision
        and not discrepancies
    )
    stream = None
    if current:
        reference = _FIXTURE.title(current.title_key)
        profile = _PROFILES.get(current.profile_id)
        stream = Stream(
            title=reference.title,
            item=ITEM_ALIASES.get(current.media_key),
            episode=_EPISODES.get(current.media_key),
            tile=_tile(room, current.title_key),
            position_ms=current.position(room.world.clock.now_ms),
            duration_ms=current.duration_ms,
            state=current.status,
            profile=PROFILES[profile].name if profile else None,
            source="beepcorn"
            if verified
            else "manual"
            if room.lifecycle.manual(alias, current)
            else "unknown",
        )
    return Scene(
        alias=alias,
        name=alias.title(),
        powered=tv.tv.power,
        online=tv.tv_online,
        input=tv.tv.input_source if tv.tv.input_source in _INPUTS else None,
        shield=Shield(
            alias=tv.player,
            input=tv.entities.input_source,
            awake=tv.shield.power,
            connected=tv.shield.network,
            plex_open=tv.shield.app == "plex",
            ready=tv.shield.ready,
            online=tv.player_online,
        ),
        observation="unknown"
        if not room.plex.online
        else "stale"
        if discrepancies
        else "current",
        stream=stream,
        client_profile=_PROFILES.get(client.profile_id or ""),
        observed_profile=observed_profile,
        observed_item=observed_item,
        verified=verified,
        owned_by=readers_by_id.get(owned.intent.reader_id)
        if owned and verified
        else None,
        remaining_episodes=owned.queue.remaining
        if owned and verified and owned.queue
        else None,
        discrepancies=tuple(discrepancies),
        pending=tuple(pending),
        single_item=client.single_item and not client.breached,
        breached=client.breached,
    )


def _media(room: "Room") -> tuple[tuple[Inventory, ...], tuple[Progress, ...]]:
    inventory, history = [], []
    for alias, key in ITEM_KEYS.items():
        if key in _EPISODES:
            continue
        original = _FIXTURE.title(key)
        try:
            title = room.plex.library.title(key)
        except KeyError:
            title = None
        tile = _tile(room, key)
        label = original.title
        if title and title.title == f"{label} (Revised)":
            label = title.title
        inventory.append(
            Inventory(
                alias=alias,
                title=label,
                tile=tile,
                available=bool(title),
                artwork=title.artwork if title else None,
                playable=original.kind == "film",
                kind=original.kind,
            )
        )
        available = {
            ep.rating_key
            for season in (title.seasons if title else ()) or ()
            for ep in season.episodes
        }
        for season in original.seasons or ():
            for ep in season.episodes:
                inventory.append(
                    Inventory(
                        alias=ITEM_ALIASES[ep.rating_key],
                        title=f"{label} · {_EPISODES[ep.rating_key]}",
                        tile=tile,
                        available=ep.rating_key in available,
                        artwork=title.artwork if title else None,
                        playable=True,
                        kind="episode",
                    )
                )
        if not title:
            continue
        for profile, account in PROFILES.items():
            try:
                progress = room.sessions.progress(account.id, key)
            except PlaybackError:
                continue
            for item in progress:
                if known := ITEM_ALIASES.get(item.media_key):
                    history.append(
                        Progress(
                            profile=profile,
                            item=known,
                            position_ms=item.position_ms,
                            duration_ms=item.duration_ms,
                            watched=item.watched,
                            last_watched_at=item.last_watched_at,
                        )
                    )
    return tuple(inventory), tuple(history)


def project(room: "Room") -> Projection:
    """Take one bounded snapshot, including physical state before claim or during restart."""
    if room.app:
        with room.app.state.database.connect() as db:
            slots, ids = _readers(room, db)
            shelf = _cards(room, db)
    else:
        slots, ids = _readers(room, None)
        shelf = _cards(room, None)
    inventory, history = _media(room)
    return Projection(
        rooms=tuple(_scene(room, alias, ids) for alias in ROOMS),
        readers=slots,
        cards=shelf,
        profiles=tuple(
            Profile(alias=key, name=value.name, restricted=value.restricted)
            for key, value in PROFILES.items()
        ),
        history=history,
        inventory=inventory,
        plex_online=room.plex.online,
        ha=_ha(room),
        faults=tuple(
            Fault(
                waiting=state.remaining == 0,
                target=state.rule.target,
                on=state.rule.on,
                effect=state.rule.effect,
                phase=state.rule.phase,
                remaining=state.remaining,
                seen=state.seen,
                occurrence=state.rule.occurrence,
                ms=state.rule.ms,
                conflict=state.rule.conflict,
            )
            for state in (*room.world.faults.active, *room.world.faults.waiting)
        ),
    )
