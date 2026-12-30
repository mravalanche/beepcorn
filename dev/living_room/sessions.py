# SPDX-License-Identifier: AGPL-3.0-only
"""Fictional server sessions. One active writer per (profile, item) on this server.

Only a natural end marks an item watched. Stops keep the exact partial offset
and a replay never clears a previous watch. These are modelling assumptions.
"""

from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Literal
from uuid import uuid4

from beepcorn.media_selector import MediaProgress
from beepcorn.plex_playback import PlaybackError
from dev.living_room.clock import Timer
from dev.living_room.library import SERVER, Library
from dev.living_room.world import World

EPOCH_SECONDS = 1_800_000_000
Control = Literal["pause", "buffer", "resume", "seek", "restart", "stop"]
EndReason = Literal["completed", "stopped", "unknown"]


@dataclass(frozen=True, slots=True)
class Stream:
    id: str
    title_key: str
    profile_id: str
    media_key: str
    duration_ms: int
    offset_ms: int
    since_ms: int
    status: Literal["playing", "paused", "buffering"] = "playing"

    def position(self, now_ms: int) -> int:
        elapsed = now_ms - self.since_ms if self.status == "playing" else 0
        return min(self.duration_ms, self.offset_ms + elapsed)


@dataclass(frozen=True, slots=True)
class Transition:
    destination: str
    prior: Stream
    revision: int
    reason: EndReason


