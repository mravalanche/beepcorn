# SPDX-License-Identifier: AGPL-3.0-only
"""TV and Shield device effects, independent of Beepcorn's playback policy."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from typing import Literal

from beepcorn.android_tv import Command, TVState
from beepcorn.scan_dispatcher import DestinationSnapshot
from dev.living_room.faults import ALL, OBSERVED, Effects
from dev.living_room.ha_bus import HABus, Service
from dev.living_room.ha_peer import ROOMS
from dev.living_room.world import World

Action = Command | Literal["home", "off"]
Manual = Literal["power", "player", "network", "input", "app", "ready"]


@dataclass(frozen=True, slots=True)
class TV:
    power: bool = False
    input_source: str = "HDMI 2"


@dataclass(frozen=True, slots=True)
class Shield:
    power: bool = False
    network: bool = True
    app: Literal["home", "plex"] = "home"
    ready: bool = False


@dataclass(slots=True)
class _Request:
    action: Action
    intervention: int
    epoch: int
    accepted: bool = False


def _state(value: bool) -> str:
    return "on" if value else "off"


class Television:
    def __init__(
        self, world: World, bus: HABus, room: str, on_intervention: Callable[[], None]
    ):
        self.world = world
        self.bus = bus
        self.room = room
        self.entities = ROOMS[room]
        self.player = "shield" if room == "lounge" else "study-shield"
        self.on_intervention = on_intervention
        self.tv = TV()
        self.shield = Shield()
        self.tv_online = True
        self.player_online = True
        self.automatic_wake = False
        self.automatic_ready = True
        self.delay_ms: dict[Action, int] = {}
        self.observation_delay_ms = 0
        self.failed: set[Action] = set()
        self.ignored: set[Action] = set()
        self._intervention = 0
        self._request: ContextVar[_Request | None] = ContextVar("request", default=None)
        self._guard: ContextVar[Callable[[], bool] | None] = ContextVar(
            "guard", default=None
        )

    def _physical(self) -> dict[str, str]:
        entities = self.entities
        return {
            entities.tv_entity_id: _state(self.tv.power),
            entities.input_entity_id: self.tv.input_source,
            entities.player_entity_id: _state(self.shield.power),
            entities.app_entity_id: self.shield.app,
            entities.ready_entity_id: _state(self.shield.ready),
            entities.network_entity_id: _state(self.shield.network),
        }

    @property
    def available(self) -> bool:
        return (
            self.tv_online
            and self.player_online
            and self.shield.network
            and self.bus.ready
            and all(
                self.bus.states.get(key) == value
                for key, value in self._physical().items()
            )
        )

    @property
    def prepared(self) -> bool:
        return (
            self.available
            and self.tv.power
            and self.tv.input_source == self.entities.input_source
            and self.shield.power
            and self.shield.app == "plex"
            and self.shield.ready
        )

    def entities_now(self) -> dict[str, str | None]:
        """Compute the current sensor state without publishing an observation."""
        changes: dict[str, str | None] = dict(self._physical())
        tv_keys = {self.entities.tv_entity_id, self.entities.input_entity_id}
        for key in changes:
            online = self.tv_online if key in tv_keys else self.player_online
            if not online:
                changes[key] = None
        return changes

    async def sync(self) -> None:
        """Publish a fresh observation including positive losses of required entities."""
        await self.bus.peer.update(
            self.entities_now(), delay_ms=self.observation_delay_ms
        )

    async def _fault(self, effect: Effects, player: bool) -> None:
        if effect.disconnect:
            await self.set_online("shield" if player else "tv", False)
        if effect.blocked:
            raise ConnectionError("Missing or conflicting television state")

    async def observe(self) -> TVState:
        faults = self.world.faults
        await self._fault(await faults.apply(self.room, "state", ALL), False)
        await self._fault(
            await faults.apply(
                self.player, ("observe", "state", "network", "ready"), ALL
            ),
            True,
        )
        if not self.available:
            self.world.emit("ha", self.room, "observe", "unavailable")
            raise ConnectionError("Missing or conflicting television state")
        values = self.bus.states
        entities = self.entities
        return TVState(
            values[entities.player_entity_id] == "on",
            values[entities.tv_entity_id] == "on",
            values[entities.input_entity_id] == entities.input_source,
            values[entities.app_entity_id] == "plex",
            values[entities.ready_entity_id] == "on",
        )

    @contextmanager
    def guard(self, predicate: Callable[[], bool]) -> Iterator[None]:
        """The destination binds its expected revision and configuration to this command."""
        token = self._guard.set(predicate)
        try:
            yield
        finally:
            self._guard.reset(token)

    def _current(self, request: _Request) -> bool:
        guard = self._guard.get()
        return (
            self._intervention == request.intervention
            and self.bus.peer.epoch == request.epoch
            and self.available
            and (guard is None or guard())
        )

    def accept(self, service: Service) -> bool:
        """The HA peer calls this in the initiating request's context."""
        request = self._request.get()
        if (
            not request
            or service.device != self.room
            or service.command != request.action
            or request.accepted
            or request.action in self.failed
            or not self._current(request)
        ):
            return False
        request.accepted = True
        return True

    async def send(self, command: Command) -> None:
        await self._issue(command)

    async def end_action(
        self, action: Literal["off", "home"], expected: DestinationSnapshot
    ) -> None:
        if (
            self._guard.get() is None
            or not expected.available
            or expected.session is not None
        ):
            raise ConnectionError("End action requires a guarded idle destination")
        await self._issue(action)

    async def _issue(self, action: Action) -> None:
        request = _Request(action, self._intervention, self.bus.peer.epoch)
        player_command = action in ("wake_player", "launch_plex", "home")
        target = self.player if player_command else self.room
        source: Literal["shield", "tv"] = "shield" if player_command else "tv"
        if not self._current(request):
            raise ConnectionError("Stale command")
        self.world.emit(source, target, action, "attempt")
        token = self._request.set(request)
        try:
            await self._fault(
                await self.world.faults.apply(target, action), player_command
            )
            if not self._current(request):
                raise ConnectionError("Stale command")
            await self.bus.call(self.room, action)
        except OSError:
            self.world.emit(source, target, action, "failed")
            raise
        finally:
            self._request.reset(token)
        # The service acknowledgement and actual effect are separate. Await the
        # accepted command within the original preparation or end-action scope.
        if not request.accepted:
            raise ConnectionError("Uncorrelated service result")
        if delay := self.delay_ms.get(action):
            await self.world.clock.sleep(delay / 1000)
        if not self._current(request):
            self.world.emit(source, target, action, "stale")
            raise ConnectionError("Destination changed during command")
        if action in self.ignored:
            self.world.emit(source, target, action, "ignored")
            return
        match action:
            case "wake_player":
                self.shield = replace(self.shield, power=True)
                if self.automatic_wake and not self.tv.power:
                    self.tv = replace(self.tv, power=True)
                    self.world.changed(self.room)
                    self.world.emit("tv", self.room, "power", "applied")
            case "wake_tv":
                self.tv = replace(self.tv, power=True)
            case "select_input":
                self.tv = replace(self.tv, input_source=self.entities.input_source)
            case "launch_plex":
                if not self.shield.power:
                    raise ConnectionError("Player asleep")
                self.shield = replace(
                    self.shield, app="plex", ready=self.automatic_ready
                )
            case "home":
                self.shield = replace(self.shield, app="home", ready=False)
            case "off":
                self.tv = replace(self.tv, power=False)
        self.world.changed(target)
        self.world.emit(source, target, action, "applied")
        await self._fault(
            await self.world.faults.apply(target, action, OBSERVED), player_command
        )
        if (
            self._intervention != request.intervention
            or self.bus.peer.epoch != request.epoch
        ):
            raise ConnectionError("Stale television response")
        await self.sync()

    def _intervene(self, target: str) -> None:
        self._intervention += 1
        self.world.changed(target)
        self.on_intervention()

    async def set_online(
        self, component: Literal["tv", "shield"], online: bool
    ) -> None:
        if type(online) is not bool or component not in ("tv", "shield"):
            raise ValueError("Unknown availability")
        if component == "tv":
            self.tv_online = online
            target = self.room
        else:
            self.player_online = online
            target = self.player
        self._intervene(target)
        self.world.emit("remote", target, "availability", "applied")
        await self.sync()

    async def manual(self, control: Manual, value: bool | str) -> None:
        """A remote action revokes ownership even when selecting the same input."""
        target = self.player
        match control, value:
            case "power", bool():
                self.tv = replace(self.tv, power=value)
                target = self.room
            case "input", str() if value in ("HDMI 1", "HDMI 2"):
                self.tv = replace(self.tv, input_source=value)
                target = self.room
            case "player", bool():
                self.shield = (
                    replace(self.shield, power=value)
                    if value
                    else Shield(network=self.shield.network)
                )
            case "network", bool():
                self.shield = replace(
                    self.shield, network=value, ready=self.shield.ready and value
                )
            case "app", "plex" if self.shield.power and self.shield.network:
                self.shield = replace(
                    self.shield, app="plex", ready=self.automatic_ready
                )
            case "app", "home":
                self.shield = replace(self.shield, app="home", ready=False)
            case "ready", bool() if not value or (
                self.shield.power and self.shield.network and self.shield.app == "plex"
            ):
                self.shield = replace(self.shield, ready=value)
            case _:
                raise ValueError("Invalid manual television control")
        self._intervene(target)
        self.world.emit("remote", target, "state", "applied")
        await self.sync()
