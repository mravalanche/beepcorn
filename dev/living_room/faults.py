# SPDX-License-Identifier: AGPL-3.0-only
"""Scoped, ordered fault admission on the world's single writer."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from dev.living_room.clock import Timer
from dev.living_room.scenario import MAX_STEPS, Fault
from dev.living_room.world import Operation, Record, World

Phase = Literal["before", "after", "observation"]
ALL: tuple[Phase, ...] = ("before", "after", "observation")
OBSERVED: tuple[Phase, ...] = ("after", "observation")


class RuleState(Record):
    rule: Fault
    seen: int
    remaining: int


@dataclass(slots=True)
class _Entry:
    state: RuleState
    timer: Timer | None = None


@dataclass(frozen=True, slots=True)
class Effects:
    """One admission only. Effects do not change device fault defaults."""

    failed: bool = False
    dropped: bool = False
    disconnect: bool = False
    duplicate: bool = False
    stale: bool = False
    corrupt: bool = False
    conflict: (
        Literal["wrong_player", "wrong_profile", "wrong_item", "wrong_input"] | None
    ) = None

    @property
    def blocked(self) -> bool:
        return (
            self.failed
            or self.dropped
            or self.disconnect
            or self.stale
            or self.corrupt
            or self.conflict is not None
        )


class Faults:
    def __init__(self, world: World):
        self.world = world
        self._rules: dict[int, _Entry] = {}
        self._waiting: dict[str, Fault] = {}
        self._missed = 0

    @property
    def active(self) -> tuple[RuleState, ...]:
        return tuple(entry.state for entry in self._rules.values())

    @property
    def waiting(self) -> tuple[RuleState, ...]:
        # A one-shot barrier is consumed before the operation reaches its wait.
        return tuple(
            RuleState(rule=rule, seen=rule.occurrence, remaining=0)
            for rule in self._waiting.values()
        )

    def arm(self, rule: Fault) -> None:
        self.world.actor(rule.target)
        if len(self._rules) + len(self._waiting) >= MAX_STEPS:
            raise ValueError("Fault capacity reached")
        if rule.barrier and (
            rule.barrier in self._waiting
            or any(
                entry.state.rule.barrier == rule.barrier
                for entry in self._rules.values()
            )
        ):
            raise ValueError("Duplicate barrier")
        entry = _Entry(RuleState(rule=rule, seen=0, remaining=rule.hits))
        key = self.world.sequence + 1
        if rule.expires_ms is not None:
            # Scenario timestamps are relative to fixture readiness.
            entry.timer = self.world.clock.call_later(
                rule.expires_ms - rule.at_ms, lambda: self._remove(key, expired=True)
            )
        self._rules[key] = entry
        self.world.emit("fault", rule.target, "arm", "accepted")

    def _remove(self, key: int, *, expired: bool = False) -> None:
        entry = self._rules.pop(key)
        if entry.timer:
            entry.timer.cancel()
        rule = entry.state.rule
        if entry.state.remaining:
            if rule.required:
                self._missed += entry.state.remaining
            self.world.emit(
                "fault", rule.target, "clear", "expired" if expired else "cancelled"
            )

    def release(self, barrier: str) -> None:
        if barrier not in self._waiting:
            raise ValueError("No matching parked operation")
        self.world.clock.release(f"fault-{barrier}")

    def clear(self, target: str | None = None, on: Operation | None = None) -> None:
        def matches(rule: Fault) -> bool:
            return (target is None or target == rule.target) and (
                on is None or on == rule.on
            )

        for key, entry in tuple(self._rules.items()):
            if matches(entry.state.rule):
                self._remove(key)
        for barrier, rule in tuple(self._waiting.items()):
            if matches(rule):
                if f"fault-{barrier}" in self.world.clock.parked:
                    self.release(barrier)
                del self._waiting[barrier]
                self.world.emit("fault", rule.target, "clear", "cancelled")

    def verify(self) -> None:
        missed = self._missed + sum(
            state.remaining for state in self.active if state.rule.required
        )
        if missed or self._waiting:
            raise AssertionError(
                f"Unconsumed required hits: {missed}. Parked barriers: {len(self._waiting)}."
            )

    def _take(
        self,
        target: str,
        on: Operation | tuple[Operation, ...],
        phase: Phase | tuple[Phase, ...],
        also: str | None,
    ) -> list[Fault]:
        actions = (on,) if isinstance(on, str) else on
        phases = (phase,) if isinstance(phase, str) else phase
        claimed: list[Fault] = []
        for key, entry in tuple(self._rules.items()):
            state = entry.state
            rule = state.rule
            if (
                rule.target not in (target, also)
                or rule.on not in actions
                or rule.phase not in phases
            ):
                continue
            if entry.timer and entry.timer.due <= self.world.clock.now_ms:
                self._remove(key, expired=True)
                continue
            seen = state.seen + 1
            remaining = state.remaining
            if seen >= rule.occurrence:
                claimed.append(rule)
                remaining -= 1
                self.world.emit(
                    "fault", rule.target, "trigger", "applied", revision=key
                )
            entry.state = RuleState(rule=rule, seen=seen, remaining=remaining)
            if not remaining:
                self._remove(key)
        return claimed

    def capture_failed(self, reader: str, action: Literal["read", "connect"]) -> bool:
        """Physical capture is synchronous. Delay and reordering belong to delivery."""
        return bool(self._take(reader, action, ALL, None))

    async def apply(
        self,
        target: str,
        on: Operation | tuple[Operation, ...],
        phase: Phase | tuple[Phase, ...] = "before",
        *,
        also: str | None = None,
        on_wait: Callable[[], None] | None = None,
    ) -> Effects:
        # Reserve hits before yielding. Concurrent commands cannot consume the
        # same one-shot while its first consumer is delayed.
        rules = self._take(target, on, phase, also)
        gates = {rule.barrier: rule for rule in rules if rule.barrier}
        self._waiting.update(gates)
        try:
            for rule in rules:
                if on_wait and (rule.ms or rule.barrier):
                    on_wait()
                    on_wait = None
                if rule.ms:
                    await self.world.clock.sleep(rule.ms / 1000)
                if name := rule.barrier:
                    if self._waiting.get(name) is not rule:
                        return Effects(failed=True)
                    await self.world.clock.barrier(f"fault-{name}")
                    if self._waiting.get(name) is not rule:
                        return Effects(failed=True)
                    del self._waiting[name]
        finally:
            for name, rule in gates.items():
                if self._waiting.get(name) is rule:
                    del self._waiting[name]
        effects = {rule.effect for rule in rules}
        return Effects(
            failed="fail" in effects,
            dropped="drop" in effects,
            disconnect="disconnect" in effects,
            duplicate="duplicate" in effects,
            stale="stale" in effects,
            corrupt="corrupt" in effects,
            conflict=next((rule.conflict for rule in rules if rule.conflict), None),
        )
