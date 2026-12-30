# SPDX-License-Identifier: AGPL-3.0-only
"""Deliver real server transitions to the current Beepcorn child only."""

import asyncio
from collections.abc import Callable, Mapping

from beepcorn.playback_api import Pipeline
from beepcorn.plex_playback import PlaybackError
from dev.living_room.destination import Destination
from dev.living_room.faults import ALL
from dev.living_room.library import PROFILES
from dev.living_room.player import Client
from dev.living_room.sessions import Control, Sessions, Stream, Transition


class Lifecycle:
    def __init__(
        self,
        sessions: Sessions,
        resolve: Callable[[str], Destination | None],
        clients: Mapping[str, Client],
    ) -> None:
        self.sessions = sessions
        self.world = sessions.world
        self.resolve = resolve
        self.clients = clients
        self._manual: dict[str, str] = {}
        self._tasks: set[asyncio.Task[None]] = set()

    def manual(self, alias: str, stream: Stream) -> bool:
        return self._manual.get(alias) == stream.id

    def attach(self, pipeline: Pipeline) -> None:
        if self.sessions.on_end:
            raise RuntimeError("Playback observer already running")

        def receive(transition: Transition) -> None:
            alias = transition.destination
            port = self.resolve(alias)
            if port:
                # Observe after the server commits and outside any dispatcher lock.
                task = self.world.clock.spawn(
                    self._deliver(pipeline, port, transition), name=f"end-{alias}"
                )
                self._tasks.add(task)
                task.add_done_callback(self._tasks.discard)

        self.sessions.on_end = receive

    async def close(self) -> None:
        self.sessions.on_end = None
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)

    async def _breach(self, port: Destination, transition: Transition) -> None:
        if not port.player.autoplay_possible(transition):
            return
        prior = transition.prior
        alias = transition.destination
        if not (await self.world.faults.apply(alias, "autoplay", ALL)).failed:
            return
        # A faulty client queues the next server item without an app request.
        items = self.sessions.progress(prior.profile_id, prior.title_key)
        for index, item in enumerate(items):
            if item.media_key == prior.media_key:
                next_item = items[(index + 1) % len(items)]
                port.player.inject_autoplay(transition, next_item.media_key)
                return
        raise PlaybackError("item_unavailable")

    async def _deliver(
        self, pipeline: Pipeline, port: Destination, transition: Transition
    ) -> None:
        alias = transition.destination
        revision = transition.revision

        def current() -> bool:
            return (
                self.resolve(alias) is port
                and self.sessions.revision(alias) == revision
                and port.current()
            )

        try:
            if current():
                await self._breach(port, transition)
            if not current():
                self.world.emit("app", alias, "end", "stale", revision=revision)
                return
            evidence = await self.world.faults.apply(alias, "end", ALL, also="plex")
            if not current():
                self.world.emit("app", alias, "end", "stale", revision=revision)
                return
            prior, idle = port.player.ended(transition)
            reason = "unknown" if evidence.blocked else transition.reason
            for _ in range(2 if evidence.duplicate else 1):
                self.world.emit("app", alias, "end", reason, revision=revision)
                await pipeline.ended(port.key, prior, idle, reason)
        except (PlaybackError, OSError):
            # Do not revoke a later, independent session on a delayed failure.
            if current():
                port.player.invalidate()
            self.world.emit("app", alias, "end", "failed", revision=revision)

    def _remote(self, alias: str) -> Client:
        if alias not in self.clients:
            raise PlaybackError("unknown_player")
        return self.clients[alias]

    def _revoke(self, alias: str) -> None:
        # A manual command already advanced the server revision.
        if port := self.resolve(alias):
            port.player.disown()

    def control(
        self, alias: str, action: Control, *, position_ms: int | None = None
    ) -> None:
        self._remote(alias)
        self.sessions.control(
            alias, self.sessions.revision(alias), action, position_ms=position_ms
        )
        self._revoke(alias)
        self.world.emit("remote", alias, action, "applied")

    def _profile(self, alias: str, profile_id: str) -> Client:
        client = self._remote(alias)
        if (
            not any(profile.id == profile_id for profile in PROFILES.values())
            or profile_id in client.unavailable_profiles
            or profile_id in client.blocked_profiles
        ):
            raise PlaybackError("profile_unavailable")
        return client

    def profile(self, alias: str, profile_id: str) -> None:
        client = self._profile(alias, profile_id)
        self.sessions.intervene(alias)
        client.profile_id = profile_id
        self._revoke(alias)
        self.world.emit("remote", alias, "profile", "applied")

    def manual_start(
        self,
        alias: str,
        profile_id: str,
        title_key: str,
        media_key: str,
        offset_ms: int = 0,
    ) -> Stream:
        client = self._profile(alias, profile_id)
        if media_key in client.denied_items or (
            profile_id == PROFILES["restricted"].id and title_key == media_key
        ):
            raise PlaybackError("item_unavailable")
        stream = self.sessions.start(
            alias,
            self.sessions.revision(alias),
            profile_id,
            title_key,
            media_key,
            offset_ms,
        )
        client.profile_id = profile_id
        self._revoke(alias)
        self._manual[alias] = stream.id
        self.world.emit("remote", alias, "start", "applied")
        return stream
