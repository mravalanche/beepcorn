# SPDX-License-Identifier: AGPL-3.0-only
"""Translate saved Beepcorn identifiers into one guarded set of device ports."""

from collections.abc import Callable
from contextvars import ContextVar
from typing import Literal

from sqlalchemy import Engine, select

from beepcorn.android_tv import Command, TVState
from beepcorn.cards import cards
from beepcorn.catalogue import catalogue_items
from beepcorn.media_selector import MediaProgress
from beepcorn.playback_policy import PlaybackOverrides
from beepcorn.plex_playback import PlaybackError
from beepcorn.plex_settings import read_stored_settings
from beepcorn.readers import readers
from beepcorn.scan_dispatcher import DestinationSnapshot, PlaybackIntent
from dev.living_room.faults import ALL
from dev.living_room.library import PROFILES, SERVER
from dev.living_room.player import Client, Player
from dev.living_room.plex_transport import (
    ACCOUNT_TOKEN,
    RESTRICTED_TOKEN,
    PlexTransport,
)
from dev.living_room.sessions import Sessions
from dev.living_room.television import Television


class Destination:
    def __init__(
        self,
        engine: Engine,
        key: str,
        television: Television,
        sessions: Sessions,
        transport: PlexTransport,
        client: Client,
        *,
        current: Callable[[], bool],
        on_loss: Callable[[], None],
        reader_allowed: Callable[[str, str], bool] | None = None,
    ):
        self.engine = engine
        self.key = key
        self.television = television
        self.sessions = sessions
        self.transport = transport
        self.current = current
        self.reader_allowed = reader_allowed
        self._intent: ContextVar[PlaybackIntent | None] = ContextVar(
            "intent", default=None
        )
        self._player = Player(
            sessions,
            television.room,
            key,
            current=current,
            online=lambda: (
                transport.online
                and transport.identity == SERVER.id
                and television.available
            ),
            resolve=self._resolve_start,
            check_profile=self._check_profile,
            client=client,
            on_loss=on_loss,
        )

    @property
    def player(self) -> Player:
        return self._player

    @property
    def tv(self) -> "Destination":
        return self

    async def snapshot(self) -> DestinationSnapshot:
        result = await self.sessions.world.faults.apply(
            self.television.room, "snapshot", ALL
        )
        if result.blocked:
            return DestinationSnapshot(
                self.sessions.revision(self.television.room), available=False
            )
        return self.player.snapshot()

    def _target(self, intent: PlaybackIntent) -> str:
        if intent.binding_current and not intent.binding_current():
            raise PlaybackError("configuration_changed")
        if self.reader_allowed and not self.reader_allowed(intent.reader_id, self.key):
            raise PlaybackError("reader_changed")
        if intent.destination_id != self.key or not self.current():
            raise PlaybackError("destination_changed")
        with self.engine.connect() as db:
            saved = read_stored_settings(db)
            selection = saved.selection
            token = saved.token.get_secret_value() if saved.token else None
            expected_account = {
                ACCOUNT_TOKEN: PROFILES["account"].id,
                RESTRICTED_TOKEN: PROFILES["restricted"].id,
            }.get(token or "")
            if (
                not selection
                or selection.server_id != SERVER.id
                or selection.server_url not in SERVER.https_origins
                or selection.account_profile_id != expected_account
            ):
                raise PlaybackError("server_unavailable")
            if token == RESTRICTED_TOKEN and intent.profile_id != expected_account:
                raise PlaybackError("profile_unavailable")
            if not db.scalar(
                select(readers.c.id).where(
                    readers.c.id == intent.reader_id,
                    readers.c.destination_id == self.key,
                    readers.c.plex_profile_id == intent.profile_id,
                    readers.c.role.in_(("both", "playback")),
                )
            ):
                raise PlaybackError("reader_changed")
            row = db.execute(
                select(cards.c.media_key, cards.c.playback_overrides)
                .join(
                    catalogue_items,
                    (catalogue_items.c.rating_key == cards.c.media_key)
                    & (catalogue_items.c.server_id == cards.c.server_id)
                    & (catalogue_items.c.kind == cards.c.kind),
                )
                .where(
                    cards.c.id == intent.card.id,
                    cards.c.kind == intent.card.kind,
                    cards.c.server_id == selection.server_id,
                    catalogue_items.c.account_profile_id
                    == selection.account_profile_id,
                    catalogue_items.c.library_id.in_(selection.library_ids),
                    catalogue_items.c.missing.is_(False),
                )
            ).one_or_none()
        if not row or PlaybackOverrides.model_validate(row.playback_overrides) != (
            intent.card.overrides or PlaybackOverrides()
        ):
            raise PlaybackError("item_unavailable")
        try:
            title = self.sessions.library.title(row.media_key)
        except KeyError:
            raise PlaybackError("item_unavailable") from None
        if (
            title.kind != intent.card.kind
            or title.library_id not in selection.library_ids
        ):
            raise PlaybackError("item_unavailable")
        return title.rating_key

    def _check_profile(self, profile_id: str) -> None:
        intent = self._intent.get()
        if (
            not intent
            or profile_id != intent.profile_id
            or not self.television.prepared
        ):
            raise PlaybackError("destination_changed")
        self._target(intent)

    def _resolve_start(self, card_id: int) -> str:
        intent = self._intent.get()
        if not intent or intent.card.id != card_id or not self.television.prepared:
            raise PlaybackError("destination_changed")
        return self._target(intent)

    async def progress(self, intent: PlaybackIntent) -> tuple[MediaProgress, ...]:
        result = await self.sessions.world.faults.apply(
            self.television.room, "progress", ALL, also="plex"
        )
        if result.blocked:
            raise PlaybackError("progress_unavailable")
        key = self._target(intent)
        if self.player.snapshot() != intent.expected:
            raise PlaybackError("destination_changed")
        progress = self.sessions.progress(intent.profile_id, key)
        self._intent.set(intent)
        return progress

    async def observe(self) -> TVState:
        return await self.television.observe()

    async def send(self, command: Command) -> None:
        intent = self._intent.get()
        if not intent:
            raise PlaybackError("invalid_request")

        def valid() -> bool:
            try:
                self._target(intent)
            except PlaybackError:
                return False
            return self.player.snapshot() == intent.expected

        with self.television.guard(valid):
            await self.television.send(command)

    async def control(self, intent: PlaybackIntent) -> None:
        if (
            intent.action not in ("pause", "resume", "restart")
            or not self.television.prepared
        ):
            raise PlaybackError("invalid_control")
        self._target(intent)
        token = self._intent.set(intent)
        try:
            self.player.control(intent.expected, intent.action)
        finally:
            self._intent.reset(token)

    async def stop(self, intent: PlaybackIntent) -> None:
        self._target(intent)
        session = intent.expected.session
        if (
            not self.television.prepared
            or self.player.snapshot() != intent.expected
            or not session
            or session.card_id != intent.card.id
            or session.profile_id != intent.profile_id
            or self.player.client.profile_id != intent.profile_id
        ):
            raise PlaybackError("session_mismatch")
        self.sessions.finish(self.television.room, intent.expected.revision, "stopped")

    async def end_action(
        self, action: Literal["home", "off"], expected: DestinationSnapshot
    ) -> None:
        with self.television.guard(lambda: self.player.snapshot() == expected):
            await self.television.end_action(action, expected)
