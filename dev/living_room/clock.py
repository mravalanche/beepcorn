# SPDX-License-Identifier: AGPL-3.0-only
"""One event-loop writer. All public durations except sleep and timeout are ms."""

import asyncio
import heapq
import math
import random
from collections import defaultdict
from collections.abc import AsyncIterator, Callable, Coroutine, Iterator
from contextlib import asynccontextmanager, contextmanager
from contextvars import Context, copy_context
from dataclasses import dataclass, field
from itertools import count
from typing import Any, Literal


@dataclass(order=True, slots=True)
class Timer:
    due: int
    sequence: int
    callback: Callable[[], None] | None = field(compare=False)

    context: Context | None = field(default_factory=copy_context, compare=False)

    def cancel(self) -> None:
        self.callback = None
        self.context = None


def _milliseconds(seconds: float) -> int:
    if not math.isfinite(seconds) or seconds < 0:
        raise ValueError("Invalid duration")
    # Reversing ms / 1000 can overshoot an integer by one floating-point step.
    nearest = round(seconds * 1000)
    return nearest if nearest / 1000 == seconds else math.ceil(seconds * 1000)


class Clock:
    """Process each transition to quiescence before the next, even at a tie.

    Spawned consumers must park explicitly while awaiting a future transition.
    Real I/O still has to acknowledge delivery within the watchdog.
    """

    def __init__(self, seed: int = 27, *, now_ms: int = 0, limit: int = 50_000):
        if type(now_ms) is not int or now_ms < 0 or limit < 1:
            raise ValueError("Invalid clock bounds")
        self.now_ms = now_ms
        self.limit = limit
        self.selection = random.Random(f"selection-{seed}")
        self.delays = random.Random(f"devices-{seed}")
        self.retry = random.Random(f"retry-{seed}")
        self._queue: list[Timer] = []
        self._sequence = count()
        self._writer = asyncio.Lock()
        self._tasks: set[asyncio.Task[Any]] = set()
        self._parked: dict[asyncio.Task[Any], str] = {}
        self._barriers: dict[str, list[Callable[[], None]]] = defaultdict(list)
        self._changed = asyncio.Event()
        self._errors: list[BaseException] = []
        self._closed = False
        self._ticker: asyncio.Task[None] | None = None
        self.speed = 0

    @property
    def task_names(self) -> tuple[str, ...]:
        return tuple(sorted(task.get_name() for task in self._tasks if not task.done()))

    def monotonic(self) -> float:
        return self.now_ms / 1000

    def _prune(self) -> None:
        while self._queue and self._queue[0].callback is None:
            heapq.heappop(self._queue)

    @property
    def next_ms(self) -> int | None:
        self._prune()
        return self._queue[0].due if self._queue else None

    @property
    def parked(self) -> tuple[str, ...]:
        return tuple(self._parked.values())

    def call_later(self, ms: int, callback: Callable[[], None]) -> Timer:
        if type(ms) is not int or ms < 0:
            raise ValueError("Expected non-negative milliseconds")
        if self._closed:
            raise RuntimeError("Clock closed")
        if len(self._queue) >= self.limit:
            self._queue = [timer for timer in self._queue if timer.callback is not None]
            heapq.heapify(self._queue)
            if len(self._queue) >= self.limit:
                raise RuntimeError("Timer capacity reached")
        timer = Timer(self.now_ms + ms, next(self._sequence), callback)
        heapq.heappush(self._queue, timer)
        return timer

    def spawn[T](self, work: Coroutine[Any, Any, T], *, name: str) -> asyncio.Task[T]:
        if self._closed or len(self._tasks) >= self.limit:
            work.close()
            raise RuntimeError("Clock unavailable")
        task = asyncio.create_task(work, name=name)
        self._tasks.add(task)
        task.add_done_callback(self._done)
        return task

    def _done(self, task: asyncio.Task[Any]) -> None:
        self._tasks.discard(task)
        if not task.cancelled() and (error := task.exception()):
            self._errors.append(error)
        self._changed.set()

    @contextmanager
    def adopt(self) -> Iterator[None]:
        """Track external work until it leaves the room, without owning its result."""
        task = asyncio.current_task()
        assert task
        if task in self._tasks:
            # Replayed requests already belong to a longer-lived scenario task.
            yield
            return
        if self._closed or len(self._tasks) >= self.limit:
            raise RuntimeError("Clock unavailable")
        self._tasks.add(task)
        try:
            yield
        finally:
            self._tasks.discard(task)
            self._changed.set()

    @asynccontextmanager
    async def park(self, name: str) -> AsyncIterator[Callable[[], None]]:
        """Wake synchronously at delivery, before resolving the consumer future."""
        task = asyncio.current_task()
        assert task
        if task in self._parked:
            raise RuntimeError("Already parked")
        self._parked[task] = name
        self._changed.set()

        def wake() -> None:
            self._parked.pop(task, None)

        try:
            yield wake
        finally:
            wake()

    async def _wait(self, name: str, delay: int | None) -> None:
        event = asyncio.Event()
        async with self.park(name) as wake:

            def deliver() -> None:
                wake()
                event.set()

            timer = self.call_later(delay, deliver) if delay is not None else None
            if timer is None:
                self._barriers[name].append(deliver)
            try:
                await event.wait()
            finally:
                if timer:
                    timer.cancel()
                elif deliver in self._barriers.get(name, ()):
                    self._barriers[name].remove(deliver)
                    if not self._barriers[name]:
                        del self._barriers[name]

    async def sleep(self, seconds: float) -> None:
        ms = _milliseconds(seconds)
        await self._wait(f"until-{self.now_ms + ms}", ms)

    async def barrier(self, name: str) -> None:
        await self._wait(name, None)

    def release(self, name: str) -> None:
        if name not in self._barriers:
            raise ValueError("No waiter at barrier")
        for deliver in self._barriers.pop(name):
            deliver()

    @asynccontextmanager
    async def timeout(self, seconds: float) -> AsyncIterator[None]:
        task = asyncio.current_task()
        assert task
        cancellations = task.cancelling()
        expired = False

        def expire() -> None:
            nonlocal expired
            expired = True
            self._parked.pop(task, None)
            task.cancel()

        timer = self.call_later(_milliseconds(seconds), expire)
        try:
            yield
        except asyncio.CancelledError as exc:
            if expired and task.cancelling() == cancellations + 1:
                raise TimeoutError from exc
            raise
        else:
            if expired:
                raise TimeoutError
        finally:
            timer.cancel()
            if expired:
                task.uncancel()

    async def settle(self) -> None:
        async with asyncio.timeout(10):
            while self._tasks.difference(self._parked):
                self._changed.clear()
                await self._changed.wait()
            if self._errors:
                raise self._errors.pop(0)

    async def advance(self, ms: int) -> None:
        if type(ms) is not int or ms < 0:
            raise ValueError("Expected non-negative milliseconds")
        await self._drain(ms)

    async def step(self) -> None:
        await self._drain(None)

    async def _drain(self, ms: int | None) -> None:
        async with self._writer:
            if self._closed:
                raise RuntimeError("Clock closed")
            await self.settle()
            end = self.now_ms + ms if ms is not None else self.next_ms
            if end is None:
                return
            processed = 0
            while (due := self.next_ms) is not None and due <= end:
                if processed >= self.limit:
                    raise RuntimeError("Transition limit reached")
                self.now_ms = due
                timer = heapq.heappop(self._queue)
                callback, context = timer.callback, timer.context
                timer.cancel()
                assert callback is not None and context is not None
                context.run(callback)
                processed += 1
                await self.settle()
                if ms is None:
                    return
            self.now_ms = end

    async def set_speed(self, speed: Literal[0, 1, 10, 60, 600]) -> None:
        if type(speed) is not int or speed not in (0, 1, 10, 60, 600):
            raise ValueError("Invalid speed")
        if self._ticker:
            self._ticker.cancel()
            ticker, self._ticker = self._ticker, None
            await asyncio.gather(ticker, return_exceptions=True)
            if not ticker.cancelled() and (error := ticker.exception()):
                self._errors.append(error)
        self.speed = speed
        if speed:
            self._ticker = asyncio.create_task(self._tick(speed))

    async def _tick(self, speed: int) -> None:
        loop = asyncio.get_running_loop()
        last = int(loop.time() * 1000)
        while True:
            await asyncio.sleep(0.05)
            now = int(loop.time() * 1000)
            await self.advance((now - last) * speed)
            last = now

    async def close(self) -> None:
        await self.set_speed(0)
        self._closed = True
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._queue.clear()
        await self.settle()


class DestinationLock(asyncio.Lock):
    """Account for FIFO contention without advancing past a newly released waiter."""

    def __init__(self, clock: Clock):
        super().__init__()
        self.clock = clock
        self.waiting: list[Callable[[], None]] = []

    async def acquire(self) -> Literal[True]:
        async with self.clock.park("destination-lock") as wake:
            self.waiting.append(wake)
            try:
                await super().acquire()
                return True
            finally:
                self.waiting.remove(wake)
                if not self.locked() and self.waiting:
                    self.waiting[0]()

    def release(self) -> None:
        super().release()
        if self.waiting:
            self.waiting[0]()
