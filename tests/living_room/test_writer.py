# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from test_pairing import HEADERS, READER, READERS, seed, stored
from test_slots import readers

from beepcorn.pairing import Pairing, ReaderPort, Start
from beepcorn.tag_events import TAG_URL_PREFIX, normalise_tag_id
from dev.living_room.readers import Readers
from dev.living_room.writer import Writer

pytestmark = pytest.mark.anyio


@asynccontextmanager
async def setup(path: Path) -> AsyncIterator[tuple[Readers, Pairing, Writer, Writer]]:
    from test_pairing import running

    room = readers()
    clock = room.world.clock
    async with running(path) as (client, pair):
        pair.clock = clock.monotonic
        desk = UUID(await seed(client))
        phone = UUID(
            (
                await client.post(
                    READERS,
                    headers=HEADERS,
                    json=READER | {"name": "Phone", "ha_device_id": "phone"},
                )
            ).json()["id"]
        )
        writer = Writer(room, "desk", desk, pair, available=lambda: True, capacity=1)
        generic = Writer(room, "phone", phone, pair, available=lambda: True)
        ports: dict[str, ReaderPort] = {"desk": writer, "phone": generic}
        pair.ports = ports
        try:
            yield room, pair, writer, generic
        finally:
            await clock.close()


async def test_threaded_batch_observes_actual_sticker(tmp_path: Path) -> None:
    async with setup(tmp_path) as (room, pair, writer, _):
        clock = room.world.clock
        session = pair.start(
            Start(reader_id=writer.reader_id, card_ids=(1, 2), method="writer")
        )
        writer.verification = "duplicate"
        report = room.place("desk", "blank")
        assert not await asyncio.to_thread(pair.present, "desk", report.content)
        verifying = pair.status(session.id)
        assert verifying.status == "verify"
        with pytest.raises(OSError):
            writer.write(session.id, verifying.version, TAG_URL_PREFIX + str(uuid4()))
        await clock.advance(499)
        assert room.props["blank"].content is None
        await clock.advance(1)
        content = room.props["blank"].content
        assert content and not stored(pair)
        await clock.advance(500)
        assert stored(pair) == {normalise_tag_id(content): 1}
        assert pair.status(session.id).completed == 1
        room.lift("desk")
        pair.removed("desk")
        assert not pair.present("desk", room.place("desk", "spare").content)
        await clock.advance(1000)
        assert pair.status(session.id).status == "complete"
        assert sorted(stored(pair).values()) == [1, 2]


@pytest.mark.parametrize(
    "failure",
    [
        "cancel",
        "lift",
        "substitute",
        "corrupt",
        "unchanged",
        "lost",
        "retire",
        "expire",
    ],
)
async def test_interrupted_write_does_not_bind(tmp_path: Path, failure: str) -> None:
    async with setup(tmp_path) as (room, pair, writer, _):
        clock = room.world.clock
        session = pair.start(
            Start(reader_id=writer.reader_id, card_ids=(1,), method="writer")
        )
        if failure == "corrupt":
            writer.effect = "corrupt"
        if failure == "unchanged":
            writer.effect = "unchanged"
        if failure == "lost":
            writer.verification = "lost"
        if failure == "expire":
            writer.readback_ms = 300000
        pair.present("desk", room.place("desk", "blank").content)
        version = pair.status(session.id).version
        await clock.advance(500)
        if failure == "cancel":
            pair.act(session.id, version, "cancel")
        if failure == "lift":
            room.lift("desk")
            pair.removed("desk")
        if failure == "substitute":
            room.place("desk", "spare", substitute=True)
        if failure == "retire":
            writer.retired = True
        await clock.advance(300000 if failure == "expire" else 500)
        assert (room.props["blank"].content is None) == (failure == "unchanged")
        assert room.props["spare"].content is None and not stored(pair)
        assert pair.status(session.id).completed == 0
        if failure in {"corrupt", "unchanged", "lift"}:
            assert pair.status(session.id).status == "mismatch"


async def test_confirm_known_tag_then_replace_or_reject_new_occupant(
    tmp_path: Path,
) -> None:
    async with setup(tmp_path) as (room, pair, writer, _):
        clock = room.world.clock
        for step in (1, 2, 1):
            state = pair.start(
                Start(reader_id=writer.reader_id, card_ids=(step,), method="writer")
            )
            pair.present("desk", room.place("desk", "blank").content)
            if stored(pair):
                confirm = pair.status(state.id)
                assert confirm.status == "confirm"
                if step == 1:
                    room.place("desk", "spare", substitute=True)
                result = await asyncio.to_thread(
                    pair.act, state.id, confirm.version, "confirm"
                )
                if step == 1:
                    assert result.status == "failed"
                    assert (
                        list(stored(pair).values()) == [2]
                        and not room.props["spare"].content
                    )
                    return
            await clock.advance(1000)
            assert list(stored(pair).values()) == [step]
            room.lift("desk")
            pair.removed("desk")


async def test_phone_copy_requires_lift_and_return(tmp_path: Path) -> None:
    async with setup(tmp_path) as (room, pair, _, phone):
        state = pair.start(
            Start(reader_id=phone.reader_id, card_ids=(1,), method="phone")
        )
        pair.present("phone", room.place("phone", "blank").content)
        step = pair.status(state.id)
        with pytest.raises(ValueError):
            phone.phone(step.id, step.version, "blank")
        room.lift("phone")
        pair.removed("phone")
        with pytest.raises(ValueError):
            phone.phone(step.id, step.version - 1, "blank")
        phone.phone(step.id, step.version, "blank")
        assert not stored(pair)
        assert not pair.present("phone", room.place("phone", "blank").content)
        assert pair.status(state.id).status == "complete"
        assert step.tag_url and stored(pair) == {normalise_tag_id(step.tag_url): 1}
