# SPDX-License-Identifier: AGPL-3.0-only
"""Execute one validated script in a fresh, already seeded room."""

import asyncio
from typing import TYPE_CHECKING, Never

from dev.living_room import scenario as s
from dev.living_room.devices import Device, operate
from dev.living_room.household import Intent
from dev.living_room.metrics import Metrics
from dev.living_room.trace import Evidence, Frame, Reading, Trace, Value, reproduce

if TYPE_CHECKING:
    from dev.living_room.host import Room


class ReplayError(AssertionError):
    """Only share scenario aliases and allowlisted observations with callers."""

    def __init__(self, scenario: s.Scenario, step: int, reason: str):
        self.step = step
        self.seed = scenario.seed
        self.reason = reason
        self.command = reproduce(scenario.name, scenario.seed)
        super().__init__(
            f"{scenario.name} step {step}, seed {self.seed}: {reason}. {self.command}"
        )


class Interpreter:
    def __init__(self, room: "Room", scenario: s.Scenario):
        self.room = room
        self.scenario = scenario
        self.world = room.world
        self.clock = self.world.clock
        self.index = 0
        if (
            not room.ready
            or not room.household
            or scenario.fixture != room.plex.library.version
            or room.config.seed != scenario.seed
            or self.clock.now_ms != room.ready_ms
            or self.world.sequence != room.ready_sequence
            or self.clock.speed
            or self.world.faults.active
        ):
            raise ReplayError(scenario, 0, "Expected a fresh matching fixture")
        self.house = room.household
        self._frames: list[Frame] = []
        self._jobs: set[asyncio.Task[None]] = set()
        self._closed = False
        self._stepping = False
        self._ticks = 0
        self._evidence = Evidence(self.world)
        self._metrics = Metrics(room, self._evidence)

    @property
    def trace(self) -> Trace:
        return Trace(
            name=self.scenario.name,
            fixture=self.scenario.fixture,
            seed=self.scenario.seed,
            steps=tuple(self._frames),
            events=tuple(self._evidence.events),
        )

    @property
    def elapsed_ms(self) -> int:
        return self.clock.now_ms - self._evidence.epoch

    def _fail(self, reason: str) -> ReplayError:
        return ReplayError(self.scenario, self.index + 1, reason)

    async def _advance(self, end: int, *, once: bool = False) -> None:
        if end < self.clock.now_ms:
            raise self._fail("Virtual time moved backwards")
        # Inspect each timer so a short-lived state is visible even when
        # several transitions occur at the same virtual millisecond.
        while (due := self.clock.next_ms) is not None and due <= end:
            if self._ticks >= s.MAX_EVENTS:
                raise self._fail("Transition limit exceeded")
            self._ticks += 1
            await self.clock.step()
            self._evidence.check()
            if once:
                return
        if self.clock.now_ms < end:
            await self.clock.advance(end - self.clock.now_ms)

    async def _predicate(self, step: s.Predicate) -> Reading:
        while True:
            values = self._metrics.read()
            actual = values.get(step.metric)
            if (
                step.metric in values
                and type(actual) is type(step.equals)
                and actual == step.equals
            ):
                return Reading(metric=step.metric, value=actual)
            if not isinstance(step, s.Wait):
                self._mismatch(step.metric, step.equals, actual)
            limit = self._evidence.epoch + step.deadline_ms
            due = self.clock.next_ms
            if self.clock.now_ms >= limit and (due is None or due > limit):
                self._mismatch(step.metric, step.equals, actual)
            await self._advance(
                self._metrics.next_check(step, actual, limit), once=True
            )

    def _mismatch(self, key: str, expected: Value, actual: Value) -> Never:
        raise self._fail(f"{key} expected {expected!r}, observed {actual!r}")

    def _launch(self, action: Device | Intent, gate: str | None = None) -> None:
        async def apply() -> None:
            if gate:
                await self.clock.barrier(gate)
            if isinstance(action, Device):
                await operate(self.room, action)
            else:
                await self.house.execute(action)

        job = self.clock.spawn(apply(), name="scenario-command")
        self._jobs.add(job)
        job.add_done_callback(self._jobs.discard)

    async def _execute(self, step: s.Step) -> Reading | None:
        if isinstance(step, s.Predicate):
            return await self._predicate(step)
        if isinstance(step, s.Count):
            count = self._metrics.count(step)
            key = f"{step.target}.{step.action}"
            if count != step.equals:
                self._mismatch(key, step.equals, count)
            return Reading(metric=key, value=count)
        if isinstance(step, s.Advance):
            await self._advance(self.clock.now_ms + step.ms)
        elif isinstance(step, s.Group):
            for member in step.actions:
                admission = self.world.emit("scenario", "app", "request", "accepted")
                with self.world.chain(admission.sequence):
                    self._launch(member.action, "group-" + member.barrier)
            await self.clock.settle()
            for gate in step.release:
                self.clock.release("group-" + gate)
                # Advance to acknowledgement or a parked operation, never
                # await an entire delayed scan before releasing its competitor.
                await self.clock.settle()
        elif isinstance(step, s.Local) and step.op == "restart_app":
            await self.room.restart_app()
        else:
            self._launch(step)
        return None

    def _finish(self) -> None:
        try:
            self.world.faults.verify()
        except AssertionError:
            raise self._fail("Unconsumed required fault or parked barrier") from None
        self.world.faults.clear()
        tasks = self.clock.task_names
        if (
            self._jobs
            or len(set(tasks)) != len(tasks)
            or set(tasks) - {"catalogue", "ha-bus"}
            or (
                self.room.bus.ready
                and ("ha-bus" not in tasks or not self.room.peer.entities_connected)
            )
        ):
            raise self._fail("Unfinished work or inconsistent subscriptions")

    async def _step(self, step: s.Step) -> None:
        if self.room.world is not self.world or self.clock.speed:
            raise self._fail("Room generation or clock ownership changed")
        await self.clock.settle()
        await self._advance(self._evidence.epoch + step.at_ms)
        entry = self.world.emit(
            "scenario", "app", "step", "accepted", revision=self.index + 1
        )
        with self.world.chain(entry.sequence):
            measured = await self._execute(step)
            await self.clock.settle()
            if self.index + 1 == len(self.scenario.steps):
                self._finish()
        self._evidence.check()
        self._frames.append(
            Frame(
                step=self.index + 1,
                op=step.op,
                at_ms=self.elapsed_ms,
                cursor=len(self._evidence.events),
                measured=measured,
                changes=self._metrics.changes(self._metrics.read()),
            )
        )
        self.index += 1

    async def step(self) -> bool:
        """Settle one step. Return whether more steps are available."""
        if self.index == len(self.scenario.steps):
            return False
        if self._stepping or self._closed:
            raise self._fail("Interpreter unavailable")
        self._stepping = True
        step = self.scenario.steps[self.index]
        try:
            async with asyncio.timeout(30):
                await self._step(step)
        except (asyncio.CancelledError, ReplayError):
            await self.close()
            raise
        except Exception as error:  # noqa: BLE001 - never publish provider payloads
            await self.close()
            raise self._fail(f"{step.op} failed ({type(error).__name__})") from None
        finally:
            self._stepping = False
        if self.index == len(self.scenario.steps):
            await self.close()
            return False
        return True

    async def run(self) -> Trace:
        while await self.step():
            pass
        return self.trace

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._evidence.close()
        self._metrics.close()
        for task in self._jobs:
            task.cancel()
        await asyncio.gather(*self._jobs, return_exceptions=True)
        self.world.faults.clear()
