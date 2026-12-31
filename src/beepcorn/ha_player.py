# SPDX-License-Identifier: AGPL-3.0-only
"""A destination bound to one HA connection. The pipeline owns serialisation."""

import asyncio
import json
from collections.abc import Callable
from dataclasses import replace
from time import monotonic
from typing import Any, Literal

from fastapi import FastAPI
from sqlalchemy import select

from beepcorn.android_tv import Command, TVState
from beepcorn.cards import cards
from beepcorn.ha_bus import Bus
from beepcorn.ha_screen import Screen, controllable
from beepcorn.media_selector import MediaProgress
from beepcorn.playback_api import Pipeline
from beepcorn.plex_observation import Account, Stream
from beepcorn.plex_playback import PlaybackError, StreamEvidence, StreamRequest
from beepcorn.plex_settings import StoredPlexSettings, read_stored_settings
from beepcorn.readers import DestinationView, destinations
from beepcorn.scan_dispatcher import (
    DestinationSnapshot,
    PlaybackIntent,
)


class Player:
    def __init__(
        self,
        bus: Bus,
        config: DestinationView,
        app: FastAPI,
        *,
        idle_profile: Callable[[str, str], str | None] | None = None,
    ):
        self._idle_profile = idle_profile
        self.screen = Screen(bus, config)
        self.app = app
        self.pipeline: Pipeline = app.state.playback
        self.key = str(config.id)
        self.closed = False
        self._account: Account | None = None
        self._expected_steps: set[Command] = set()
        self._client_state = self._client_fields()
        self._screen_state = self._screen_fields()
        self._state = DestinationSnapshot(0)
        self._intent: PlaybackIntent | None = None
        self._pending: StreamRequest | None = None
        self._started = False
        self._submitted_at = 0.0
        self._target: tuple[str, str] | None = None
        self._show: str | None = None
        self._scanned = False

    @property
    def tv(self):
        return self

    @property
    def player(self):
        return self

    def _settings(self) -> StoredPlexSettings:
        with self.pipeline.engine.connect() as db:
            saved = (
                db.execute(select(destinations).where(destinations.c.id == self.key))
                .mappings()
                .one_or_none()
            )
            if not saved or DestinationView.model_validate(saved) != self.screen.config:
                raise PlaybackError("destination_changed")
            return read_stored_settings(db)

    def reasons(self) -> list[str]:
        result = self.screen.problems()
        try:
            saved = self._settings()
        except PlaybackError:
            return ["Refresh the saved playback destination."]
        if not saved.selection or not (
            self.app.state.plex_token_override or saved.token
        ):
            result.append("Sign in to Plex and select a server and libraries.")
        else:
            try:
                self.screen.identity(saved.selection.server_id)
            except PlaybackError:
                result.append("Select a Plex client registered to the saved server.")
        if self.screen.client_id in self.screen.bus.states:
            client = self.screen.client
            if not controllable(client):
                result.append(
                    "Open Plex on the Shield, scan for clients and check playback controls."
                )
            if not client.attributes.get("username") and self._idle_profile is None:
                result.append(
                    "The active Plex user is unknown. Playback needs a verified client profile."
                )
        try:
            self.screen.state()
        except PlaybackError:
            result.append("Check TV power, input and competing Shield activity.")
        return result

    def _client_fields(self) -> tuple[Any, ...]:
        client = self.screen.bus.states.get(self.screen.client_id)
        if client is None:
            return ()
        return (
            client.state,
            client.attributes.get("username"),
            str(client.attributes.get("media_content_id")),
            controllable(client),
        )

    def _screen_fields(self) -> tuple[Any, ...]:
        c = self.screen.config
        states = self.screen.bus.states
        if not self.screen.roles <= states.keys():
            return ()
        tv, source, player = (
            states[key]
            for key in (c.tv_entity_id, c.input_entity_id, c.player_entity_id)
        )
        return (
            player.state,
            tv.state,
            source.state
            if c.input_entity_id.startswith("select.")
            else source.attributes.get("source"),
            player.attributes.get("app_id"),
        )

    def _lost(self):
        self._state = DestinationSnapshot(self._state.revision + 1)
        self._target = None
        self._pending = None
        self._intent = None
        self._expected_steps.clear()
        self.pipeline.destination_lost(self.key)

    def close(self):
        self.closed = True
        self._account = None
        self._lost()

    def changed(self, entity_ids: set[str]):
        if not self.screen.roles.intersection(entity_ids):
            return
        before, previous = self._screen_state, self._client_state
        self._screen_state = current = self._screen_fields()
        self._client_state = client = self._client_fields()
        if not current or not before or not client or not previous:
            self._lost()
            return
        if previous != client:
            # The app may release the previous stream before reporting the new one.
            if (
                self._target
                and self._account
                and client[1] == self._account.username
                and (client[0], client[2]) == self._target
                and client[3]
            ):
                self._started = True
            elif not (
                client[0] == "idle"
                and not client[1]
                and (
                    (self._pending and not self._started)
                    or (self._target and self._target[0] == "idle")
                    or (
                        previous[0] in ("unknown", "unavailable", "idle")
                        and self._intent
                    )
                )
            ):
                self._lost()
                return
        if before == current:
            return
        try:
            state = self.screen.state()
        except PlaybackError:
            self._lost()
            return
        transitions: tuple[tuple[Command, bool], ...] = (
            ("wake_player", state.player_on),
            ("wake_tv", state.tv_on),
            ("select_input", state.input_selected),
            ("launch_plex", state.plex_open),
        )
        for index, (step, ok) in enumerate(transitions):
            if before[index] == current[index]:
                continue
            # Android TV may wake the panel by CEC. That never grants off authority.
            waking = (
                "wake_player" in self._expected_steps
                or "wake_tv" in self._expected_steps
            )
            if step in self._expected_steps and ok:
                continue
            if waking and (
                (index == 1 and state.tv_on) or (index in (2, 3) and not before[index])
            ):
                continue
            self._lost()
            return

    async def _access(self) -> Account:
        saved = self._settings()
        if self.closed or self.screen.problems() or not saved.selection:
            raise PlaybackError("destination_unavailable")
        self.screen.identity(saved.selection.server_id)
        self.screen.state()
        if self._account and self._account.revision != saved.revision:
            self._account = None
            self._lost()
            raise PlaybackError("configuration_changed")
        if not self._account or monotonic() >= self._account.expires:
            self._account = await Account.verify(
                saved, self.app.state.plex_token_override, self.app.state.plex_transport
            )
        return self._account

    async def _read(self) -> Stream | None:
        account = await self._access()
        stream = await account.stream(self.screen.identity(account.selection.server_id))
        if (
            self.closed
            or not self.screen.bus.connected
            or self._settings().revision != account.revision
        ):
            raise PlaybackError("state_lost")
        return stream

    def _matches(self, stream: Stream | None) -> bool:
        client = self.screen.client
        if not stream:
            return client.state in (
                "idle",
                "unavailable",
            ) and not client.attributes.get("username")
        state = self.screen.state()
        return bool(
            self._account
            and state.player_on
            and state.tv_on
            and state.input_selected
            and state.plex_open
            and self._client_fields()
            == (
                stream.session.status,
                self._account.username,
                stream.session.media_key,
                True,
            )
        )

    async def snapshot(self) -> DestinationSnapshot:
        stream = await self._read()
        if not self._matches(stream):
            self._lost()
            raise PlaybackError("conflicting_evidence")
        current = self._state.session
        actual = stream.session if stream else None
        if (
            current
            and actual
            and actual == replace(current, card_id=None, remaining_episodes=None)
        ):
            return self._state
        if actual != current:
            self._state = DestinationSnapshot(self._state.revision + 1, actual)
        return self._state

    def _guard(self, intent: PlaybackIntent | None) -> None:
        if (
            not intent
            or self.closed
            or self._state != intent.expected
            or self.key != intent.destination_id
            or not self._account
            or self._account.selection.account_profile_id != intent.profile_id
            or self._settings().revision != self._account.revision
            or intent.binding_current
            and not intent.binding_current()
        ):
            raise PlaybackError("state_lost")

    async def progress(self, intent: PlaybackIntent) -> tuple[MediaProgress, ...]:
        self._guard(intent)
        if not intent.expected.session and self._idle_profile is None:
            raise PlaybackError("profile_unknown")
        account = await self._access()
        with self.pipeline.engine.connect() as db:
            key = db.scalar(
                select(cards.c.media_key).where(
                    cards.c.id == intent.card.id,
                    cards.c.server_id == account.selection.server_id,
                    cards.c.kind == intent.card.kind,
                )
            )
        if not key:
            raise PlaybackError("item_unavailable")
        self._intent = intent
        self._scanned = False
        self._expected_steps.clear()
        self._show = key if intent.card.kind == "series" else None
        if self._show:
            if not await self.single_item_supported():
                raise PlaybackError("unbounded_queue")
            return await account.episodes(key)
        return (await account.item(key, "movie"),)

    async def observe(self) -> TVState:
        self._guard(self._intent)
        state = self.screen.state()
        button = self.screen.config.scan_entity_id
        if (
            state.player_on
            and state.tv_on
            and state.input_selected
            and state.plex_open
            and not state.ready
            and button
            and not self._scanned
        ):
            await self.snapshot()
            self._guard(self._intent)
            self._scanned = True
            await self.screen.call(button, "press")
        return state

    async def send(self, command: Command):
        self._guard(self._intent)
        self._expected_steps.add(command)
        await self.screen.prepare(command)

    async def single_item_supported(self) -> bool:
        # continuous=false is not evidence of client post-play containment.
        return False

    def _idle_identity(self) -> str | None:
        # Stock HA clears username on stop. Only a separate, live client
        # observation can establish an idle identity. Never reuse the last user.
        if not self._idle_profile or not self._account or not self.screen.state().ready:
            return None
        server = self._account.selection.server_id
        return self._idle_profile(server, self.screen.identity(server))

    async def active_profile(self) -> str | None:
        stream = await self._read()
        if not self._matches(stream):
            return None
        return stream.session.profile_id if stream else self._idle_identity()

    async def switch_profile(self, profile_id: str, expected: DestinationSnapshot):
        # HA's username affects the server lookup only.
        raise PlaybackError("profile_switch_unverified")

    async def visible(self, profile_id: str, media_key: str) -> bool:
        account = await self._access()
        if profile_id != account.selection.account_profile_id:
            return False
        await account.item(
            media_key, "episode" if self._show else "movie", show=self._show
        )
        return True

    async def start(self, request: StreamRequest):
        await self.snapshot()
        self._guard(self._intent)
        if (
            not self._intent
            or not self._account
            or request.expected != self._state
            or self.key != request.destination_id
            or request.profile_id != self._intent.profile_id
            or request.card_id != self._intent.card.id
            or (
                self._state.session.profile_id
                if self._state.session
                else self._idle_identity()
            )
            != request.profile_id
        ):
            raise PlaybackError("profile_unknown")
        self._expected_steps.clear()
        selection = request.selection
        payload = {
            "plex_key": int(selection.media_key),
            "username": self._account.username,
            "continuous": False,
            "resume": False,
            "offset": selection.offset_ms / 1000,
        }
        self._pending = request
        self._submitted_at = monotonic()
        self._started = False
        self._target = ("playing", selection.media_key)
        try:
            await self.screen.call(
                self.screen.client_id,
                "play_media",
                media_content_type="episode" if self._show else "movie",
                media_content_id=json.dumps(payload),
            )
        except BaseException:
            self._lost()
            raise

    async def observe_start(self, request_id: str) -> StreamEvidence:
        request = self._pending
        if not request or request.request_id != request_id:
            raise PlaybackError("unknown_request")
        try:
            while True:
                stream = await self._read()
                self._guard(self._intent)
                prior = request.expected.session
                if stream and (not prior or stream.session.id != prior.id):
                    actual = stream.session
                    selection = request.selection
                    elapsed_ms = int((monotonic() - self._submitted_at) * 1000)
                    if (
                        actual.media_key != selection.media_key
                        or actual.status != "playing"
                        or not selection.offset_ms - 2000
                        <= stream.position_ms
                        <= selection.offset_ms + elapsed_ms + 2000
                    ):
                        raise PlaybackError("unexpected_stream")
                    if self._started and self._matches(stream):
                        self._state = DestinationSnapshot(
                            self._state.revision + 1,
                            replace(
                                actual,
                                card_id=request.card_id,
                                remaining_episodes=selection.episode_budget,
                            ),
                        )
                        return StreamEvidence(self.key, self._state)
                await asyncio.sleep(0.25)
        except BaseException:
            self._lost()
            raise
        finally:
            self._target = self._pending = None

    async def _transport(
        self, intent: PlaybackIntent, service: str, status: str, **data: Any
    ):
        await self.snapshot()
        self._guard(intent)
        prior = self._state.session
        if (
            not prior
            or prior.card_id != intent.card.id
            or prior.profile_id != intent.profile_id
        ):
            raise PlaybackError("session_mismatch")
        self._target = (status, prior.media_key)
        try:
            await self.screen.call(self.screen.client_id, service, **data)
            while True:
                stream = await self._read()
                self._guard(intent)
                if stream and (
                    stream.session.id != prior.id
                    or stream.session.media_key != prior.media_key
                ):
                    raise PlaybackError("session_mismatch")
                if self._matches(stream):
                    if not stream and status == "idle":
                        self._state = DestinationSnapshot(self._state.revision + 1)
                        return
                    if (
                        stream
                        and stream.session.status == status
                        and (not data or stream.position_ms <= 2000)
                    ):
                        self._state = DestinationSnapshot(
                            self._state.revision + 1,
                            replace(prior, status=stream.session.status),
                        )
                        return
                await asyncio.sleep(0.25)
        except BaseException:
            self._lost()
            raise
        finally:
            self._target = None

    async def control(self, intent: PlaybackIntent):
        owner = self.pipeline.owners.get(self.key)
        if not owner or not owner.current or owner.current.observed != intent.expected:
            raise PlaybackError("ownership_lost")
        authorised = owner.current

        def current() -> bool:
            original = authorised.intent.binding_current
            incoming = intent.binding_current
            return (
                owner.current is authorised
                and (original is None or original())
                and (incoming is None or incoming())
            )

        command = replace(intent, binding_current=current)
        async with asyncio.timeout(15):
            if intent.action == "pause":
                await self._transport(command, "media_pause", "paused")
            elif intent.action == "resume":
                await self._transport(command, "media_play", "playing")
            elif intent.action == "restart" and intent.expected.session:
                status = intent.expected.session.status
                await self._transport(command, "media_seek", status, seek_position=0)
                if status == "paused":
                    await self._transport(
                        replace(command, expected=self._state), "media_play", "playing"
                    )
            else:
                raise PlaybackError("invalid_action")

    async def stop(self, intent: PlaybackIntent):
        await self._transport(intent, "media_stop", "idle")

    async def end_action(
        self, action: Literal["home", "off"], expected: DestinationSnapshot
    ):
        if expected.session or await self.snapshot() != expected:
            raise PlaybackError("state_lost")
        self._guard(replace(self._intent, expected=expected) if self._intent else None)
        c = self.screen.config
        if action == "off":
            await self.screen.call(c.tv_entity_id, "turn_off")
        elif c.remote_entity_id:
            await self.screen.call(c.remote_entity_id, "send_command", command="HOME")
        else:
            raise PlaybackError("remote_unavailable")

    async def monitor(self):
        while not self.closed:
            await asyncio.sleep(2)
            owner = self.pipeline.owners.get(self.key)
            if not owner or not owner.current:
                continue
            async with self.pipeline.dispatcher.lock(self.key):
                if not owner.current or self.closed:
                    continue
                try:
                    async with asyncio.timeout(5):
                        owned = owner.current
                        if await self.snapshot() != owned.observed:
                            # An idle entity and a vanished server session cannot
                            # distinguish natural completion from a manual stop.
                            self._lost()
                except (OSError, RuntimeError, ValueError, PlaybackError):
                    self._lost()
