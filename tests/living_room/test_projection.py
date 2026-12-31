# SPDX-License-Identifier: AGPL-3.0-only

from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import update
from test_host import isolated  # noqa: F401
from test_household import home
from test_lifecycle import evening, remaining
from test_plex_transport import ATLAS

from beepcorn.cards import cards, designs
from beepcorn.readers import destinations, readers
from beepcorn.tag_events import normalise_tag_id
from dev.living_room import RoomConfig, scenario
from dev.living_room.devices import ITEM_KEYS, operate
from dev.living_room.ha_peer import HA_TOKEN, HA_URL, PRESENCE, ROOMS
from dev.living_room.host import Room
from dev.living_room.plex_transport import ACCOUNT_TOKEN
from dev.living_room.projection import project

pytestmark = pytest.mark.anyio


async def test_public_contract_before_claim(tmp_path: Path) -> None:
    room = Room(RoomConfig(tmp_path), ATLAS)
    try:
        view = project(room)
        assert not view.ha.ready and not view.ha.configured
        assert all(reader.role == "unassigned" for reader in view.readers)
        assert all(scene.stream is None and not scene.verified for scene in view.rooms)
        assert {item.alias for item in view.inventory} == set(ITEM_KEYS)
        assert all(
            item.playable for item in view.inventory if item.alias.startswith("series-")
        )
        assert all(card.design is None for card in view.cards)
        wire = view.model_dump(mode="json")
        assert "plexOnline" in wire and "entitySubscriptions" in wire["ha"]
        assert wire["readers"][0]["card"] is None
        for field in ("profile", "destination", "phoneCard", "write", "pairing"):
            assert field not in wire["readers"][0]
        assert "tile" not in wire["cards"][0]
        assert wire["rooms"][0]["shield"]["plexOpen"] is False
    finally:
        await room.world.clock.close()


async def test_projection_does_not_echo_household_or_untrusted_evidence(
    tmp_path: Path,
) -> None:
    async with home(tmp_path) as (house, _):
        room = house.room
        assert room.app and house.password
        canary = "private-" + str(uuid4())
        with room.app.state.database.begin() as db:
            db.execute(update(cards).values(title=canary))
            db.execute(update(designs).values(spec={"text": canary}))
            db.execute(update(readers).values(name=canary))
            db.execute(update(destinations).values(name=canary))
        await room.ingress.present("desk", "series")
        await room.world.clock.settle()
        current = room.sessions.current("lounge")
        assert current
        room.plex.library.rename("50", canary)
        await room.peer.update({PRESENCE["phone"]: canary})
        view = project(room)
        assert view.ha.ready and view.ha.configured
        assert (
            view.readers[0].name == "Desk" and view.readers[0].destination == "Lounge"
        )
        assert view.readers[0].profile == "Alex"
        assert (
            view.cards[1].design and view.cards[1].design.title == "The Lantern Trail"
        )
        assert view.cards[1].binding == "verified" and view.cards[1].tile == 5
        assert view.rooms[0].stream and view.rooms[0].stream.item == "series-1-3"
        assert any(
            call.command == "wake_tv" and call.accepted for call in view.ha.calls
        )
        wire = view.model_dump_json()
        for private in (
            canary,
            current.id,
            str(room.world.generation),
            *house.readers.values(),
            *house.destinations.values(),
            house.password.get_secret_value(),
            ACCOUNT_TOKEN,
            HA_TOKEN,
            HA_URL,
            ROOMS["lounge"].tv_entity_id,
            *PRESENCE.values(),
            *(
                normalise_tag_id(prop.content)
                for prop in room.readers.props.values()
                if prop.content
            ),
        ):
            assert private not in wire


async def test_projection_never_creates_or_repairs_evidence(tmp_path: Path) -> None:
    async with home(tmp_path) as (house, _):
        room = house.room
        port = room.registry.by_room("lounge")
        assert port
        room.clients["lounge"].evidence = "wrong_profile"
        await room.ingress.present("desk", "series")
        await room.world.clock.settle()
        evidence = port.player.last_observation
        sequence = room.world.sequence
        view = project(room)
        scene = view.rooms[0]
        assert view == project(room) and sequence == room.world.sequence
        assert evidence is port.player.last_observation and port.player.uncertain
        assert scene.stream and scene.stream.source == "unknown"
        assert scene.observed_profile == "sam" and scene.stream.profile == "Alex"
        assert (
            "observed_profile" in scene.discrepancies and scene.observation == "stale"
        )
        assert not scene.verified and not scene.owned_by
        assert view.readers[0].cues[-1].kind == "failure"
        assert not any(cue.kind == "success" for cue in view.readers[0].cues)


