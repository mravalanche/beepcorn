# SPDX-License-Identifier: AGPL-3.0-only
"""Explicit Linux room-container profile. The launcher also runs R1–R6."""

import argparse
import asyncio
import json
import os
import random
import sys
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from sqlalchemy import func, select

from beepcorn.catalogue import catalogue_items
from dev.living_room import RoomConfig
from dev.living_room.control import BACKLOG
from dev.living_room.host import Room, create_host
from dev.living_room.interpreter import Interpreter, ReplayError
from dev.living_room.runner import ATLAS
from dev.living_room.scenario import Group, Remote, Scenario, Seek, parse_scenario
from dev.living_room.trace import Trace

DAY_MS = 86_400_000
LIMIT_SECONDS = 900


def _actions(rng: random.Random, room: str, reader: str, card: str) -> list[dict]:
    def button(op: str) -> dict:
        return {"op": op, "reader": reader}

    def remote(op: str) -> dict:
        return {"op": op, "room": room}

    present = button("present") | {"card": card}
    # Keep a partial episode for the next session, but let the film end
    # naturally. Neither test needs to edit progress or replenish the series.
    finish = (
        remote("seek") | {"position_ms": 5_398_000}
        if card == "film"
        else remote("stop")
    )
    return [
        present,
        button("report"),
        button("report"),
        button("report"),
        button("rescan"),
        button("report"),
        button("rescan"),
        button("report"),
        remote("pause"),
        remote("seek") | {"position_ms": rng.randint(10_000, 600_000)},
        remote("resume"),
        button("report"),
        remote("stop"),
        button("lift"),
        {"op": "disconnect", "target": reader},
        {"op": "connect", "target": reader},
        button("present") | {"card": "unknown" if room == "lounge" else "blank"},
        button("report"),
        button("lift"),
        present,
        button("rescan"),
        button("rescan"),
        button("report"),
        button("lift"),
        finish,
    ]


