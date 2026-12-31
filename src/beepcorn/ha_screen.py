# SPDX-License-Identifier: AGPL-3.0-only
"""Resolve HA control roles and observe Android TV preparation."""

from typing import Any

from beepcorn.android_tv import Command, TVState
from beepcorn.ha_bus import Bus, Entity
from beepcorn.home_assistant import HomeAssistantError
from beepcorn.plex_playback import PlaybackError
from beepcorn.readers import DestinationView

# HA MediaPlayerEntityFeature. PLAY_MEDIA alone also appears on browse-only clients.
TRANSPORT = 1 | 2 | 512 | 4096 | 16384  # pause, seek, play_media, stop, play
PLEX = "com.plexapp.android"
LAUNCHERS = {
    "com.google.android.tvlauncher",
    "com.google.android.apps.tv.launcherx",
    "com.google.android.leanbacklauncher",
}


def controllable(client: Entity) -> bool:
    mask = client.attributes.get("supported_features")
    return (
        client.state in ("playing", "paused", "idle")
        and type(mask) is int
        and mask & TRANSPORT == TRANSPORT
    )


class Screen:
    def __init__(self, bus: Bus, config: DestinationView):
        self.bus = bus
        self.config = config
        self.client_id = config.plex_entity_id or ""
        self.roles = {
            config.player_entity_id,
            config.tv_entity_id,
            config.input_entity_id,
            self.client_id,
        }
        if config.remote_entity_id:
            self.roles.add(config.remote_entity_id)

    @property
    def client(self) -> Entity:
        return self.entity(self.client_id)

    def entity(self, key: str) -> Entity:
        if not self.bus.connected or key not in self.bus.states:
            raise PlaybackError("entity_unavailable")
        return self.bus.states[key]

    def identity(self, server_id: str) -> str:
        entry = self.bus.registry.get(self.client_id, {})
        uid = entry.get("unique_id")
        if (
            entry.get("platform") != "plex"
            or not isinstance(uid, str)
            or not uid.startswith(server_id + ":")
            or uid.count(":") != 1
            or not uid.split(":")[1]
        ):
            raise PlaybackError("plex_client_mismatch")
        if (
            sum(
                item.get("platform") == "plex" and item.get("unique_id") == uid
                for item in self.bus.registry.values()
            )
            != 1
        ):
            raise PlaybackError("ambiguous_client")
        return uid.split(":")[1]

    def problems(self) -> list[str]:
        c = self.config
        result: list[str] = []
        if not self.bus.connected:
            return ["Reconnect Home Assistant."]
        player = self.bus.registry.get(c.player_entity_id, {})
        if (
            not c.player_entity_id.startswith("media_player.")
            or player.get("platform") != "androidtv_remote"
        ):
            result.append("Select the Android TV Remote media player for the Shield.")
        if c.remote_entity_id:
            remote = self.bus.registry.get(c.remote_entity_id, {})
            if (
                remote.get("platform") != "androidtv_remote"
                or not player.get("device_id")
                or remote.get("device_id") != player.get("device_id")
            ):
                result.append("Select the remote from the same Android TV device.")
        if c.scan_entity_id:
            scan = self.bus.registry.get(c.scan_entity_id, {})
            client = self.bus.registry.get(self.client_id, {})
            if (
                scan.get("platform") != "plex"
                or not scan.get("config_entry_id")
                or scan.get("config_entry_id") != client.get("config_entry_id")
                or scan.get("unique_id")
                != "plex-scan_clients-" + str(client.get("unique_id")).partition(":")[0]
                or c.scan_entity_id not in self.bus.states
            ):
                result.append("Choose the client scan button for the same Plex server.")
        if not c.tv_entity_id.startswith(("media_player.", "switch.")):
            result.append("Choose a TV media player or switch for power.")
        if not c.input_entity_id.startswith(("media_player.", "select.")):
            result.append("Choose a TV media player or select for the input.")
        for role, key in (
            ("TV", c.tv_entity_id),
            ("TV input", c.input_entity_id),
            ("Android TV", c.player_entity_id),
            ("remote", c.remote_entity_id),
        ):
            if key and (
                key not in self.bus.states
                or self.bus.states[key].state in ("unavailable", "unknown")
            ):
                result.append(f"Check the {role} entity in Home Assistant.")
        if self.client_id not in self.bus.states:
            result.append("Map an available Plex client entity.")
        source = self.bus.states.get(c.input_entity_id)
        if source:
            options = source.attributes.get(
                "options" if c.input_entity_id.startswith("select.") else "source_list"
            )
            if isinstance(options, list) and options and c.input_source not in options:
                result.append("Choose an input listed for this TV.")
        if "play_media" not in self.bus.services.get("media_player", {}):
            result.append("Check access to the Home Assistant play media action.")
        return result

    def state(self) -> TVState:
        c = self.config
        tv, source, player = (
            self.entity(key)
            for key in (c.tv_entity_id, c.input_entity_id, c.player_entity_id)
        )
        if (
            tv.state not in {"off", "standby", "on", "idle"}
            or player.state not in {"on", "off"}
            or source.state
            in {"unknown", "unavailable", "playing", "paused", "buffering"}
        ):
            raise PlaybackError("screen_busy")
        app = player.attributes.get("app_id")
        if app is not None and not isinstance(app, str):
            raise PlaybackError("unknown_app")
        if player.state == "on" and not app:
            raise PlaybackError("unknown_app")
        if player.state == "on" and app != PLEX and app not in LAUNCHERS:
            raise PlaybackError("another_app")
        selected = (
            source.state
            if c.input_entity_id.startswith("select.")
            else source.attributes.get("source")
        )
        return TVState(
            player.state == "on",
            tv.state not in {"off", "standby"},
            selected == c.input_source,
            app == PLEX,
            controllable(self.client),
        )

    async def call(self, key: str, service: str, **data: Any):
        domain = key.split(".")[0]
        if service not in self.bus.services.get(domain, {}) or not self.bus.connected:
            raise PlaybackError("missing_action")
        try:
            await self.bus.call(domain, service, key, data)
        except HomeAssistantError:
            raise PlaybackError("ha_action_failed") from None

    async def prepare(self, command: Command) -> None:
        c = self.config
        state = self.state()
        if command == "wake_player" and not state.player_on:
            await self.call(c.player_entity_id, "turn_on")
        elif command == "wake_tv" and not state.tv_on:
            await self.call(c.tv_entity_id, "turn_on")
        elif command == "select_input" and not state.input_selected:
            if c.input_entity_id.startswith("select."):
                await self.call(
                    c.input_entity_id, "select_option", option=c.input_source
                )
            else:
                await self.call(
                    c.input_entity_id, "select_source", source=c.input_source
                )
        elif command == "launch_plex" and not state.plex_open:
            await self.call(
                c.player_entity_id,
                "play_media",
                media_content_type="url",
                media_content_id="plex://",
            )
        else:
            raise PlaybackError("screen_changed")
