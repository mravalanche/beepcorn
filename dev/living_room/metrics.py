# SPDX-License-Identifier: AGPL-3.0-only
"""Allowlisted scenario facts from the scene projection and actual server log."""

from collections import Counter
from typing import TYPE_CHECKING

from dev.living_room.library import PROFILES
from dev.living_room.projection import project
from dev.living_room.scenario import Count, Predicate
from dev.living_room.trace import Evidence, Reading, Value
from dev.living_room.world import Event

if TYPE_CHECKING:
    from dev.living_room.host import Room


class Metrics:
    def __init__(self, room: "Room", evidence: Evidence):
        self.room = room
        self.evidence = evidence
        self._cursor = 0
        self._starts: Counter[str] = Counter()
        self._prior: dict[str, Value] = {}
        self._deadlines: list[int] = []
        self._playing: set[str] = set()
        self._delivered: Counter[tuple[str, str]] = Counter()
        self.close = room.world.listen(self._cue)

    def _cue(self, event: Event) -> None:
        # Ingress appends before emitting, so capture the kind synchronously.
        # The small UI cue deque can rotate many times during a long replay.
        if (
            event.source == "reader"
            and event.action == "cue"
            and event.outcome == "delivered"
        ):
            latest = self.room.ingress.cues[-1]
            self._delivered[event.target, latest.cue] += 1

    def count(self, step: Count) -> int:
        return sum(
            step.since_ms <= e.at_ms <= step.at_ms
            and e.target == step.target
            and e.action == step.action
            and (step.source is None or e.source == step.source)
            and (step.outcome is None or e.outcome == step.outcome)
            for e in self.evidence.events
        )

    def read(self) -> dict[str, Value]:
        for e in self.evidence.events[self._cursor :]:
            if e.source == "plex":
                if e.action == "start" and e.outcome == "attempt":
                    self._starts[e.target + ".start_attempts"] += 1
                if e.action == "playing" and e.outcome == "applied":
                    self._starts[e.target + ".starts"] += 1
        self._cursor = len(self.evidence.events)
        view = project(self.room)
        result: dict[str, Value] = {
            "ha.connected": view.ha.ready,
            "ha.subscriptions": view.ha.tag_subscriptions,
        }
        self._deadlines.clear()
        self._playing.clear()
        for scene in view.rooms:
            key = scene.alias + "."
            stream = scene.stream
            result[key + "start_attempts"] = self._starts[key + "start_attempts"]
            result[key + "starts"] = self._starts[key + "starts"]
            result[key + "item"] = stream.item if stream else None
            result[key + "status"] = (
                "unknown"
                if not view.plex_online
                else stream.state
                if stream
                else "idle"
            )
            result[key + "position_ms"] = stream.position_ms if stream else 0
            result[key + "profile"] = scene.client_profile
            result[key + "verified_profile"] = (
                scene.observed_profile if scene.verified else None
            )
            result[key + "owned"] = scene.owned_by is not None
            result[key + "remaining"] = scene.remaining_episodes or 0
            result[key + "power"] = scene.powered
            result[key + "single_item"] = scene.single_item and not scene.breached
            if stream and stream.state == "playing":
                self._playing.add(key + "position_ms")
                active = self.room.sessions.current(scene.alias)
                if active:
                    for profile, account in PROFILES.items():
                        if account.id == active.profile_id:
                            self._playing.add(f"{profile}.{stream.item}.position_ms")
        for reader in view.readers:
            for kind in ("success", "failure"):
                result[f"{reader.alias}.{kind}_cues"] = self._delivered[
                    reader.alias, kind
                ]
            result[reader.alias + ".card"] = reader.card
            result[reader.alias + ".connected"] = reader.connected
            result[reader.alias + ".pairing"] = reader.pairing
            if reader.deadline_ms is not None:
                self._deadlines.append(reader.deadline_ms)
        for prop in view.cards:
            result[prop.alias + ".bound"] = prop.binding == "verified"
            result[prop.alias + ".written"] = prop.sticker == "written"
        for row in view.history:
            key = f"{row.profile}.{row.item}."
            result[key + "position_ms"] = row.position_ms
            result[key + "watched"] = row.watched
        return result

    def changes(self, values: dict[str, Value]) -> tuple[Reading, ...]:
        result = tuple(
            Reading(metric=key, value=values.get(key))
            for key in sorted(values.keys() | self._prior.keys())
            if key not in values
            or key not in self._prior
            or values[key] != self._prior[key]
        )
        self._prior = values
        return result

    def next_check(self, step: Predicate, actual: Value, deadline: int) -> int:
        """A position or lease can reach its boundary without a device timer."""
        now = self.room.world.clock.now_ms
        if (
            step.metric in self._playing
            and type(actual) is int
            and type(step.equals) is int
            and step.equals > actual
        ):
            deadline = min(deadline, now + step.equals - actual)
        return min([deadline, *(t for t in self._deadlines if t > now)])
