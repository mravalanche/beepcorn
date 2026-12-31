# SPDX-License-Identifier: AGPL-3.0-only
"""Capture semantic admissions only. Raw HTTP bodies never enter the journal."""

import json
import re
from collections.abc import Callable
from hashlib import sha256
from typing import TYPE_CHECKING, Any, Literal

from pydantic import RootModel
from starlette.types import Message, Receive, Scope, Send

from beepcorn.cards import CardView, DesignSpec
from beepcorn.playback_policy import PlaybackOverrides
from dev.living_room import scenario as s
from dev.living_room.devices import ITEM_ALIASES, ITEM_KEYS, Device
from dev.living_room.ha_peer import HA_URL, READERS, ROOMS
from dev.living_room.household import Intent
from dev.living_room.library import PROFILES, SERVER
from dev.living_room.vocabulary import Alias, Record
from dev.living_room.world import Action, Event

if TYPE_CHECKING:
    from dev.living_room.host import Room


class _Step(RootModel[s.Step]): ...


class _Name(RootModel[Alias]): ...


def _step(values: dict[str, Any]) -> s.Step:
    return _Step.model_validate(values).root


_PROFILES = {profile.id: alias for alias, profile in PROFILES.items()}
_UNSUPPORTED = (
    "Unsupported change. Start again with the family@1 fixture and its local posters."
)
_INCOMPLETE = "An operation was interrupted or could not be recorded."
_JSON_RESULT = re.compile(
    r"/(?:settings(?:/plex|/playback)?|play|(?:readers|playback-destinations)(?:/[a-f0-9-]+)?"
    r"|cards(?:/batch|/[0-9]+)?|pairing/sessions(?:/[a-f0-9-]+/(?:cancel|retry|confirm))?)"
)
_IGNORED = {
    "/auth/login",
    "/auth/logout",
    "/settings/plex/discover",
    "/settings/home-assistant/check",
    "/print/pdf",
    "/print/preview",
    "/print/calibration",
}


class RecordingError(ValueError):
    """Safe recording diagnostics for direct display."""


class Status(Record):
    active: bool
    name: Alias | None
    steps: int
    incomplete: str | None


class Preview(Record):
    name: Alias
    fixture: str
    seed: int
    steps: int
    duration_ms: int
    household: int
    faults: int
    assertions: int
    restart: bool
    reset: Literal[True] = True


def preview(raw: bytes | str) -> Preview:
    script = s.parse_scenario(raw)
    last = script.steps[-1]
    end = last.at_ms
    if isinstance(last, s.Advance):
        end += last.ms
    if isinstance(last, s.Wait):
        end = last.deadline_ms
    actions = [
        action
        for step in script.steps
        for action in (
            [member.action for member in step.actions]
            if isinstance(step, s.Group)
            else [step]
        )
    ]
    return Preview(
        name=script.name,
        fixture=script.fixture,
        seed=script.seed,
        steps=len(script.steps),
        duration_ms=end,
        household=sum(isinstance(a, Intent) and a.op != "restart_app" for a in actions),
        faults=sum(isinstance(a, s.Fault) for a in actions),
        assertions=sum(isinstance(a, (s.Count, s.Predicate)) for a in actions),
        restart=any(a.op == "restart_app" for a in actions),
    )


