# SPDX-License-Identifier: AGPL-3.0-only
"""Synthetic HA frames and temporary SQLite. No household access."""

import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock, Mock
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI, HTTPException
from sqlalchemy import select
from test_playback_api import Player
from test_readers import DESTINATION

from beepcorn.cards import bindings, cards
from beepcorn.db import create_database_engine, migrate_database
from beepcorn.ha_bus import STATES, TAGS, Bus, Entity
from beepcorn.ha_readers import Readers
from beepcorn.pairing import Pairing, Start
from beepcorn.playback_api import Pipeline
from beepcorn.playback_settings import Preferences
from beepcorn.readers import ReaderView, destinations, readers
from beepcorn.scan_dispatcher import DestinationSnapshot, ObservedSession

pytestmark = pytest.mark.anyio
PREFIX = "apollo_nfc_1_fixture"
WRITE = PREFIX + "_write_ha_tag"
BUZZ = PREFIX + "_play_buzzer"
PRESENT = "binary_sensor.desk_tag_present"
LAST = "sensor.desk_last_tag"
UID = "sensor.desk_last_tag_uid"
OPERATION = "sensor.desk_last_operation"
MODE = "select.desk_mode"
CANCEL = "button.desk_cancel_tag_operation"


@pytest.fixture
def anyio_backend():
    return "asyncio"


class Room:
    def __init__(self, path: Path, *, phone=False, verified=True):
        self.app = FastAPI()
        self.calls = []
        self.player = Player()
        self.player.key = str(uuid4())
        self.engine = create_database_engine(path)
        migrate_database(self.engine)
        self.config = ReaderView(
            id=uuid4(),
            name="Desk",
            ha_device_id="desk",
            role="both",
            apollo_verified=verified and not phone,
            destination_id=UUID(self.player.key),
            plex_profile_id="child",
        )
        with self.engine.begin() as db:
            db.execute(destinations.insert().values(id=self.player.key, **DESTINATION))
            db.execute(readers.insert().values(**self.config.model_dump(mode="json")))
            db.execute(
                cards.insert().values(
                    id=1,
                    kind="series",
                    server_id="local",
                    media_key="123",
                    title="Orbit",
                    playback_overrides={},
                )
            )
            db.execute(bindings.insert().values(card_id=1, tag_id="known"))
        self.app.state.pairing_ports = {}
        self.pairing = self.app.state.pairing = Pairing(
            self.engine, self.app.state.pairing_ports
        )
        self.pipeline = self.app.state.playback = Pipeline(
            self.engine, self.pairing, {self.player.key: self.player}, None
        )
        socket = Mock()
        self.bus = Bus(socket, lambda: True)
        self.bus.connected = True

        self.delay_write = False

        async def send(raw):
            call = json.loads(raw)
            self.calls.append(call)
            if self.delay_write and call["service"] == WRITE:
                return
            self.bus.dispatch({"type": "result", "id": call["id"], "success": True})

        socket.send = AsyncMock(side_effect=send)
        self.bus.devices = {
            "desk": {"name": "Phone" if phone else "Apollo NFC-1 Fixture"}
        }
        self.bus.services = {
            "button": {"press": {}},
            "light": {"turn_on": {}},
            "esphome": {
                WRITE: {"fields": {"tag_id": {}}},
                BUZZ: {"fields": {"song_str": {}}},
            },
        }
        if not phone:
            for key, state in {
                PRESENT: "off",
                LAST: "unknown",
                UID: "unknown",
                OPERATION: "Write verified",
                MODE: "Read",
                CANCEL: "unknown",
                "light.desk_rgb_light": "off",
                "switch.desk_buzzer": "on",
                "number.desk_volume": "50",
                "switch.desk_led_feedback": "on",
            }.items():
                self.bus.states[key] = Entity(state, {})
                self.bus.registry[key] = {"device_id": "desk", "platform": "esphome"}
        self.connect()

    def connect(self):
        self.adapter = Readers(self.bus, self.app)
        self.bus.changed = self.adapter.changed
        self.bus.tag = self.adapter.tag
        self.pipeline.feedback = self.adapter.feedback

    def state(self, values: dict[str, str]):
        updates = {key: {"+": {"s": value}} for key, value in values.items()}
        self.bus.dispatch({"id": STATES, "type": "event", "event": {"c": updates}})

    def scan(self, tag="known", device="desk"):
        self.bus.dispatch(
            {
                "id": TAGS,
                "type": "event",
                "event": {
                    "event_type": "tag_scanned",
                    "data": {"device_id": device, "tag_id": tag},
                },
            }
        )

    def held(self, tag="known"):
        self.state({PRESENT: "on", LAST: tag, UID: "04-A1-55-67"})
        self.scan(tag)

    async def settle(self):
        await asyncio.sleep(0)
        async with asyncio.timeout(2):
            while self.adapter.tasks:
                await asyncio.gather(*self.adapter.tasks)
                await asyncio.sleep(0)

    def selection(self):
        return Start(reader_id=self.config.id, card_ids=(1,), method="writer")

    async def write(self) -> UUID:
        session = self.pairing.start(self.selection())
        self.held("blank")
        async with asyncio.timeout(2):
            while not self.calls:
                await asyncio.sleep(0)
        assert self.calls[0]["service"] == WRITE
        assert self.calls[0]["domain"] == "esphome" and "target" not in self.calls[0]
        assert UUID(self.expected).version == 4
        return session.id

    @property
    def expected(self):
        return self.calls[0]["service_data"]["tag_id"]

    def stored(self):
        with self.engine.connect() as db:
            return set(db.scalars(select(bindings.c.tag_id)))


