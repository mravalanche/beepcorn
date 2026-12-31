# SPDX-License-Identifier: AGPL-3.0-only
"""Authenticated room controls. The gateway never forwards these to Beepcorn."""

import asyncio
from collections.abc import AsyncGenerator
from typing import TYPE_CHECKING, Annotated, Literal
from uuid import UUID

from fastapi import Depends, FastAPI, Request, Response
from pydantic import Field
from starlette.responses import StreamingResponse

from beepcorn.plex_playback import PlaybackError
from dev.living_room.access import API, error
from dev.living_room.devices import Device, operate
from dev.living_room.projection import Projection, project
from dev.living_room.world import (
    Action,
    Advance,
    Conflict,
    Event,
    Gap,
    Record,
    Reset,
    Snapshot,
    Speed,
    World,
)

if TYPE_CHECKING:
    from dev.living_room.host import Room


class Operation(Record):
    device: Device = Field(discriminator="op")


BACKLOG = 256


class View(Snapshot):
    epoch: int
    fixture: Literal["clean", "family"]
    speed: int
    projection: Projection
    events: tuple[Event, ...]


def physical(action: Action) -> Device | None:
    """Translate one validated public command to the shared semantic operation."""
    target, cmd = action.target, action.command
    body = cmd.model_dump()
    match cmd.op:
        case "speed" | "step" | "advance":
            if target != "clock":
                raise ValueError("Expected clock")
            return None
        case "reset" | "restart_app":
            if target != "app":
                raise ValueError("Expected app")
            return None
        case "report" | "lift" | "rescan" | "present" | "phone" | "substitute":
            body["reader"] = target
        case "connect" | "disconnect":
            body["target"] = target
        case "fault" | "clear":
            body.update(target=target, at_ms=0)
            if cmd.op == "fault":
                body["expires_ms"] = body.pop("ttl_ms")
        case "inventory" | "release":
            if target != ("plex" if cmd.op == "inventory" else "app"):
                raise ValueError("Wrong target")
            body["at_ms"] = 0
        case _:
            body["room"] = target
            if cmd.op not in ("pause", "buffer", "resume", "restart", "stop"):
                body["at_ms"] = 0
    return Operation.model_validate({"device": body}).device


class Controls:
    def __init__(self, room: "Room"):
        self.room = room
        self.pending: set[asyncio.Task[None]] = set()
        self.streams = 0

    def enqueue(self, action: Action) -> None:
        if len(self.pending) >= 64:
            raise asyncio.QueueFull
        device = physical(action)
        world = self.room.world
        work = self._execute(action, world, self.room.epoch, device)
        if device is None:
            # Time and lifecycle commands must not wait for their own completion.
            task = asyncio.create_task(work)
        else:
            task = world.clock.spawn(work, name="control")
        self.pending.add(task)
        task.add_done_callback(self.pending.discard)
        self.room.recorder.control(action, device)

    async def close(self) -> None:
        jobs = self.pending.difference({asyncio.current_task()})
        for job in jobs:
            job.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)

    async def _execute(
        self, action: Action, world: World, epoch: int, device: Device | None
    ) -> None:
        target = action.target
        cmd = action.command
        if (
            world is not self.room.world
            or epoch != self.room.epoch
            or not self.room.ready
        ):
            world.emit("control", target, cmd.op, "stale")
            return
        try:
            if device:
                await operate(self.room, device)
            elif isinstance(cmd, Advance):
                await world.clock.advance(cmd.ms)
            elif isinstance(cmd, Speed):
                await world.clock.set_speed(cmd.value)
            elif isinstance(cmd, Reset):
                await self.room.reset(cmd.fixture)
            elif cmd.op == "step":
                await world.clock.step()
            elif cmd.op == "restart_app":
                await self.room.restart_app()
            else:
                raise ValueError("Invalid action")
        except (ValueError, PlaybackError, KeyError, OSError, RuntimeError):
            world.emit("control", target, cmd.op, "failed")
        else:
            world.emit("control", target, cmd.op, "applied")


async def changes(
    room: "Room", generation: UUID, cursor: int
) -> AsyncGenerator[bytes, None]:
    world = room.world
    epoch = room.epoch
    while generation == room.world.generation and room.ready and epoch == room.epoch:
        try:
            async with asyncio.timeout(10):
                events = await world.wait(cursor)
            if len(events) > BACKLOG:
                break
        except Gap:
            break
        except TimeoutError:
            yield b": heartbeat\n\n"
            continue
        for event in events:
            if world is not room.world or epoch != room.epoch:
                break
            cursor = event.sequence
            yield f"id: {cursor}\nevent: change\ndata: {event.model_dump_json()}\n\n".encode()
    yield b"event: gap\ndata: {}\n\n"


def install(host: FastAPI, room: "Room") -> None:
    @host.get(API + "/snapshot")
    async def snapshot() -> Response:
        if not room.ready:
            return error(503)
        world = room.world
        view = View(
            **world.snapshot().model_dump(),
            epoch=room.epoch,
            fixture=room.config.fixture,
            speed=world.clock.speed,
            projection=project(room),
            events=world.recent(BACKLOG),
        )
        return Response(
            view.model_dump_json(by_alias=True), media_type="application/json"
        )

    @host.post(API + "/actions")
    async def actions(request: Request) -> Response:
        if not room.ready:
            return error(503)
        try:
            if room.workbench and room.workbench.blocked:
                return error(409)
            action = Action.model_validate_json(await request.body())
            receipt = room.world.admit(action, room.controls.enqueue)
        except Conflict:
            return error(409)
        except (ValueError, RecursionError):
            return error(422)
        except (asyncio.QueueFull, RuntimeError):
            return error(429)
        return Response(
            receipt.model_dump_json(), status_code=202, media_type="application/json"
        )

    async def stream_slot() -> AsyncGenerator[bool, None]:
        # Keep the reservation through response shutdown, even if headers never arrive.
        if room.controls.streams >= 16:
            yield False
            return
        room.controls.streams += 1
        try:
            yield True
        finally:
            room.controls.streams -= 1

    @host.get(API + "/events")
    async def events(
        request: Request,
        generation: UUID,
        admitted: Annotated[bool, Depends(stream_slot, scope="request")],
        cursor: int = 0,
    ) -> Response:
        if not room.ready:
            return error(503)
        if not admitted:
            return error(429)
        previous = request.headers.get("last-event-id")
        if previous is not None:
            if not previous.isascii() or not previous.isdecimal() or len(previous) > 18:
                return error(422)
            cursor = int(previous)

        async def authorised() -> AsyncGenerator[bytes, None]:
            yield b": connected\n\n"
            async for chunk in room.access.stream(
                request, changes(room, generation, cursor)
            ):
                yield chunk

        return StreamingResponse(
            authorised(),
            media_type="text/event-stream",
            headers={"X-Accel-Buffering": "no"},
        )
