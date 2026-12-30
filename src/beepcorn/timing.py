# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
import time
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass

Deadline = Callable[[float], AbstractAsyncContextManager[object]]


@dataclass(frozen=True, slots=True)
class Timing:
    """Monotonic seconds for device workflows. Security uses its own clock."""

    monotonic: Callable[[], float] = time.monotonic
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep
    timeout: Deadline = asyncio.timeout
    lock: Callable[[], asyncio.Lock] = asyncio.Lock


REAL_TIME = Timing()