async def test_phone_idle_start_no_lift_or_active_control(tmp_path):
    room = Room(tmp_path, phone=True)
    assert "Scan only" in room.adapter.reasons(room.config)[0]
    with pytest.raises(HTTPException):
        room.pairing.start(room.selection().model_copy(update={"method": "phone"}))
    room.scan(device="unexpected")
    room.scan("bad/id")
    await room.settle()
    assert not room.player.commands
    room.scan()
    room.scan()
    await room.settle()
    assert room.player.commands[-1] == "one"
    before = list(room.player.commands)
    room.adapter.close()
    room.connect()
    room.player.state = DestinationSnapshot(50)
    room.scan()
    await room.settle()
    assert room.player.commands == before
    room.player.state = DestinationSnapshot(
        51, ObservedSession("other", "owner", "other", "playing")
    )
    for _ in range(2):
        room.scan("another")
        room.scan()
        await room.settle()
    assert room.player.commands == before
    assert not room.pipeline.dispatcher.pending(room.player.key)
    first = await room.pipeline.route(room.config.id, 1)
    assert first.confirmation
    assert (
        await room.pipeline.route(room.config.id, 1, confirmation=first.confirmation)
    ).outcome == "submitted"
    assert not room.calls


@pytest.mark.parametrize(
    "problem",
    [
        "unverified",
        "wrong_device",
        "duplicate",
        "missing_cancel",
        "missing_service",
        "offline",
    ],
)
async def test_missing_or_ambiguous_evidence_disables_writer(tmp_path, problem):
    room = Room(tmp_path, verified=problem != "unverified")
    room.adapter.close()
    if problem == "wrong_device":
        room.bus.registry[UID]["device_id"] = "other"
    if problem == "duplicate":
        room.bus.devices["other"] = room.bus.devices["desk"]
    if problem == "missing_cancel":
        del room.bus.registry[CANCEL]
    if problem == "missing_service":
        del room.bus.services["esphome"][WRITE]
    if problem == "offline":
        room.state({PRESENT: "unavailable"})
    room.connect()
    assert room.adapter.reasons(room.config)
    with pytest.raises(HTTPException):
        room.pairing.start(room.selection())
    assert not room.calls