async def test_ownership_pending_end_action_and_progress(tmp_path: Path) -> None:
    async with evening(tmp_path, limit=2) as (room, _, _):
        clock = room.world.clock
        view = project(room)
        lounge = view.rooms[0]
        assert lounge.verified and lounge.owned_by == "desk"
        assert lounge.stream and lounge.stream.source == "beepcorn"
        assert lounge.remaining_episodes == 1 and lounge.observed_item == "series-1-3"
        history = {(item.profile, item.item): item for item in view.history}
        assert history["alex", "series-1-3"].position_ms == 335000
        assert history["sam", "series-1-1"].position_ms == 105000
        await clock.advance(remaining(room))
        assert project(room).rooms[0].remaining_episodes == 0
        await clock.advance(remaining(room))
        idle = project(room).rooms[0]
        assert not idle.stream and not idle.verified
        assert (
            idle.pending[0].action == "off"
            and idle.pending[0].deadline_ms == clock.now_ms + 10000
        )
        room.lifecycle.manual_start("lounge", "702", "42", "42")
        manual = project(room).rooms[0]
        assert manual.stream and manual.stream.source == "manual" and not manual.pending


async def test_pending_switch_and_disconnect(tmp_path: Path) -> None:
    async with home(tmp_path) as (house, _):
        room = house.room
        await room.ingress.present("desk", "series")
        await room.world.clock.settle()
        await room.ingress.present("hall", "film")
        await room.world.clock.settle()
        confirmation = project(room).rooms[0].pending[0]
        assert confirmation.action == "confirm" and confirmation.reader == "hall"
        assert confirmation.deadline_ms > room.world.clock.now_ms
        await room.peer.disconnect()
        view = project(room)
        assert not view.rooms[0].pending and not view.rooms[0].verified
        assert not view.ha.ready and all(
            entity.observed is None for entity in view.ha.entities
        )
        await room.world.clock.advance(1000)
        assert project(room).ha.ready and not project(room).rooms[0].verified


async def test_phone_write_lift_and_lost_readback(tmp_path: Path) -> None:
    async with home(tmp_path) as (house, _):
        room = house.room
        await house.execute(
            scenario.CreateCard(at_ms=0, op="create_card", card="book", title="boat")
        )
        await house.execute(
            scenario.Pair(
                at_ms=0, op="pair", reader="phone", cards=("book",), method="phone"
            )
        )
        await room.ingress.present("phone", "blank")
        await room.ingress.lift("phone")
        reader = next(
            reader for reader in project(room).readers if reader.alias == "phone"
        )
        assert reader.phone_card == "blank" and reader.pairing == "phone"
        assert project(room).cards[2].label == "Blank sticker"
        assert reader.deadline_ms == room.world.clock.now_ms + 300000
        await operate(
            room, scenario.Placement(op="phone", reader="phone", card="blank")
        )
        assert project(room).cards[2].binding == "unpaired"
        assert project(room).cards[2].label == "Sticker 1"
        await room.ingress.present("phone", "blank")
        await room.world.clock.settle()
        assert project(room).cards[2].binding == "verified"
        await house.execute(
            scenario.CreateCard(at_ms=0, op="create_card", card="other", title="sequel")
        )
        await house.execute(
            scenario.Pair(
                at_ms=0, op="pair", reader="desk", cards=("other",), method="writer"
            )
        )
        room.world.faults.arm(
            scenario.Fault(
                at_ms=0, op="fault", target="desk", on="readback", effect="drop"
            )
        )
        assert project(room).faults[0].remaining == 1
        await room.ingress.present("desk", "spare")
        await room.world.clock.advance(500)
        assert project(room).readers[0].write == "written"
        await room.world.clock.advance(500)
        view = project(room)
        assert view.readers[0].write == "lost" and view.readers[0].pairing == "verify"
        assert view.cards[3].label == "Sticker 2"
        assert (
            view.cards[3].sticker == "written" and view.cards[3].binding == "unpaired"
        )


async def test_waiting_fault_visible_without_private_name(tmp_path: Path) -> None:
    async with home(tmp_path) as (house, _):
        room = house.room
        faults = room.world.faults
        faults.arm(
            scenario.Fault(
                at_ms=0,
                op="fault",
                target="desk",
                on="scan",
                effect="barrier",
                barrier="private-label",
            )
        )
        room.world.clock.spawn(
            room.ingress.present("desk", "film"), name="scan-barrier"
        )
        await room.world.clock.settle()
        view = project(room)
        assert "private-label" not in view.model_dump_json()
        assert len(view.faults) == 1
        assert view.faults[0].waiting and not view.faults[0].remaining
        faults.clear("desk", "scan")
        await room.world.clock.settle()
        assert not project(room).faults and not room.sessions.current("lounge")


async def test_breached_capability_is_unavailable(tmp_path: Path) -> None:
    async with home(tmp_path) as (house, _):
        room = house.room
        assert project(room).rooms[0].single_item
        room.clients["lounge"].breached = True
        scene = project(room).rooms[0]
        assert scene.breached and not scene.single_item
