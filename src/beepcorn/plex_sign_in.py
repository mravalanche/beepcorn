# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
from dataclasses import dataclass
from time import monotonic
from typing import Literal
from uuid import UUID, uuid4

from pydantic import SecretStr

SignInStatus = Literal[
    "pending", "authorized", "denied", "expired", "cancelled", "saved"
]
MAX_SIGN_IN_SECONDS = 300


@dataclass
class SignInAttempt:
    id: UUID
    owner: str | None
    pin_id: str
    expires_at: float
    status: SignInStatus = "pending"
    token: SecretStr | None = None

    def finish(self, status: SignInStatus) -> None:
        self.status = status
        self.token = None

    def expire(self) -> None:
        if self.status in ("pending", "authorized") and monotonic() >= self.expires_at:
            self.finish("expired")


class PlexSignIn:
    def __init__(self) -> None:
        self.lock = asyncio.Lock()
        self.attempt: SignInAttempt | None = None

    def start(self, owner: str | None, pin_id: str, duration: int) -> SignInAttempt:
        attempt = SignInAttempt(uuid4(), owner, pin_id, monotonic() + duration)
        self.attempt = attempt
        return attempt

    def find(self, attempt_id: UUID, owner: str | None) -> SignInAttempt | None:
        attempt = self.attempt
        if attempt is None or attempt.id != attempt_id or attempt.owner != owner:
            return None
        attempt.expire()
        return attempt
