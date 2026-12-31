# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
import math
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Literal, Protocol

from beepcorn.timing import Deadline

Command = Literal["wake_player", "wake_tv", "select_input", "launch_plex"]


@dataclass(frozen=True, slots=True)
class TVState:
    player_on: bool
    tv_on: bool
    input_selected: bool
    plex_open: bool
    ready: bool


class AndroidTV(Protocol):
    """Bound to one destination. Raise on lost or ambiguous state."""

    async def observe(self) -> TVState: ...
    async def send(self, command: Command) -> None: ...


async def prepare_tv(
    tv: AndroidTV,
    *,
    timeout: float = 30,
    before_command: Callable[[], Awaitable[None]] | None = None,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    timeout_scope: Deadline = asyncio.timeout,
) -> bool:
    """Return whether we explicitly woke an initially sleeping TV."""
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("Expected a finite positive timeout.")
    deadline = clock() + timeout
    sent: set[Command] = set()
    initially_off: bool | None = None
    # Bound blocked adapter calls as well as polling with a simulated clock.
    async with timeout_scope(timeout):
        while True:
            state = await tv.observe()
            if clock() >= deadline:
                raise TimeoutError
            if initially_off is None:
                initially_off = not state.tv_on
            missing: Command | None = None
            if not state.player_on:
                missing = "wake_player"
            elif not state.tv_on:
                missing = "wake_tv"
            elif not state.input_selected:
                missing = "select_input"
            elif not state.plex_open:
                missing = "launch_plex"
            elif state.ready:
                return initially_off and "wake_tv" in sent

            if missing and missing not in sent:
                if before_command:
                    await before_command()
                    if clock() >= deadline:
                        raise TimeoutError
                await tv.send(missing)
                sent.add(missing)
            else:
                await sleep(min(0.25, deadline - clock()))
            if clock() >= deadline:
                raise TimeoutError
