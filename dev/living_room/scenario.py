# SPDX-License-Identifier: AGPL-3.0-only
"""Versioned semantic scripts. Always use parse_scenario for untrusted bytes."""

import json
from typing import Annotated, Literal, Self, get_args

from pydantic import ConfigDict, Field, model_validator

from beepcorn.pairing import Status
from beepcorn.playback_policy import PlaybackOverrides
from beepcorn.playback_settings import Preferences
from dev.living_room.vocabulary import Alias, Operation, Outcome, Record, Source

MAX_BYTES = 1 << 20
MAX_STEPS = 5000
MAX_MS = 7 * 86_400_000
MAX_DEPTH = 12
MAX_EVENTS = 50_000
Milliseconds = Annotated[int, Field(ge=0, le=MAX_MS)]
Duration = Annotated[int, Field(gt=0, le=MAX_MS)]
Occurrences = Annotated[int, Field(gt=0, le=MAX_EVENTS)]

# Version 1 deliberately accepts aliases only. Nothing in an imported script
# names an endpoint, credential, database row, tag or uploaded file.
Reader = Literal["desk", "hall", "phone", "den"]
Prop = Literal["film", "series", "blank", "spare", "unknown", "disabled", "unreadable"]
Room = Literal["lounge", "study"]
Shield = Literal["shield", "study-shield"]
Profile = Literal["account", "alex", "sam", "restricted"]
Component = Reader | Room | Shield | Literal["ha", "plex"]
Target = Component | Prop | Literal["app", "clock"]
Film = Literal[
    "film",
    "boat",
    "remake",
    "sequel",
    "missing-art",
    "bad-art",
    "new-art",
]
Series = Literal[
    "series",
    "empty",
    "exhausted",
    "rewatch",
]
Episode = Literal[
    "series-1-1",
    "series-1-3",
    "series-2-1",
    "series-2-2",
    "exhausted-1-1",
    "exhausted-1-2",
    "exhausted-1-3",
    "rewatch-1-1",
    "rewatch-1-2",
]
Title = Film | Series
Item = Title | Episode
Playable = Film | Episode


class Scheduled(Record):
    at_ms: Milliseconds


class Placement(Record):
    op: Literal["present", "substitute", "phone"]
    reader: Reader
    card: Prop


class ReaderButton(Record):
    op: Literal["lift", "report", "rescan"]
    reader: Reader


class Connection(Record):
    op: Literal["connect", "disconnect"]
    target: Component


class RemoteButton(Record):
    op: Literal["pause", "buffer", "resume", "restart", "stop"]
    room: Room


class WebPlay(Record):
    op: Literal["play", "approve_switch", "stop_card"]
    reader: Reader
    card: Alias


class Present(Scheduled, Placement): ...


class ReaderAction(Scheduled, ReaderButton): ...


class Connect(Scheduled, Connection): ...


class Remote(Scheduled, RemoteButton): ...


class Play(Scheduled, WebPlay): ...


class Member(Record):
    barrier: Alias
    action: Annotated[
        Placement | ReaderButton | Connection | RemoteButton | WebPlay,
        Field(discriminator="op"),
    ]


class Group(Scheduled):
    """Launch members together, then open each admission barrier exactly once."""

    op: Literal["group"]
    actions: tuple[Member, ...] = Field(min_length=2, max_length=16)
    release: tuple[Alias, ...] = Field(min_length=2, max_length=16)

    @model_validator(mode="after")
    def permutation(self) -> Self:
        names = [member.barrier for member in self.actions]
        if len(set(names)) != len(names) or sorted(names) != sorted(self.release):
            raise ValueError("Release every group member exactly once")
        return self


class Seek(Scheduled):
    op: Literal["seek"]
    room: Room
    position_ms: Milliseconds


class ManualStart(Scheduled):
    op: Literal["manual_start"]
    room: Room
    profile: Profile
    item: Playable
    position_ms: Milliseconds = 0


class SelectProfile(Scheduled):
    op: Literal["profile"]
    room: Room
    profile: Profile


class Television(Scheduled):
    op: Literal["television"]
    room: Room
    control: Literal["power", "player", "network", "input", "app", "ready"]
    value: bool | Literal["HDMI 1", "HDMI 2", "home", "plex"]

    @model_validator(mode="after")
    def compatible(self) -> Self:
        if self.control == "input":
            valid = self.value in ("HDMI 1", "HDMI 2")
        elif self.control == "app":
            valid = self.value in ("home", "plex")
        else:
            valid = isinstance(self.value, bool)
        if not valid:
            raise ValueError("Incompatible television value")
        return self