def plan(seed: int, *, batches: int = 20, duration_ms: int = DAY_MS) -> Scenario:
    rng = random.Random(seed)
    steps: list[dict] = [{"at_ms": 0, "op": "refresh"}]
    for batch in range(batches):
        now = batch * duration_ms // batches
        lounge = rng.choice(("desk", "hall"))
        readers = [lounge, "den"]
        cards = ["film", "series"]
        rng.shuffle(cards)
        tracks = [
            _actions(rng, "lounge", lounge, cards[0]),
            _actions(rng, "study", "den", cards[1]),
        ]
        members = [
            {"barrier": reader, "action": actions.pop(0)}
            for reader, actions in zip(readers, tracks, strict=True)
        ]
        rng.shuffle(readers)
        steps.append(
            {"at_ms": now, "op": "group", "actions": members, "release": readers}
        )
        for room, reader in (("lounge", lounge), ("study", "den")):
            steps.append(
                {
                    "at_ms": now,
                    "op": "expect",
                    "metric": room + ".verified_profile",
                    "equals": "sam" if reader == "hall" else "alex",
                }
            )
        for pair in zip(*tracks, strict=True):
            for action in rng.sample(pair, 2):
                now += rng.randint(10, 100)
                if action.get("card") == "unknown":
                    steps.append(
                        {
                            "at_ms": now,
                            "op": "fault",
                            "target": lounge,
                            "on": "read",
                            "effect": "fail",
                        }
                    )
                steps.append({"at_ms": now, **action})
        for room in ("lounge", "study"):
            for metric, value in (("status", "idle"), ("starts", 2 * (batch + 1))):
                steps.append(
                    {
                        "at_ms": now + 2000,
                        "op": "expect",
                        "metric": room + "." + metric,
                        "equals": value,
                    }
                )
        steps.append(
            {"at_ms": (batch + 1) * duration_ms // batches, "op": "restart_app"}
        )
    return parse_scenario(
        json.dumps(
            {
                "version": 1,
                "name": "extended",
                "fixture": "family@1",
                "seed": seed,
                "steps": steps,
            }
        )
    )


@dataclass(frozen=True)
class Sample:
    tasks: int
    sockets: int
    rss_kib: int


def sample() -> Sample:
    sockets = 0
    for entry in Path("/proc/self/fd").iterdir():
        try:
            sockets += os.readlink(entry).startswith("socket:[")
        except FileNotFoundError:
            continue  # The directory iterator itself is closed.
    pages = int(Path("/proc/self/statm").read_text().split()[1])
    return Sample(
        len(asyncio.all_tasks()), sockets, pages * os.sysconf("SC_PAGE_SIZE") // 1024
    )


@dataclass
class Report:
    before: Sample
    checkpoints: list[Sample]
    cold_start_s: float = 0
    ready_s: float = 0
    refresh_s: float = 0
    refreshes: int = 0
    titles: int = 0
    interactions: int = 0
    restarts: int = 0
    peak_streams: int = 0
    peak_backlog: int = 0
    virtual_ms: int = 0
    events: int = 0
    elapsed_s: float = 0
    cpu_s: float = 0
    peak_batch_cpu_percent: float = 0
    peak_rss_kib: int = 0
    after: Sample | None = None

    def check_budget(self, script: Scenario) -> None:
        # Linux x86-64 Python 3.12.16, seed 27 × 2: 23.9 s wall, 24 s CPU,
        # 0.98 s ready, 0.32 s refresh, 191 MiB process peak, +31 MiB after
        # ready. The second run retains the first bounded trace for comparison.
        # Leave headroom for slower machines. Investigate before raising limits.
        ready = self.checkpoints[0]
        growth = max(point.rss_kib for point in self.checkpoints) - ready.rss_kib
        for name, actual, limit in (
            ("wall seconds", self.elapsed_s, 120),
            ("CPU seconds", self.cpu_s, 90),
            ("ready seconds", self.ready_s, 15),
            ("refresh seconds", self.refresh_s, 5),
            ("process peak KiB", self.peak_rss_kib, 288 * 1024),
            ("resident growth KiB", growth, 64 * 1024),
        ):
            if actual > limit:
                raise ReplayError(
                    script,
                    len(script.steps),
                    f"Exceeded {name} budget ({actual} > {limit})",
                )


def _title_count(room: Room) -> int:
    if not room.app:
        raise AssertionError("No active household")
    with room.app.state.database.connect() as db:
        count = db.scalar(
            select(func.count())
            .select_from(catalogue_items)
            .where(catalogue_items.c.missing.is_(False))
        )
    return count


async def _drive(runner: Interpreter, report: Report, titles: int) -> Trace:
    room = runner.room
    script = runner.scenario
    wall, cpu = time.perf_counter(), time.process_time()
    pages = 0
    last_restart = 0
    for number, step in enumerate(script.steps, 1):
        cursor = room.world.sequence
        controls: list[tuple[str, str]] = []
        if step.op == "rescan":
            destination = "study" if step.reader == "den" else "lounge"
            stream = room.sessions.current(destination)
            if not stream:
                raise ReplayError(script, number, "Rescan lost its stream")
            controls.append(
                (destination, "pause" if stream.status == "playing" else "resume")
            )
        elif isinstance(step, (Remote, Seek)):
            controls.append((step.room, "end" if step.op == "stop" else step.op))
        start = time.perf_counter()
        await runner.step()
        events = room.world.since(cursor)
        report.peak_backlog = max(report.peak_backlog, len(events))
        if report.peak_backlog > BACKLOG:
            raise ReplayError(script, number, "Step exceeded live stream backlog")
        delivered = sum(
            e.action == "catalogue" and e.outcome == "delivered" for e in events
        )
        streams = sum(
            room.sessions.current(key) is not None for key in ("lounge", "study")
        )
        report.peak_streams = max(report.peak_streams, streams)
        expected = []
        if isinstance(step, Group):
            expected = ["lounge", "study"]
            report.interactions += len(step.actions)
        elif step.op == "refresh":
            report.refresh_s = time.perf_counter() - start
            report.titles = _title_count(room)
            pages = delivered
            if not pages or report.titles != titles:
                raise ReplayError(script, number, "Incomplete catalogue refresh")
            report.refreshes += 1
        elif step.op == "restart_app":
            report.restarts += 1
            scheduled = (step.at_ms - last_restart) // 3_600_000
            if delivered != scheduled * pages or _title_count(room) != titles:
                raise ReplayError(script, number, "Incomplete scheduled refresh")
            report.refreshes += scheduled
            last_restart = step.at_ms
            end, used = time.perf_counter(), time.process_time()
            report.peak_batch_cpu_percent = max(
                report.peak_batch_cpu_percent, 100 * (used - cpu) / (end - wall)
            )
            wall, cpu = end, used
            snapshot = sample()
            report.checkpoints.append(snapshot)
            initial = report.checkpoints[0]
            if (
                streams
                or room.controls.pending
                or room.controls.streams
                or room.world.clock.task_names != ("catalogue", "ha-bus")
                or len(room.world.clock.parked) != 2
                or room.world.clock.next_ms != room.world.clock.now_ms + 3_600_000
                or not room.peer.entities_connected
                or not room.bus.ready
                or room.peer.entity_subscriptions != 1 + report.restarts
                or room.peer.tag_subscriptions != 1 + report.restarts
                or snapshot.tasks > initial.tasks
                or snapshot.sockets > initial.sockets
            ):
                raise ReplayError(
                    script, number, "Restart leaked work or lost subscriptions"
                )
        elif step.op not in ("expect", "fault"):
            report.interactions += 1
            if step.op == "present" and step.card in ("film", "series"):
                expected = ["study" if step.reader == "den" else "lounge"]
        attempts = sorted(
            e.target
            for e in events
            if e.source == "plex" and e.action == "start" and e.outcome == "attempt"
        )
        if attempts != expected:
            raise ReplayError(script, number, "Unexpected Plex start command order")
        applied = [
            (e.target, e.action)
            for e in events
            if e.source == "plex"
            and (
                e.action in ("pause", "resume", "seek", "restart")
                or (e.action == "end" and e.outcome != "completed")
            )
        ]
        if applied != controls:
            raise ReplayError(script, number, "Unexpected Plex control command")
    report.virtual_ms = runner.elapsed_ms
    trace = runner.trace
    report.events = len(trace.events)
    return trace


async def trial(
    script: Scenario, atlas: Path, *, titles: int = 10_000
) -> tuple[Report, Trace]:
    import resource

    started = time.perf_counter()
    cpu = time.process_time()
    tasks = asyncio.all_tasks()
    report = Report(sample(), [])
    runner = None
    try:
        async with (
            asyncio.timeout(LIMIT_SECONDS),
            _host(script, atlas, started, report) as room,
        ):
            # Expand only the simulated Plex inventory. The real household
            # must discover all additional titles via its sync endpoint.
            library = room.plex.library
            library.film_count = titles - library.count("2")
            runner = Interpreter(room, script)
            try:
                trace = await _drive(runner, report, titles)
            finally:
                await runner.close()
    except TimeoutError:
        number = min(len(script.steps), runner.index + 1) if runner else 0
        raise ReplayError(script, number, "Real-time watchdog expired") from None
    report.after = sample()
    if asyncio.all_tasks() - tasks or report.after.sockets > report.before.sockets:
        raise ReplayError(script, len(script.steps), "Leaked task or socket")
    report.elapsed_s = time.perf_counter() - started
    report.cpu_s = time.process_time() - cpu
    report.peak_rss_kib = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return report, trace


@asynccontextmanager
async def _host(
    script: Scenario, atlas: Path, started: float, report: Report
) -> AsyncIterator[Room]:
    with TemporaryDirectory() as directory:
        room = Room(RoomConfig(Path(directory), "family", script.seed), atlas)
        host = create_host(room)
        report.cold_start_s = time.perf_counter() - started
        async with host.router.lifespan_context(host):
            report.ready_s = time.perf_counter() - started
            report.checkpoints.append(sample())
            yield room
        if room.world.clock.task_names or room.peer.entities_connected:
            raise ReplayError(script, len(script.steps), "Leaked device work")


def failure(script: Scenario, error: ReplayError) -> dict:
    prefix = script.steps[: error.step]
    begin = max(
        (i for i, step in enumerate(prefix) if isinstance(step, Group)), default=0
    )
    return {
        "fixture": script.fixture,
        "seed": script.seed,
        "step": error.step,
        "reason": error.reason,
        "order": [step.model_dump(mode="json") for step in prefix[begin:]],
        "command": f"./scripts/living-room test --suite resilience --seed {script.seed} --repeat 2",
    }


async def repeat(script: Scenario, times: int, atlas: Path) -> None:
    first = None
    for index in range(times):
        report, trace = await trial(script, atlas)
        print(
            json.dumps(
                {
                    "run": index + 1,
                    "seed": script.seed,
                    "fixture": script.fixture,
                    "platform": [
                        os.uname().sysname,
                        os.uname().machine,
                        sys.version.split()[0],
                    ],
                    **asdict(report),
                }
            ),
            flush=True,
        )
        report.check_budget(script)
        if first is None:
            first = trace
        elif divergence := first.diff(trace):
            raise ReplayError(
                script,
                divergence.step,
                f"Replay diverged. Expected {divergence.expected}, observed {divergence.actual}",
            )
        del trace


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=27)
    parser.add_argument("--repeat", type=int, choices=range(1, 11), default=2)
    args = parser.parse_args()
    if not 0 <= args.seed < 2**32:
        parser.error("Seed outside range")
    script = plan(args.seed)
    try:
        asyncio.run(repeat(script, args.repeat, ATLAS))
    except ReplayError as error:
        raise SystemExit(json.dumps(failure(script, error))) from None


if __name__ == "__main__":
    main()
