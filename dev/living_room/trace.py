# SPDX-License-Identifier: AGPL-3.0-only
"""Bounded replay evidence, independent of the dashboard's sliding event ring."""

from collections import defaultdict
from functools import cache
from itertools import zip_longest
from pathlib import Path

from dev.living_room.scenario import MAX_EVENTS, Scenario, parse_scenario
from dev.living_room.vocabulary import Alias, Record
from dev.living_room.world import Event, World

Value = int | str | bool | None


class Reading(Record):
    metric: str
    value: Value


class Frame(Record):
    step: int
    op: str
    at_ms: int
    cursor: int
    changes: tuple[Reading, ...]
    measured: Reading | None


class Divergence(Record):
    step: int
    seed: int
    command: str
    expected: str
    actual: str


@cache
def _shipped() -> tuple[Scenario, ...]:
    # Only enumerate trusted local files. An imported name never becomes a path.
    result = []
    for path in sorted(Path(__file__).with_name("presets").glob("*.json")):
        scenario = parse_scenario(path.read_bytes())
        if scenario.name != path.stem:
            raise ValueError("Preset name mismatch")
        result.append(scenario)
    return tuple(result)


def presets() -> dict[str, Scenario]:
    return {script.name: script for script in _shipped()}


def is_preset(script: Scenario) -> bool:
    preset = presets().get(script.name)
    return (
        preset is not None and preset.model_copy(update={"seed": script.seed}) == script
    )


def reproduce(name: str, seed: int, *, preset: bool, compare: bool = False) -> str:
    source = name if preset else "--stdin"
    repeat = " --repeat 2" if compare else ""
    redirect = "" if preset else " < beepcorn-scenario.json"
    return f"./scripts/living-room run {source} --seed {seed}{repeat}{redirect}"


class _Order:
    """Independent rooms can deliver concurrently. Keep order within a room
    and identify every causal edge by the origin's local sequence number.
    """

    def __init__(self) -> None:
        self.counts: dict[str, int] = defaultdict(int)
        self.parents: dict[int, tuple[str, int]] = {}
        self.requests: dict[int, tuple[str, int]] = {}

    def frame(self, events: tuple[Event, ...]) -> dict[str, list[tuple]]:
        result: dict[str, list[tuple]] = defaultdict(list)
        for e in events:
            lane = {"shield": "lounge", "study-shield": "study"}.get(e.target, e.target)
            self.counts[lane] += 1
            key = (lane, self.counts[lane])
            self.parents[e.sequence] = key
            revision = (
                self.parents.get(e.revision)
                if e.action == "trigger" and e.revision
                else e.revision
            )
            result[lane].append(
                (
                    e.at_ms,
                    e.source,
                    e.target,
                    e.action,
                    e.outcome,
                    e.reason,
                    revision,
                    self.parents.get(e.parent) if e.parent else None,
                    self.requests.setdefault(e.request, key) if e.request else None,
                )
            )
        return result


class Trace(Record):
    name: Alias
    preset: bool = False
    fixture: str
    seed: int
    steps: tuple[Frame, ...]
    events: tuple[Event, ...]

    @classmethod
    def capture(
        cls, script: Scenario, steps: tuple[Frame, ...], events: tuple[Event, ...]
    ) -> "Trace":
        return cls(
            name=script.name,
            preset=is_preset(script),
            fixture=script.fixture,
            seed=script.seed,
            steps=steps,
            events=events,
        )

    def diff(self, other: "Trace") -> Divergence | None:
        def mismatch(step: int, left: object, right: object) -> Divergence:
            return Divergence(
                step=step,
                seed=self.seed,
                command=reproduce(
                    self.name, self.seed, preset=self.preset, compare=True
                ),
                expected=str(left)[:512],
                actual=str(right)[:512],
            )

        left = (self.name, self.fixture, self.seed)
        right = (other.name, other.fixture, other.seed)
        if left != right:
            return mismatch(0, left, right)
        first, second = _Order(), _Order()
        cursor = 0
        for step, (a, b) in enumerate(zip_longest(self.steps, other.steps), 1):
            if a is None or b is None:
                return mismatch(step, a, b)
            if a.measured != b.measured:
                return mismatch(step, a.measured, b.measured)
            if a.changes != b.changes:
                for before, after in zip_longest(a.changes, b.changes):
                    if before != after:
                        return mismatch(step, before, after)
            one = first.frame(self.events[cursor : a.cursor])
            two = second.frame(other.events[cursor : b.cursor])
            for lane in sorted(one.keys() | two.keys()):
                for before, after in zip_longest(one[lane], two[lane]):
                    if before != after:
                        return mismatch(step, before, after)
            if a != b:
                return mismatch(step, a, b)
            cursor = a.cursor
        return None


class Evidence:
    def __init__(self, world: World):
        self.world = world
        self.epoch = world.clock.now_ms
        self.base = world.sequence
        self.restarts = 0
        self.events: list[Event] = []
        self.close = world.listen(self._capture)

    def _capture(self, event: Event) -> None:
        if len(self.events) >= MAX_EVENTS:
            return
        parent = event.parent
        revision = event.revision
        if event.action == "trigger" and revision:
            revision -= self.base
        elif event.source == "app" and event.action == "restart_app":
            # The host epoch also counts resets before this scenario started.
            self.restarts += 1
            revision = self.restarts
        self.events.append(
            event.model_copy(
                update={
                    "at_ms": event.at_ms - self.epoch,
                    "sequence": event.sequence - self.base,
                    "parent": parent - self.base
                    if parent and parent > self.base
                    else None,
                    "request": event.request - self.base
                    if event.request and event.request > self.base
                    else None,
                    "revision": revision,
                }
            )
        )

    def check(self) -> None:
        if self.world.sequence - self.base != len(self.events):
            raise OverflowError("Event capacity exceeded")