class Inventory(Scheduled):
    op: Literal["inventory"]
    item: Item
    change: Literal[
        "remove", "restore", "rename", "original", "replaced", "missing", "malformed"
    ]

    @model_validator(mode="after")
    def title_only(self) -> Self:
        if self.item in get_args(Episode) and self.change not in ("remove", "restore"):
            raise ValueError("Only titles can be renamed or change posters")
        return self


class Advance(Scheduled):
    op: Literal["advance"]
    ms: Duration


class Local(Scheduled):
    op: Literal["restart_app", "connect_ha", "refresh"]


class Claim(Scheduled):
    op: Literal["claim"]
    mode: Literal["password", "disabled"]


class ConnectPlex(Scheduled):
    op: Literal["connect_plex"]
    account: Literal["account", "restricted"] = "account"
    libraries: Literal["both", "films", "series"] = "both"


class Destination(Scheduled):
    op: Literal["save_destination", "delete_destination"]
    room: Room


class Configure(Scheduled):
    op: Literal["save_reader"]
    reader: Reader
    role: Literal["programming", "playback", "both"]
    room: Room | None = None
    profile: Profile | None = None

    @model_validator(mode="after")
    def role_fields(self) -> Self:
        playback = self.role != "programming"
        if (self.room is not None) != playback or (
            self.profile is not None
        ) != playback:
            raise ValueError("Only playback readers need a room and profile")
        return self


class ReaderIntent(Scheduled):
    op: Literal["delete_reader", "confirm_pairing", "retry_pairing", "cancel_pairing"]
    reader: Reader


class CreateCard(Scheduled):
    op: Literal["create_card"]
    card: Alias
    title: Title


class CardIntent(Scheduled):
    op: Literal["delete_card", "save_poster"]
    card: Alias


class Pair(Scheduled):
    op: Literal["pair"]
    reader: Reader
    cards: tuple[Alias, ...] = Field(min_length=1, max_length=100)
    method: Literal["writer", "phone"]


class RecordedPreferences(Preferences):
    """Keep every nested value immutable after preview."""

    model_config = ConfigDict(frozen=True)


class Defaults(Scheduled):
    op: Literal["defaults"]
    preferences: RecordedPreferences


class Overrides(Scheduled):
    op: Literal["overrides"]
    card: Alias
    overrides: PlaybackOverrides


def _allowed(target: str) -> set[str]:
    if target in get_args(Reader):
        return {
            "read",
            "report",
            "removed",
            "write",
            "readback",
            "cue",
            "scan",
            "feedback",
            "connect",
        }
    if target in get_args(Shield):
        return {
            "wake_player",
            "launch_plex",
            "network",
            "ready",
            "home",
            "observe",
            "state",
        }
    if target in get_args(Room):
        return {
            "wake_tv",
            "select_input",
            "off",
            "observe",
            "snapshot",
            "start",
            "end",
            "autoplay",
            "state",
            "profile",
            "progress",
            "visibility",
        }
    if target == "ha":
        return {
            "connect",
            "subscribe",
            "snapshot",
            "state",
            "service",
            "scan",
            "removed",
            "cue",
        }
    return {
        "discover",
        "identity",
        "pin",
        "libraries",
        "catalogue",
        "poster",
        "refresh",
        "profile",
        "visibility",
        "progress",
        "start",
        "observe",
        "end",
    }


