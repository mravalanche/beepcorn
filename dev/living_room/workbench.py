# SPDX-License-Identifier: AGPL-3.0-only
"""Private in-memory workbench. Imported documents cannot choose an execution target."""

import asyncio
from contextvars import ContextVar
from typing import TYPE_CHECKING

from fastapi import FastAPI, Request, Response

from dev.living_room import scenario as s
from dev.living_room.access import API, error
from dev.living_room.interpreter import Interpreter, ReplayError
from dev.living_room.recording import Preview, Status, preview
from dev.living_room.trace import Divergence, Trace
from dev.living_room.vocabulary import Alias, Record

if TYPE_CHECKING:
    from dev.living_room.host import Room

PATH = API + "/scenarios"


class Report(Record):
    revision: int
    presets: tuple[Preview, ...]
    recording: Status
    selected: Preview | None
    index: int
    replaying: bool
    complete: bool
    failure: str | None
    divergence: Divergence | None


class Name(Record):
    name: Alias


class Confirm(Record):
    revision: int
    confirm: bool


def encoded(script: s.Scenario) -> bytes:
    raw = script.model_dump_json(exclude_defaults=True).encode()
    if len(raw) > s.MAX_BYTES:
        raise ValueError("Export exceeds limit")
    return raw


class Workbench:
    def __init__(self, room: "Room"):
        from dev.living_room.trace import presets

        self.room = room
        self.revision = 0
        self.presets = presets()
        self.previews = tuple(
            preview(encoded(script)) for script in self.presets.values()
        )
        self.selected: s.Scenario | None = None
        self.replay: Interpreter | None = None
        self.baseline: Trace | None = None
        self.index = 0
        self.complete = False
        self.failure: str | None = None
        self.divergence: Divergence | None = None
        self.lock = asyncio.Lock()
        self._internal = ContextVar("workbench", default=False)

    @property
    def blocked(self) -> bool:
        return (
            self.lock.locked() or self.replay is not None
        ) and not self._internal.get()

    def status(self) -> Response:
        report = Report(
            revision=self.revision,
            presets=self.previews,
            recording=self.room.recorder.status,
            selected=preview(encoded(self.selected)) if self.selected else None,
            index=self.index,
            complete=self.complete,
            replaying=self.replay is not None,
            failure=self.failure,
            divergence=self.divergence,
        )
        return Response(report.model_dump_json(), media_type="application/json")

    async def abort(self) -> None:
        if self.replay:
            await self.replay.close()
            self.replay = None

    def _select(self, script: s.Scenario | None) -> None:
        self.revision += 1
        if self.selected != script:
            self.baseline = None
        self.selected = script
        self.index = 0
        self.complete = False
        self.failure = None
        self.divergence = None

    async def change(self, operation: str, raw: bytes) -> Response:
        room = self.room
        if self.lock.locked() or not room.ready:
            return error(409)
        async with self.lock:
            token = self._internal.set(True)
            try:
                return await self._change(operation, raw)
            except (ValueError, KeyError, RecursionError):
                return error(422)
            except (RuntimeError, OSError, TimeoutError):
                return error(409)
            finally:
                self._internal.reset(token)

    async def _change(self, op: str, raw: bytes) -> Response:
        room = self.room
        tape = room.recorder
        if op in ("stop", "run", "step", "abort"):
            Record.model_validate_json(raw)
        if self.replay:
            player = self.replay
            if op == "abort":
                await self.abort()
            elif op in ("step", "run"):
                try:
                    if op == "run":
                        async with asyncio.timeout(40):
                            result = await player.run()
                    elif not await player.step():
                        result = player.trace
                    else:
                        result = None
                    self.index = player.index
                    if result:
                        if self.baseline:
                            self.divergence = self.baseline.diff(result)
                        else:
                            self.baseline = result
                        self.complete = True
                        await self.abort()
                except ReplayError as exc:
                    self.index = player.index
                    self.failure = str(exc)
                    await self.abort()
                except BaseException:
                    await self.abort()
                    raise
            else:
                return error(409)
        elif tape.active:
            if op == "stop":
                if not tape.stop().incomplete:
                    self._select(tape.export())
            elif op == "expect":
                predicate = s.Expect.model_validate(
                    {"op": "expect", "at_ms": 0, **safely_read(raw)}
                )
                tape.add(predicate)
            else:
                return error(409)
        elif op == "record":
            tape.start(Name.model_validate_json(raw).name)
            self._select(None)
        elif op == "select":
            self._select(self.presets[Name.model_validate_json(raw).name])
        elif op == "import":
            script = s.parse_scenario(raw)
            encoded(script)
            self._select(script)
        elif op == "begin" and self.selected:
            consent = Confirm.model_validate_json(raw)
            if not consent.confirm:
                return error(422)
            if consent.revision != self.revision:
                return error(409)
            script = self.selected
            self._select(script)
            await room.reset(
                "family" if script.fixture == "family@1" else "clean", seed=script.seed
            )
            self.replay = Interpreter(room, script)
        else:
            return error(409)
        return self.status()


class Expectation(Record):
    metric: str
    equals: int | bool | str | None


def safely_read(raw: bytes) -> dict:
    return Expectation.model_validate_json(raw).model_dump()


def install(host: FastAPI, room: "Room") -> None:
    desk = room.workbench = Workbench(room)

    @host.get(PATH)
    async def status() -> Response:
        return desk.status()

    @host.get(PATH + "/export")
    async def export(revision: int) -> Response:
        if revision != desk.revision or not desk.selected or room.recorder.active:
            return error(409)
        return Response(
            encoded(desk.selected),
            media_type="application/json",
            headers={
                "Content-Disposition": 'attachment; filename="beepcorn-scenario.json"'
            },
        )

    @host.post(PATH + "/{operation}")
    async def change(operation: str, request: Request) -> Response:
        return await desk.change(operation, await request.body())