class Recorder:
    def __init__(self, room: "Room") -> None:
        self.room = room
        self._seed = room.config.seed
        self._fixture = f"{room.config.fixture}@1"
        self._generation = room.world.generation
        self._name: str | None = None
        self._problem: str | None = None
        self._unsubscribe: Callable[[], None] | None = None
        self._journal: dict[int, tuple[s.Step, ...]] = {}
        self._next = 0
        self._size = 0
        self._pending = 0
        self._cards: dict[int, str] = {}
        self._titles: dict[str, str] = {}
        self._readers: dict[str, str] = {}
        self._rooms: dict[str, str] = {}
        self._barriers: dict[str, str] = {}
        self._serial = 0

    @property
    def active(self) -> bool:
        return self._unsubscribe is not None

    @property
    def status(self) -> Status:
        return Status(
            active=self.active,
            name=self._name,
            steps=self._size,
            incomplete=self._problem,
        )

    def _time(self) -> int:
        return self.room.world.clock.now_ms - self.room.ready_ms

    def start(self, name: str = "recording") -> None:
        room = self.room
        if (
            self._name
            or room.restored
            or room.world.generation != self._generation
            or not room.ready
            or not room.household
            or room.world.clock.speed
            or self._time()
            or room.world.sequence != room.ready_sequence
        ):
            raise RecordingError("Reset to a fresh paused fixture before recording.")
        try:
            self._name = _Name.model_validate(name, strict=True).root
        except ValueError:
            raise RecordingError("Invalid recording name.") from None
        self._cards = {key: alias for alias, key in room.household.cards.items()}
        self._titles = {alias: alias for alias in self._cards.values()}
        self._readers = {key: alias for alias, key in room.household.readers.items()}
        self._rooms = {key: alias for alias, key in room.household.destinations.items()}
        self._unsubscribe = room.world.listen(self._observe)

    def _observe(self, event: Event) -> None:
        if event.source == "control" and event.outcome in ("failed", "stale"):
            self._problem = _INCOMPLETE

    def _reserve(self) -> int:
        self._next += 1
        return self._next

    def _commit(self, slot: int, steps: tuple[s.Step, ...]) -> None:
        if self._problem or not self.active:
            return
        if self._size + len(steps) > s.MAX_STEPS or self._time() > s.MAX_MS:
            self._problem = "Recording exceeds the scenario limits."
            return
        self._journal[slot] = steps
        self._size += len(steps)

    def _steps(self) -> tuple[s.Step, ...]:
        return tuple(
            step for slot in sorted(self._journal) for step in self._journal[slot]
        )

    def stop(self) -> Status:
        if not self._unsubscribe:
            raise RecordingError("No active recording.")
        if (
            self._pending
            or self.room.world.generation != self._generation
            or set(self.room.world.clock.task_names) - {"catalogue", "ha-bus"}
        ):
            self._problem = _INCOMPLETE
        steps = self._steps()
        if steps:
            last = steps[-1]
            end = last.at_ms + (last.ms if isinstance(last, s.Advance) else 0)
            # Single steps and speed changes become elapsed virtual time.
            if self._time() > end and self._time() <= s.MAX_MS:
                self._commit(
                    self._reserve(),
                    (s.Advance(op="advance", at_ms=end, ms=self._time() - end),),
                )
            elif self._time() != end:
                self._problem = _INCOMPLETE
        self._unsubscribe()
        self._unsubscribe = None
        self._cards.clear()
        self._titles.clear()
        self._readers.clear()
        self._rooms.clear()
        self._barriers.clear()
        if not self._problem:
            try:
                self.export()
            except RecordingError as exc:
                self._problem = str(exc)
        return self.status

    def export(self) -> s.Scenario:
        if self.active or self._pending or not self._name:
            raise RecordingError("Finish a recording before exporting.")
        if self._problem:
            raise RecordingError(self._problem)
        if not self._size:
            raise RecordingError("No scenario actions were recorded.")
        try:
            raw = json.dumps(
                {
                    "name": self._name,
                    "version": 1,
                    "fixture": self._fixture,
                    "seed": self._seed,
                    "steps": [
                        step.model_dump(mode="json", exclude_defaults=True)
                        for step in self._steps()
                    ],
                }
            )
            return s.parse_scenario(raw)
        except ValueError:
            raise RecordingError(
                "Recording is incomplete or exceeds scenario limits."
            ) from None

    def add(self, step: s.Count | s.Expect) -> None:
        if not self.active or not isinstance(step, (s.Count, s.Expect)):
            raise RecordingError("Expected an assertion while recording.")
        try:
            value = _step(step.model_dump() | {"at_ms": self._time()})
        except ValueError:
            raise RecordingError("Invalid assertion.") from None
        self._commit(self._reserve(), (value,))

    def control(self, action: Action, device: Device | None) -> None:
        """Called once, synchronously after successful enqueue."""
        if not self.active or self._problem:
            return
        try:
            now = self._time()
            if device:
                body = device.model_dump()
                if isinstance(device, s.Fault):
                    if device.expires_ms is not None:
                        body["expires_ms"] = now + device.expires_ms - device.at_ms
                    if device.barrier:
                        key = f"gate-{self._next + 1}"
                        self._barriers[device.barrier] = key
                        body["barrier"] = key
                elif isinstance(device, s.Release):
                    body["barrier"] = self._barriers.pop(device.barrier)
            elif action.command.op in ("advance", "restart_app"):
                body = action.command.model_dump()
            else:
                return
            step = _step(body | {"at_ms": now})
            self._commit(self._reserve(), (step,))
        except (KeyError, ValueError):
            self._problem = _INCOMPLETE

    def wrap(self, scope: Scope, receive: Receive, send: Send) -> tuple[Receive, Send]:
        """Reserve admission order, then resolve aliases only on a committed response.

        The outer guard has already bounded and coalesced the incoming body.
        Skip uploads and login. Only project allowlisted semantic fields.
        """
        method = scope["method"]
        path = scope["path"].rstrip("/").removeprefix("/api/v1")
        if (
            not self.active
            or self._problem
            or method not in ("POST", "PATCH", "DELETE", "PUT")
            or path in _IGNORED
        ):
            return receive, send
        now, slot = self._time(), self._reserve()
        self._pending += 1
        admitted: s.Claim | s.Play | None = None
        success = False

        async def read() -> Message:
            nonlocal admitted
            message = await receive()
            if path in ("/play", "/auth/setup") and message["type"] == "http.request":
                try:
                    data = json.loads(message["body"])
                    if path == "/auth/setup":
                        admitted = s.Claim(at_ms=now, op="claim", mode=data["mode"])
                    else:
                        op = "approve_switch" if data.get("confirmation") else "play"
                        if data.get("action") == "stop":
                            op = "stop_card"
                        admitted = s.Play.model_validate(
                            {
                                "at_ms": now,
                                "op": op,
                                "reader": self._readers[data["reader_id"]],
                                "card": self._cards[data["card_id"]],
                            }
                        )
                except (
                    AttributeError,
                    KeyError,
                    ValueError,
                    TypeError,
                    RecursionError,
                ):
                    admitted = None
            return message

        # Starlette may split a JSON result before an empty final frame.
        # Restrict temporary coalescing to recognised, bounded JSON routes.
        inspect = method != "DELETE" and _JSON_RESULT.fullmatch(path) is not None
        chunks = bytearray()

        async def write(message: Message) -> None:
            nonlocal success
            if message["type"] == "http.response.start":
                success = 200 <= message["status"] < 300
            elif message["type"] == "http.response.body":
                if success and self.active and not self._problem and inspect:
                    chunk = message.get("body", b"")
                    if len(chunks) + len(chunk) > s.MAX_BYTES:
                        self._problem = _UNSUPPORTED
                    else:
                        chunks.extend(chunk)
                if not message.get("more_body"):
                    self._pending -= 1
                    try:
                        if success and self.active and not self._problem:
                            steps = self._resolve(
                                method, path, now, admitted, bytes(chunks)
                            )
                            self._commit(slot, steps)
                    except Exception:  # noqa: BLE001 - never alter a household response
                        self._problem = _UNSUPPORTED
                    finally:
                        chunks.clear()
            await send(message)

        return read, write

    def _resolve(
        self,
        method: str,
        path: str,
        now: int,
        admitted: s.Claim | s.Play | None,
        body: bytes,
    ) -> tuple[s.Step, ...]:
        if admitted:
            if (
                admitted.op in ("approve_switch", "stop_card")
                and json.loads(body)["outcome"] != "submitted"
            ):
                # Never replay a rejected stop or approval as a fresh grant.
                raise ValueError
            return (admitted,)
        if path == "/catalogue/sync":
            return (s.Local(at_ms=now, op="refresh"),)
        parts = path.strip("/").split("/")
        if method == "DELETE":
            match parts:
                case ["cards", key]:
                    card = self._cards.pop(int(key))
                    del self._titles[card]
                    return (s.CardIntent(at_ms=now, op="delete_card", card=card),)
                case ["readers", key]:
                    return (
                        _step(
                            {
                                "at_ms": now,
                                "op": "delete_reader",
                                "reader": self._readers.pop(key),
                            }
                        ),
                    )
                case ["playback-destinations", key]:
                    return (
                        _step(
                            {
                                "at_ms": now,
                                "op": "delete_destination",
                                "room": self._rooms.pop(key),
                            }
                        ),
                    )
            raise ValueError
        data = json.loads(body) if body else {}
        values: dict[str, Any]
        match parts:
            case ["settings"] if (
                data["home_assistant_url"] == HA_URL + "/"
                and data["home_assistant_token_configured"]
            ):
                values = {"op": "connect_ha"}
            case ["settings", "plex"]:
                selected = data["selection"]
                choices = {("1", "2"): "both", ("1",): "films", ("2",): "series"}
                values = {
                    "op": "connect_plex",
                    "account": _PROFILES[selected["account_profile_id"]],
                    "libraries": choices[tuple(sorted(selected["library_ids"]))],
                }
            case ["settings", "playback"]:
                values = {"op": "defaults", "preferences": data}
            case ["playback-destinations"] | ["playback-destinations", _]:
                alias = next(
                    a
                    for a, room in ROOMS.items()
                    if all(
                        data[key] == getattr(room, key)
                        for key in (
                            "tv_entity_id",
                            "input_entity_id",
                            "input_source",
                            "player_entity_id",
                        )
                    )
                )
                self._map(self._rooms, data["id"], alias)
                values = {"op": "save_destination", "room": alias}
            case ["readers"] | ["readers", _]:
                alias = data["ha_device_id"]
                if alias not in READERS:
                    raise ValueError
                values = {"op": "save_reader", "reader": alias, "role": data["role"]}
                if data["role"] != "programming":
                    values.update(
                        room=self._rooms[data["destination_id"]],
                        profile=_PROFILES[data["plex_profile_id"]],
                    )
                self._map(self._readers, data["id"], alias)
            case ["cards"] | ["cards", "batch"]:
                return tuple(
                    step
                    for row in (data if isinstance(data, list) else [data])
                    for step in self._create(CardView.model_validate(row), now)
                )
            case ["cards", key] if method == "PATCH":
                values = {
                    "op": "overrides",
                    "card": self._cards[int(key)],
                    "overrides": data["playback_overrides"],
                }
            case ["cards", key, "plex-artwork", poster]:
                card = self._cards[int(key)]
                title = self.room.plex.library.title(ITEM_KEYS[self._titles[card]])
                # Version 1 can express the primary local choice only.
                path = f"/library/metadata/{title.rating_key}/thumb/{title.posters[0]}"
                if sha256(f"{SERVER.id}\0{path}".encode()).hexdigest() != poster:
                    raise ValueError
                values = {"op": "save_poster", "card": card}
            case ["pairing", "sessions"]:
                values = {
                    "op": "pair",
                    "reader": self._readers[data["reader_id"]],
                    "cards": tuple(self._cards[key] for key in data["card_ids"]),
                    "method": data["method"],
                }
            case ["pairing", "sessions", _, action]:
                values = {
                    "op": f"{action}_pairing",
                    "reader": self._readers[data["reader_id"]],
                }
            case _:
                raise ValueError
        return (_step(values | {"at_ms": now}),)

    @staticmethod
    def _map(mapping: dict[str, str], key: str, alias: str) -> None:
        if (key in mapping and mapping[key] != alias) or (
            key not in mapping and alias in mapping.values()
        ):
            raise ValueError
        mapping[key] = alias

    def _create(self, view: CardView, now: int) -> tuple[s.Step, ...]:
        if (
            view.target.server_id != SERVER.id
            or view.current_design.design != DesignSpec()
        ):
            raise ValueError
        title = ITEM_ALIASES[view.target.media_key]
        if self.room.plex.library.title(view.target.media_key).kind != view.target.kind:
            raise ValueError
        self._serial += 1
        alias = f"card-{self._serial}"
        self._cards[view.id] = alias
        self._titles[alias] = title
        created = _step(
            {"op": "create_card", "at_ms": now, "card": alias, "title": title}
        )
        if view.playback_overrides == PlaybackOverrides():
            return (created,)
        return created, s.Overrides(
            op="overrides", at_ms=now, card=alias, overrides=view.playback_overrides
        )