class Fault(Scheduled):
    op: Literal["fault"]
    target: Component
    on: Operation
    phase: Literal["before", "after", "observation"] = "before"
    effect: Literal[
        "delay",
        "fail",
        "drop",
        "duplicate",
        "reorder",
        "disconnect",
        "stale",
        "corrupt",
        "conflict",
        "barrier",
    ]
    occurrence: Occurrences = 1
    hits: Occurrences = 1
    expires_ms: Milliseconds | None = None
    required: bool = True
    ms: Duration | None = None
    barrier: Alias | None = None
    conflict: (
        Literal["wrong_player", "wrong_profile", "wrong_item", "wrong_input"] | None
    ) = None

    @model_validator(mode="after")
    def parameters(self) -> Self:
        if self.on == "autoplay" and self.effect != "fail":
            raise ValueError("Use fail for an external autoplay breach")
        if self.on not in _allowed(self.target):
            raise ValueError("Invalid fault target")
        if (
            self.target in get_args(Reader)
            and self.on in ("read", "connect")
            and self.effect not in ("fail", "drop", "corrupt")
        ):
            raise ValueError("Use scan for delivery faults")
        if self.effect == "duplicate" and not (
            self.on in ("scan", "report", "removed", "readback", "end")
            or (self.on == "state" and self.target == "ha")
            or (self.on == "observe" and self.target not in get_args(Shield))
            or (self.on == "start" and self.phase == "observation")
            or (self.on == "write" and self.phase != "before")
        ):
            raise ValueError("Duplicate requires delivered evidence")
        if self.conflict is not None:
            if self.conflict == "wrong_input":
                if self.on not in ("select_input", "state", "ready"):
                    raise ValueError("Invalid TV evidence")
            elif not (
                self.target not in get_args(Shield)
                and (
                    self.on == "observe"
                    or (self.on == "start" and self.phase == "observation")
                )
            ):
                raise ValueError("Invalid playback evidence")
        if (self.effect in ("delay", "reorder")) != (
            self.ms is not None
        ) or self.at_ms + (self.ms or 0) > MAX_MS:
            raise ValueError("Invalid fault delay")
        if (self.effect == "barrier") != (self.barrier is not None) or (
            self.barrier and self.hits != 1
        ):
            raise ValueError("Invalid barrier")
        if (self.effect == "conflict") != (self.conflict is not None):
            raise ValueError("Invalid conflicting evidence")
        if self.expires_ms is not None and self.expires_ms <= self.at_ms:
            raise ValueError("Expired fault")
        return self


class Clear(Scheduled):
    op: Literal["clear"]
    target: Component
    on: Operation | None = None

    @model_validator(mode="after")
    def valid_action(self) -> Self:
        if self.on is not None and self.on not in _allowed(self.target):
            raise ValueError("Invalid fault target")
        return self


class Release(Scheduled):
    op: Literal["release"]
    barrier: Alias


class Count(Scheduled):
    op: Literal["count", "forbid"]
    target: Target
    action: Operation
    source: Source | None = None
    outcome: Outcome | None = None
    since_ms: Milliseconds = 0
    equals: int = Field(default=0, ge=0, le=MAX_EVENTS)

    @model_validator(mode="after")
    def interval(self) -> Self:
        if self.since_ms > self.at_ms or (self.op == "forbid" and self.equals):
            raise ValueError("Invalid event assertion")
        return self


class Predicate(Scheduled):
    metric: str = Field(
        max_length=64, pattern=r"^[a-z][a-z0-9-]*(\.[a-z][a-z0-9_-]*){1,2}$"
    )
    equals: Milliseconds | bool | Alias | None

    @model_validator(mode="after")
    def metric_type(self) -> Self:
        target, *parts = self.metric.split(".")
        key = parts[-1]
        value = self.equals
        if len(parts) == 2:
            if target not in get_args(Profile) or parts[0] not in (
                *get_args(Film),
                *get_args(Episode),
            ):
                raise ValueError("Invalid history alias")
            checks = {"position_ms": type(value) is int, "watched": type(value) is bool}
        elif target in get_args(Room):
            checks = {
                "start_attempts": type(value) is int,
                "starts": type(value) is int,
                "remaining": type(value) is int,
                "position_ms": type(value) is int,
                "power": type(value) is bool,
                "owned": type(value) is bool,
                "single_item": type(value) is bool,
                "verified_profile": value in (None, *get_args(Profile)),
                "profile": value in (None, *get_args(Profile)),
                "item": value in (None, *get_args(Film), *get_args(Episode)),
                "status": value
                in ("idle", "playing", "paused", "buffering", "unknown"),
            }
        elif target in get_args(Reader):
            checks = {
                "card": value in (None, *get_args(Prop)),
                "connected": type(value) is bool,
                "pairing": value in get_args(Status),
                "success_cues": type(value) is int,
                "failure_cues": type(value) is int,
            }
        elif target in get_args(Prop):
            checks = {"bound": type(value) is bool, "written": type(value) is bool}
        elif target == "ha":
            checks = {
                "connected": type(value) is bool,
                "subscriptions": type(value) is int,
            }
        else:
            raise ValueError("Unknown metric target")
        if not checks.get(key):
            raise ValueError("Invalid metric or value")
        return self


class Expect(Predicate):
    op: Literal["expect"]


