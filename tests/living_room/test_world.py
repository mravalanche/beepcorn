# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
from uuid import uuid4

import pytest
from pydantic import ValidationError

from dev.living_room.clock import Clock
from dev.living_room.world import Action, Actor, Conflict, Gap, Physical, World


def world() -> World:
    return World(
        Clock(),
        [Actor(alias="desk", kind="reader"), Actor(alias="film", kind="card")],
        capacity=2,
        window=1,
    )


def present(room: World) -> Action:
    return Action(
        generation=room.generation,
        action_id=uuid4(),
        target="desk",
        version=room.actor("desk").version,
        command=Physical(op="present", card="film"),
    )


def test_atomic_admission_and_bounded_idempotency() -> None:
    room = world()
    before = room.snapshot()
    queue = asyncio.Queue[Action](maxsize=1)
    initial = present(room)
    receipt = room.admit(initial, queue.put_nowait)
    assert room.admit(initial, queue.put_nowait) == receipt
    assert queue.qsize() == 1 and receipt.version == 1
    for stale in (
        present(world()),
        initial.model_copy(update={"action_id": uuid4()}),
        initial.model_copy(update={"version": 1}),
    ):
        with pytest.raises(Conflict):
            room.admit(stale, queue.put_nowait)
    with pytest.raises(asyncio.QueueFull):
        room.admit(present(room), queue.put_nowait)
    assert room.sequence == 1 and room.actor("desk").version == 1
    assert queue.get_nowait() == initial
    room.admit(present(room), queue.put_nowait)
    with pytest.raises(Conflict):
        room.admit(initial, queue.put_nowait)
    assert before.actors[0].version == 0
    with pytest.raises(ValidationError):
        before.actors[0].version = 1  # pyright: ignore[reportAttributeAccessIssue]


@pytest.mark.anyio
async def test_event_chain_gap_and_wait() -> None:
    room = world()

    async def effect() -> None:
        await room.clock.sleep(0.005)
        room.emit("reader", "desk", "read", "observed")

    def enqueue(action: Action) -> None:
        room.clock.spawn(effect(), name="read")

    receipt = room.admit(present(room), enqueue)
    waiter = asyncio.create_task(room.wait(receipt.sequence))
    await room.clock.advance(5)
    (event,) = await waiter
    assert event.at_ms == 5 and event.parent == receipt.sequence
    with room.chain(event.sequence, request=1):
        room.emit("app", "desk", "scan", "ignored")
    assert [entry.request for entry in room.since(1)] == [None, 1]
    for cursor in (0, 4):
        with pytest.raises(Gap):
            room.since(cursor)
    await room.clock.close()


def test_untrusted_payloads_do_not_reach_evidence() -> None:
    room = world()
    action = present(room)
    for alias in ("https://example.test", "token-canary", str(uuid4())):
        with pytest.raises(ValueError, match="Unknown actor"):
            room.emit("app", alias, "scan", "failed")
    with pytest.raises(ValidationError):
        Action.model_validate(action.model_dump() | {"secret": "canary"})
    with pytest.raises(ValidationError):
        Action.model_validate(action.model_dump() | {"command": {"op": "sql"}})
    with pytest.raises(ValueError):
        room.admit(
            action.model_copy(update={"command": Physical(op="present", card="desk")}),
            lambda _: None,
        )
    room.admit(action, lambda _: None)
    assert str(action.action_id) not in room.since(0)[0].model_dump_json()
    assert "canary" not in repr(room.since(0))


@pytest.mark.anyio
async def test_deferred_effect_keeps_original_chain() -> None:
    room = world()

    def report() -> None:
        room.emit("app", "desk", "scan", "success")

    parent = room.emit("reader", "desk", "report", "observed")
    with room.chain(parent.sequence, request=7):
        room.clock.call_later(100, report)
    different = room.emit("reader", "desk", "lift", "observed")
    with room.chain(different.sequence, request=8):
        await room.clock.advance(100)
    (event,) = room.since(2)
    assert (event.parent, event.request) == (1, 7)