@pytest.mark.parametrize("result_first", [True, False])
async def test_requires_fresh_result_matching_id_and_lift(tmp_path, result_first):
    room = Room(tmp_path)
    assert not room.adapter.reasons(room.config)
    key = await room.write()
    room.state({MODE: "Write", OPERATION: "Write done, verifying"})
    result = {MODE: "Read", OPERATION: "Write verified"}
    actual = {LAST: room.expected}
    room.state(result if result_first else actual)
    assert room.pairing.status(key).status == "verify"
    assert room.stored() == {"known"}
    room.state(actual if result_first else result)
    room.scan(room.expected)
    await room.settle()
    assert room.pairing.status(key).status == "complete"
    assert room.expected in room.stored()
    room.scan(room.expected)
    await room.settle()
    assert not room.player.commands and len(room.calls) == 1
    room.state({PRESENT: "off"})
    room.held(room.expected)
    await room.settle()
    assert room.player.commands[-1] == "one"
    assert [call["service"] for call in room.calls] == [WRITE, "turn_on", BUZZ]
    assert room.calls[1]["service_data"] == {"rgb_color": [0, 255, 0], "flash": "short"}


@pytest.mark.parametrize(
    "problem",
    [
        "cancel",
        "lift",
        "wrong_id",
        "wrong_sticker",
        "failure",
        "disconnect",
        "reconfigure",
    ],
)
async def test_interrupted_writes_never_bind_or_replay(tmp_path, problem):
    room = Room(tmp_path)
    key = await room.write()
    room.state({MODE: "Write", OPERATION: "Waiting for tag"})
    if problem == "cancel":
        room.pairing.act(key, room.pairing.status(key).version, "cancel")
    elif problem == "lift":
        room.state({PRESENT: "off"})
    elif problem == "wrong_id":
        room.state({LAST: "another", OPERATION: "Write verified"})
    elif problem == "wrong_sticker":
        room.state(
            {UID: "04-A1-55-AB", LAST: room.expected, OPERATION: "Write verified"}
        )
    elif problem == "failure":
        room.state({OPERATION: "Write mismatch", MODE: "Read"})
    elif problem == "disconnect":
        room.adapter.close()
    else:
        with room.engine.begin() as db:
            db.execute(readers.update().values(apollo_verified=False))
        room.adapter.close()
    await asyncio.gather(*room.adapter.tasks, return_exceptions=True)
    if problem == "cancel":
        assert room.calls[-1]["target"] == {"entity_id": CANCEL}
        assert room.calls[-1]["service"] == "press"
    room.adapter.close()
    room.connect()
    room.state({LAST: room.expected, OPERATION: "Write verified", MODE: "Read"})
    room.scan(room.expected)
    await room.settle()
    assert room.stored() == {"known"}
    assert room.pairing.status(key).status != "complete"
    assert not room.player.commands
    assert [c["service"] for c in room.calls].count(WRITE) == 1


async def test_held_replacement_requires_current_confirmation_and_uid(tmp_path):
    room = Room(tmp_path)
    key = room.pairing.start(room.selection()).id
    room.held()
    await room.settle()
    pending = room.pairing.status(key)
    assert pending.status == "confirm" and not room.calls
    room.state({UID: "04-11-33-44"})
    with pytest.raises(HTTPException):
        room.pairing.act(key, pending.version, "confirm")
    assert room.stored() == {"known"} and not room.calls


