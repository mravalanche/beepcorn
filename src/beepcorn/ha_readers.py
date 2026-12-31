# SPDX-License-Identifier: AGPL-3.0-only
"""Reader adapters scoped to one authenticated Home Assistant connection."""

import asyncio
import re
from collections.abc import Coroutine
from contextlib import suppress
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from anyio import CancelScope
from fastapi import FastAPI
from sqlalchemy import select

from beepcorn.ha_bus import Bus
from beepcorn.home_assistant import HomeAssistantError
from beepcorn.pairing import Method, Pairing, ReaderPort
from beepcorn.playback_api import Cue, Pipeline
from beepcorn.readers import ReaderView, readers
from beepcorn.tag_events import normalise_tag_id, parse_tag_event

_MAX_SCANS = 64
_TAG_PRESENT = "binary_sensor.tag_present"
_LAST_TAG = "sensor.last_tag"
_UID = "sensor.last_tag_uid"
_OPERATION = "sensor.last_operation"
_CANCEL = "button.cancel_tag_operation"
_MODE = "select.mode"
_LIGHT = "light.rgb_light"
_BUZZER = "switch.buzzer"
_VOLUME = "number.volume"
_LED = "switch.led_feedback"
_ROLES = (
    _TAG_PRESENT,
    _LAST_TAG,
    _UID,
    _OPERATION,
    _CANCEL,
    _MODE,
    _LIGHT,
    _BUZZER,
    _VOLUME,
    _LED,
)
# Short, non-musical status signals. Native read feedback belongs to the reader.
_CUES = {
    "success": ([0, 255, 0], "c"),
    "confirm": ([255, 160, 0], "c,p,c"),
    "unknown_tag": ([255, 0, 0], "8c4"),
    "failure": ([255, 0, 0], "c4,p,c4,p,c4"),
}


def _slug(name: object) -> str:
    return (
        re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
        if isinstance(name, str)
        else ""
    )


@dataclass(frozen=True)
class _Device:
    entities: dict[str, str]
    apollo: bool
    write: str | None
    buzz: str | None


def _discover(bus: Bus, device: str) -> _Device:
    info = bus.devices[device]
    prefix = _slug(info.get("name"))
    apollo = "apollo_nfc_1" in prefix or (
        "apollo" in _slug(info.get("manufacturer"))
        and "nfc_1" in _slug(info.get("model"))
    )
    candidates: dict[str, list[str]] = {}
    for key, entry in bus.registry.items():
        if entry.get("device_id") != device or entry.get("disabled_by"):
            continue
        domain, _, name = key.partition(".")
        if apollo and entry.get("platform") != "esphome":
            continue
        label = _slug(entry.get("original_name")) or name
        for role in _ROLES:
            expected_domain, suffix = role.split(".")
            if domain == expected_domain and (
                label == suffix or label.endswith("_" + suffix)
            ):
                candidates.setdefault(role, []).append(key)
    entities = {role: keys[0] for role, keys in candidates.items() if len(keys) == 1}
    unique = (
        prefix
        and sum(_slug(value.get("name")) == prefix for value in bus.devices.values())
        == 1
    )

    def service(suffix: str, parameter: str) -> str | None:
        # ESPHome actions have no target. A duplicated or renamed node must
        # never result in a service being sent to the wrong reader.
        action = f"{prefix}_{suffix}"
        description = bus.services.get("esphome", {}).get(action)
        if (
            apollo
            and unique
            and isinstance(description, dict)
            and isinstance(fields := description.get("fields"), dict)
            and parameter in fields
        ):
            return action
        return None

    return _Device(
        entities,
        apollo,
        service("write_ha_tag", "tag_id"),
        service("play_buzzer", "song_str"),
    )


@dataclass
class _Write:
    session: UUID
    version: int
    tag: str = field(repr=False)
    uid: str = field(repr=False)
    expected: str = field(repr=False)
    operation: str | None = None
    sent: bool = False
    verified: bool = False
    failed: bool = False