class Wait(Predicate):
    op: Literal["wait"]
    deadline_ms: Milliseconds


Step = Annotated[
    Present
    | ReaderAction
    | Connect
    | Remote
    | Play
    | Group
    | Seek
    | ManualStart
    | SelectProfile
    | Television
    | Inventory
    | Advance
    | Local
    | Claim
    | ConnectPlex
    | Destination
    | Configure
    | ReaderIntent
    | CreateCard
    | CardIntent
    | Pair
    | Defaults
    | Overrides
    | Fault
    | Clear
    | Release
    | Count
    | Expect
    | Wait,
    Field(discriminator="op"),
]


class Scenario(Record):
    version: Literal[1]
    name: Alias
    fixture: Literal["clean@1", "family@1"]
    seed: int = Field(ge=0, lt=2**32)
    steps: tuple[Step, ...] = Field(min_length=1, max_length=MAX_STEPS)

    @model_validator(mode="after")
    def order(self) -> Self:
        cursor = 0
        count = len(self.steps)
        barriers: set[str] = set()
        cards = {"film", "series"} if self.fixture == "family@1" else set()
        for step in self.steps:
            if step.at_ms < cursor:
                raise ValueError("Time moved backwards")
            cursor = step.at_ms
            if isinstance(step, Advance):
                cursor += step.ms
            elif isinstance(step, Wait):
                if barriers or step.deadline_ms <= cursor:
                    raise ValueError("Unreachable wait")
                cursor = step.deadline_ms
            elif isinstance(step, Fault) and step.barrier:
                if step.barrier in barriers:
                    raise ValueError("Duplicate barrier")
                barriers.add(step.barrier)
            elif isinstance(step, Release):
                if step.barrier not in barriers:
                    raise ValueError("Unknown barrier")
                barriers.remove(step.barrier)
            elif barriers and (isinstance(step, Clear) or step.op == "restart_app"):
                raise ValueError("Release pending barriers first")
            elif isinstance(step, Group):
                count += len(step.actions)
                for member in step.actions:
                    if member.barrier in barriers:
                        raise ValueError("Duplicate barrier")
                    if (
                        isinstance(member.action, WebPlay)
                        and member.action.card not in cards
                    ):
                        raise ValueError("Unknown card")
            elif isinstance(step, CreateCard):
                if step.card in cards:
                    raise ValueError("Duplicate card")
                cards.add(step.card)
            elif isinstance(step, Pair):
                if len(set(step.cards)) != len(step.cards) or not cards.issuperset(
                    step.cards
                ):
                    raise ValueError("Invalid pairing batch")
            elif isinstance(step, (WebPlay, Overrides, CardIntent)):
                if step.card not in cards:
                    raise ValueError("Unknown card")
                if step.op == "delete_card":
                    cards.remove(step.card)
            if cursor > MAX_MS or count > MAX_STEPS:
                raise ValueError("Run exceeds bounds")
        if barriers:
            raise ValueError("Unreleased barrier")
        return self


class ScenarioError(ValueError):
    """A safe import error. Never forward the untrusted document or validation details."""


def _object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ScenarioError("Duplicate JSON key")
    return result


def _depth(value: object, level: int = 0) -> None:
    if level > MAX_DEPTH:
        raise ScenarioError("Scenario is too deeply nested")
    if isinstance(value, (list, dict)):
        # Avoid collecting a validation error per entry in oversized arrays.
        if len(value) > MAX_STEPS:
            raise ScenarioError("Scenario exceeds collection bounds")
        for item in value.values() if isinstance(value, dict) else value:
            _depth(item, level + 1)


def parse_scenario(raw: bytes | str) -> Scenario:
    """Check the wire document before Pydantic can collapse duplicate keys."""
    if len(raw) > MAX_BYTES:
        raise ScenarioError("Scenario exceeds 1 MiB")
    try:
        data = raw.encode("utf-8") if isinstance(raw, str) else raw
        if len(data) > MAX_BYTES:
            raise ScenarioError("Scenario exceeds 1 MiB")
        document = json.loads(data.decode("utf-8"), object_pairs_hook=_object)
        _depth(document)
        if (
            not isinstance(document, dict)
            or type(document.get("version")) is not int
            or document["version"] != 1
        ):
            raise ScenarioError("Unsupported scenario version")
        return Scenario.model_validate_json(data, strict=True)
    except ScenarioError:
        raise
    except (ValueError, RecursionError):
        raise ScenarioError("Invalid version 1 scenario") from None