async def test_apollo_feedback_obeys_disabled_switches_and_volume(tmp_path):
    room = Room(tmp_path)
    room.pipeline.configure(Preferences(feedback=False))
    await room.adapter.feedback("desk", "success")
    assert not room.calls
    room.pipeline.configure(Preferences())
    room.state({"switch.desk_buzzer": "off"})
    await room.adapter.feedback("desk", "confirm")
    assert room.calls[-1]["service_data"]["rgb_color"] == [255, 160, 0]
    room.state(
        {
            "switch.desk_buzzer": "on",
            "number.desk_volume": "0",
            "switch.desk_led_feedback": "off",
        }
    )
    await room.adapter.feedback("desk", "failure")
    assert len(room.calls) == 1
    room.state({"number.desk_volume": "60"})
    await room.adapter.feedback("desk", "failure")
    await room.adapter.feedback("desk", "unknown_tag")
    assert room.calls[-1]["service_data"] != room.calls[-2]["service_data"]
    assert [call["service"] for call in room.calls] == ["turn_on", BUZZ, BUZZ]


async def test_stale_operation_attributes_cannot_verify_new_binding(tmp_path):
    room = Room(tmp_path)
    key = await room.write()
    room.state({LAST: room.expected})
    room.bus.dispatch(
        {
            "id": STATES,
            "type": "event",
            "event": {"c": {OPERATION: {"+": {"a": {"friendly_name": "Changed"}}}}},
        }
    )
    pending = room.adapter.active["desk"].pending
    assert pending and not pending.verified
    assert room.pairing.status(key).status == "verify"
    room.state({PRESENT: "off"})
    await room.settle()
    assert room.stored() == {"known"}


async def test_cancel_does_not_wait_for_uncertain_ack(tmp_path):
    room = Room(tmp_path)
    room.delay_write = True
    key = await room.write()
    room.state({MODE: "Write", OPERATION: "Waiting for tag"})
    room.pairing.act(key, room.pairing.status(key).version, "cancel")
    await room.settle()
    assert [call["service"] for call in room.calls] == [WRITE, "press"]
    assert not room.bus.pending
    room.bus.dispatch({"type": "result", "id": room.calls[0]["id"], "success": True})
    room.state({LAST: room.expected, OPERATION: "Write verified", MODE: "Read"})
    assert room.stored() == {"known"}


async def test_shutdown_drains_uncertain_commands_and_rejects_held_snapshot(tmp_path):
    room = Room(tmp_path)
    runner = asyncio.create_task(room.adapter.run())
    room.delay_write = True
    key = await room.write()
    runner.cancel()
    with pytest.raises(asyncio.CancelledError):
        await runner
    assert not room.adapter.tasks
    assert not room.bus.pending and not room.app.state.pairing_ports
    assert room.pairing.status(key).status == "disconnected"
    room.state({LAST: "known"})
    room.connect()
    room.scan()
    await room.settle()
    assert not room.player.commands and len(room.calls) == 1
    room.state({PRESENT: "off"})
    room.held()
    await room.settle()
    assert room.player.commands[-1] == "one"


async def test_phone_written_url_must_be_verified_with_presence_then_lifted(tmp_path):
    room = Room(tmp_path)
    selection = room.selection().model_copy(update={"method": "phone"})
    key = room.pairing.start(selection).id
    room.held("blank")
    await room.settle()
    session = room.pairing.status(key)
    assert session.status == "phone" and session.tag_url
    tag = session.tag_url.rsplit("/", 1)[1]
    room.scan(tag)
    await room.settle()
    assert tag not in room.stored()
    room.state({PRESENT: "off"})
    room.held(tag)
    await room.settle()
    assert room.pairing.status(key).status == "complete"
    assert tag in room.stored()
    room.scan(tag)
    await room.settle()
    assert not room.player.commands and not room.calls


async def test_presence_before_tag_blocks_new_lease(tmp_path):
    room = Room(tmp_path)
    room.state({PRESENT: "on"})
    with pytest.raises(HTTPException) as error:
        room.pairing.start(room.selection())
    assert error.value.status_code == 409
    assert not room.calls


async def test_cancel_before_next_loop_turn_never_plays_provisioning_scan(tmp_path):
    room = Room(tmp_path)
    key = room.pairing.start(room.selection()).id
    room.held()
    room.pairing.act(key, room.pairing.status(key).version, "cancel")
    await room.settle()
    assert not room.player.commands and not room.calls