class _Reader:
    def __init__(self, owner: "Readers", config: ReaderView):
        self.owner = owner
        self.config = config
        self.device = config.ha_device_id
        self.bus = owner.bus
        self.caps = _discover(self.bus, self.device)
        self.pending: _Write | None = None
        self.retired = False
        self.generation = 0
        self.held_uid: str | None = None
        self.held_tag: str | None = None

    def state(self, role: str) -> str | None:
        value = self.bus.states.get(self.caps.entities.get(role, ""))
        return (
            value.state
            if value and value.state not in ("unknown", "unavailable")
            else None
        )

    @property
    def presence(self) -> bool:
        return _TAG_PRESENT in self.caps.entities and (
            not self.caps.apollo or self.config.apollo_verified
        )

    @property
    def occupied(self) -> bool:
        return self.state(_TAG_PRESENT) == "on"

    @property
    def methods(self) -> tuple[Method, ...]:
        if (
            self.retired
            or not self.bus.connected
            or not self.presence
            or self.state(_TAG_PRESENT) not in ("on", "off")
            or (
                self.caps.apollo
                and _MODE in self.caps.entities
                and self.state(_MODE) != "Read"
                and not (self.pending and self.state(_MODE) == "Write")
            )
        ):
            return ()
        if (
            self.caps.write
            and "press" in self.bus.services.get("button", {})
            and self.state(_MODE) in ("Read", "Write")
            and all(
                (entity := self.bus.states.get(self.caps.entities.get(role, "")))
                and entity.state != "unavailable"
                for role in (_LAST_TAG, _UID, _OPERATION, _CANCEL)
            )
        ):
            return ("phone", "writer")
        return ("phone",)

    def current(self) -> bool:
        return not self.retired and self.bus.connected and self.bus.current()

    def changed(self, entity_ids: set[str]) -> None:
        if not self.presence:
            return
        pending = self.pending
        if pending and pending.sent and self.caps.entities[_OPERATION] in entity_ids:
            operation = self.state(_OPERATION)
            if operation != pending.operation:
                if pending.verified or operation not in (
                    "Waiting for tag",
                    "Write done, verifying",
                    "Write verified",
                ):
                    pending.failed = True
                pending.operation = operation
                pending.verified = operation == "Write verified"
        presence = self.state(_TAG_PRESENT)
        if presence != "on":
            self.generation += 1
            self.held_uid = self.held_tag = None
            if presence == "off":
                self.owner.pairing.removed(self.device)
            else:
                self.owner.pipeline.disconnect(self.device)
        elif self.held_tag and (
            (self.held_uid and self.state(_UID) != self.held_uid)
            or (
                _LAST_TAG in self.caps.entities
                and self.state(_LAST_TAG)
                not in (self.held_tag, pending.expected if pending else self.held_tag)
            )
        ):
            # A substitution without a lift invalidates a pending confirmation.
            self.generation += 1
            self.held_uid = self.held_tag = None
            if pending:
                pending.failed = True
            self.owner.pipeline.disconnect(self.device)

    def write(self, session_id: UUID, version: int, url: str) -> None:
        # Pairing holds its lock and can call us from an HTTP worker thread.
        if (
            not self.held_uid
            or not self.held_tag
            or self.pending
            or "writer" not in self.methods
        ):
            raise OSError("Cannot verify the held sticker.")
        command = _Write(
            session_id,
            version,
            self.held_tag,
            self.held_uid,
            normalise_tag_id(url),
        )
        try:
            self.owner.loop.call_soon_threadsafe(self._enqueue, command)
        except RuntimeError:
            raise OSError("Reader disconnected.") from None

    def _enqueue(self, command: _Write) -> None:
        if not self.retired and self.pending is None:
            self.pending = command
            self.owner.start(self._perform(command))

    def _active(self, command: _Write) -> bool:
        session = self.owner.pairing.current(self.config.id)
        return bool(
            session
            and session.id == command.session
            and session.version == command.version
            and session.status == "verify"
            and self.current()
            and "writer" in self.methods
            and self.state(_TAG_PRESENT) == "on"
            and self.state(_UID) == command.uid
        )

    async def _submit(self, command: _Write) -> None:
        if (
            not self._active(command)
            or self.state(_LAST_TAG) != command.tag
            or self.state(_MODE) != "Read"
            or not self.caps.write
        ):
            command.failed = True
            return
        command.operation = self.state(_OPERATION)
        command.sent = True
        await self.bus.call(
            "esphome", self.caps.write, None, {"tag_id": command.expected}
        )

    async def _perform(self, command: _Write) -> None:
        verified = None
        # A slow acknowledgement must not hide a lift or browser cancellation.
        ack = self.owner.loop.create_task(self._submit(command))
        try:
            async with asyncio.timeout(15):
                while self._active(command) and not command.failed:
                    if ack.done():
                        await ack
                        # Require both the fresh result and actual ID, in either order.
                        if (
                            command.verified
                            and self.state(_LAST_TAG) == command.expected
                            and self.state(_MODE) == "Read"
                        ):
                            self.held_tag = verified = command.expected
                            return
                    await asyncio.sleep(0.1)
        except (HomeAssistantError, TimeoutError):
            pass
        finally:
            if not ack.done():
                ack.cancel()
            self.pending = None
            self.owner.pairing.readback(command.session, command.version, verified)
            await asyncio.gather(ack, return_exceptions=True)
            if (
                command.sent
                and not verified
                and self.current()
                and self.state(_MODE) == "Write"
            ):
                with suppress(HomeAssistantError, TimeoutError):
                    await self.bus.call(
                        "button", "press", self.caps.entities[_CANCEL], {}
                    )

    async def feedback(self, cue: Cue) -> None:
        if (
            cue == "read"
            or not self.caps.apollo
            or not self.config.apollo_verified
            or not self.current()
        ):
            return
        colour, tones = _CUES[cue]
        if (
            self.state(_LED) == "on"
            and self.state(_LIGHT) is not None
            and "turn_on" in self.bus.services.get("light", {})
        ):
            await self.bus.call(
                "light",
                "turn_on",
                self.caps.entities[_LIGHT],
                {"rgb_color": colour, "flash": "short"},
            )
        # ESPHome's custom play_buzzer action bypasses the built-in mute switch.
        if (
            self.caps.buzz
            and self.current()
            and self.owner.pipeline.preferences.feedback
            and self.state(_BUZZER) == "on"
            and 0 < float(self.state(_VOLUME) or 0) <= 100
        ):
            await self.bus.call(
                "esphome",
                self.caps.buzz,
                None,
                {"song_str": f"cue:d=32,o=6,b=120:{tones}"},
            )