class Sessions:
    def __init__(self, world: World, library: Library) -> None:
        self.world = world
        self.library = library
        self._streams: dict[str, Stream] = {}
        self._revisions: dict[str, int] = {}
        self._ends: dict[str, Timer] = {}
        self._history: dict[tuple[str, str, str], MediaProgress] = {}
        self.on_end: Callable[[Transition], None] | None = None

    def history(self) -> tuple[tuple[str, MediaProgress], ...]:
        return tuple((profile, item) for (_, profile, _), item in self._history.items())

    def restore(
        self,
        history: tuple[tuple[str, MediaProgress], ...],
        streams: dict[str, Stream],
    ) -> None:
        """Rebuild only physical end timers, never a Beepcorn association."""
        if self._streams or self._history or self.on_end:
            raise RuntimeError("Sessions already live")
        self._history = {
            (SERVER.id, profile, item.media_key): item for profile, item in history
        }
        for alias, stream in streams.items():
            self._streams[alias] = stream
            self._revisions[alias] = 1
            if timer := self._schedule(alias, stream, 1):
                self._ends[alias] = timer

    def revision(self, destination: str) -> int:
        self.world.actor(destination)
        return self._revisions.get(destination, 0)

    def current(self, destination: str) -> Stream | None:
        return self._streams.get(destination)

    def progress(self, profile_id: str, title_key: str) -> tuple[MediaProgress, ...]:
        try:
            baseline = self.library.progress(profile_id, title_key)
        except KeyError:
            raise PlaybackError("item_unavailable") from None
        result = []
        for item in baseline:
            row = self._history.get((SERVER.id, profile_id, item.media_key), item)
            for stream in self._streams.values():
                if (
                    stream.profile_id == profile_id
                    and stream.media_key == item.media_key
                ):
                    row = replace(
                        row, position_ms=stream.position(self.world.clock.now_ms)
                    )
            result.append(row)
        return tuple(result)

    def _save(self, stream: Stream, *, completed: bool = False) -> None:
        key = (SERVER.id, stream.profile_id, stream.media_key)
        previous = self._history[key]
        now = self.world.clock.now_ms
        self._history[key] = replace(
            previous,
            position_ms=stream.position(now),
            watched=completed or previous.watched,
            last_watched_at=EPOCH_SECONDS + now // 1000
            if completed
            else previous.last_watched_at,
        )

    def _check(self, destination: str, expected: int) -> None:
        if self.revision(destination) != expected:
            raise PlaybackError("destination_changed")

    def _schedule(
        self, destination: str, stream: Stream, revision: int
    ) -> Timer | None:
        if stream.status != "playing":
            return None

        def complete() -> None:
            if self.revision(destination) == revision:
                self.finish(destination, revision, "completed")

        return self.world.clock.call_later(
            stream.duration_ms - stream.offset_ms, complete
        )

    def _replace(
        self,
        destination: str,
        stream: Stream | None,
        action: Control | Literal["playing", "end", "state"],
        reason: EndReason | None = None,
    ) -> int:
        revision = self.revision(destination) + 1
        timer = self._schedule(destination, stream, revision) if stream else None
        if old := self._ends.pop(destination, None):
            old.cancel()
        if prior := self._streams.pop(destination, None):
            self._save(prior, completed=reason == "completed")
        if stream:
            self._streams[destination] = stream
        if timer:
            self._ends[destination] = timer
        self._revisions[destination] = revision
        self.world.changed(destination)
        self.world.emit(
            "plex", destination, action, reason or "applied", revision=revision
        )
        return revision

    def start(
        self,
        destination: str,
        expected: int,
        profile_id: str,
        title_key: str,
        media_key: str,
        offset_ms: int,
    ) -> Stream:
        self._check(destination, expected)
        item = next(
            (
                item
                for item in self.progress(profile_id, title_key)
                if item.media_key == media_key
            ),
            None,
        )
        if (
            not item
            or not item.duration_ms
            or type(offset_ms) is not int
            or not 0 <= offset_ms < item.duration_ms
        ):
            raise PlaybackError("invalid_item")
        if any(
            key != destination
            and stream.profile_id == profile_id
            and stream.media_key == media_key
            for key, stream in self._streams.items()
        ):
            raise PlaybackError("conflicting_session")
        stream = Stream(
            str(uuid4()),
            title_key,
            profile_id,
            media_key,
            item.duration_ms,
            offset_ms,
            self.world.clock.now_ms,
        )
        self._replace(destination, stream, "playing")
        self._history.setdefault((SERVER.id, profile_id, media_key), item)
        return stream

    def control(
        self,
        destination: str,
        expected: int,
        action: Control,
        *,
        position_ms: int | None = None,
    ) -> None:
        self._check(destination, expected)
        stream = self.current(destination)
        if not stream:
            raise PlaybackError("session_mismatch")
        if action == "stop":
            self.finish(destination, expected, "stopped")
            return
        now = self.world.clock.now_ms
        offset = stream.position(now)
        status = stream.status
        if action == "pause" and status == "playing":
            status = "paused"
        elif action == "buffer" and status == "playing":
            status = "buffering"
        elif action == "resume" and status in ("paused", "buffering"):
            status = "playing"
        elif action == "restart":
            status, offset = "playing", 0
        elif (
            action == "seek"
            and type(position_ms) is int
            and 0 <= position_ms < stream.duration_ms
        ):
            offset = position_ms
        else:
            raise PlaybackError("invalid_control")
        self._replace(
            destination,
            replace(stream, since_ms=now, offset_ms=offset, status=status),
            action,
        )

    def intervene(self, destination: str) -> None:
        """Advance the revision without jumping the playhead or losing the end."""
        stream = self.current(destination)
        now = self.world.clock.now_ms
        if stream:
            stream = replace(stream, offset_ms=stream.position(now), since_ms=now)
        self._replace(destination, stream, "state")

    def finish(self, destination: str, expected: int, reason: EndReason) -> None:
        self._check(destination, expected)
        stream = self.current(destination)
        if not stream or (
            reason == "completed"
            and (
                stream.status != "playing"
                or stream.position(self.world.clock.now_ms) != stream.duration_ms
            )
        ):
            raise PlaybackError("session_mismatch")
        revision = self._replace(destination, None, "end", reason)
        if self.on_end:
            self.on_end(Transition(destination, stream, revision, reason))