class Readers:
    def __init__(self, bus: Bus, app: FastAPI):
        self.bus = bus
        self.loop = asyncio.get_running_loop()
        self.pipeline: Pipeline = app.state.playback
        self.pairing: Pairing = app.state.pairing
        self.ports: dict[str, ReaderPort] = app.state.pairing_ports
        self.active: dict[str, _Reader] = {}
        self.tasks: set[asyncio.Task[None]] = set()
        self.closed = asyncio.Event()
        with self.pairing.engine.connect() as db:
            for row in db.execute(select(readers)).mappings():
                device = row["ha_device_id"]
                if device not in self.bus.devices:
                    continue
                port = _Reader(self, ReaderView.model_validate(row))
                self.active[device] = self.ports[device] = port
                if port.presence:
                    # Never accept a held tag from a reconnect snapshot.
                    self.pairing.disconnect(device)
                    if port.state(_TAG_PRESENT) == "off":
                        self.pairing.removed(device)

    def reasons(self, config: ReaderView) -> list[str]:
        if not self.bus.connected or config.ha_device_id not in self.bus.devices:
            return ["Check the scanner device in Home Assistant."]
        port = _Reader(self, config)
        if port.caps.apollo and not config.apollo_verified:
            return [
                "Scan only. Verify Apollo presence, writing and feedback on disposable stickers before enabling them."
            ]
        if not port.presence:
            return [
                "Scan only. No unique Tag Present sensor. Pair on another reader and use Play on… for active playback."
            ]
        if not port.methods:
            return ["Check Tag Present is available and reports on or off."]
        if port.caps.apollo and "writer" not in port.methods:
            return [
                "Check the unique ESPHome write action, Mode, Last Operation, Last Tag, UID and Cancel Tag Operation."
            ]
        return []

    def start(self, work: Coroutine[Any, Any, None]) -> None:
        task = self.loop.create_task(work)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    async def run(self) -> None:
        try:
            await self.closed.wait()
        finally:
            self.close()
            with CancelScope(shield=True):
                await asyncio.gather(*self.tasks, return_exceptions=True)

    def close(self) -> None:
        if self.closed.is_set():
            return
        self.closed.set()
        for device, port in self.active.items():
            port.retired = True
            self.ports.pop(device, None)
            self.pipeline.disconnect(device)
        self.active.clear()
        for task in self.tasks:
            task.cancel()

    def changed(self, entity_ids: set[str]) -> None:
        for port in self.active.values():
            if entity_ids.intersection(port.caps.entities.values()):
                port.changed(entity_ids)

    def tag(self, data: dict[str, Any]) -> None:
        payload = {"event_type": "tag_scanned", "data": data}
        try:
            event = parse_tag_event(payload)
        except ValueError:
            return
        port = self.active.get(event.device_id)
        if not port or not port.current():
            return
        if len(self.tasks) >= _MAX_SCANS:
            self.pipeline.disconnect(event.device_id)
            return
        generation = port.generation
        if port.presence:
            if port.state(_TAG_PRESENT) != "on" or (
                _LAST_TAG in port.caps.entities
                and port.state(_LAST_TAG) != event.tag_id
            ):
                return
            if port.held_tag is not None:
                return
            port.held_tag = event.tag_id
            port.held_uid = port.state(_UID)
            if self.pairing.current(port.config.id):
                # Consume provisioning taps at receipt. A browser cancellation
                # before the next event-loop turn must not turn one into play.
                self.pairing.present(event.device_id, event.tag_id)
                return

        async def scan() -> None:
            if port.current() and generation == port.generation:
                await self.pipeline.scan(payload, scan_only=not port.presence)

        self.start(scan())

    async def feedback(self, device: str, cue: Cue) -> None:
        port = self.active.get(device)
        if port and self.pipeline.preferences.feedback:
            try:
                await port.feedback(cue)
            except HomeAssistantError:
                raise OSError("Reader feedback unavailable.") from None
