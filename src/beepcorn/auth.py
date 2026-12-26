# SPDX-License-Identifier: AGPL-3.0-only

import hashlib
import math
import secrets
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Annotated, Literal, Never, Self

from anyio import CapacityLimiter, WouldBlock, to_thread
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator
from sqlalchemy import Engine, text

from beepcorn.db import create_database_engine, get_data_dir, migrate_database

BOOTSTRAP_LIFETIME = 15 * 60
SESSION_LIFETIME = 12 * 60 * 60
SESSION_COOKIE = "__Host-beepcorn-session"
TOKEN_LENGTH = 43  # 32 random bytes encoded with token_urlsafe
LOGIN_ATTEMPTS = 5
LOGIN_WINDOW = 60
MAX_LOGIN_SOURCES = 1024
PASSWORD_CONCURRENCY = 2

router = APIRouter(prefix="/api/v1/auth")
password_hasher = PasswordHasher()

AuthMode = Literal["unclaimed", "password", "disabled"]


@dataclass(slots=True)
class LoginWindow:
    expires: float
    attempts: int = 0


class AuthControls:
    """Admission controls used only by the app's async authentication handlers."""

    def __init__(self) -> None:
        self.password_workers = CapacityLimiter(PASSWORD_CONCURRENCY)
        self.login_windows: dict[str, LoginWindow] = {}

    @contextmanager
    def password_slot(self) -> Iterator[None]:
        try:
            self.password_workers.acquire_nowait()
        except WouldBlock:
            raise HTTPException(
                status_code=429,
                detail="Sign-in is busy. Try again shortly.",
                headers={"Retry-After": "1"},
            ) from None
        try:
            yield
        finally:
            self.password_workers.release()

    def register_login(self, source: str) -> None:
        now = _retry_clock()
        window = self.login_windows.get(source)
        if window is not None and window.expires <= now:
            del self.login_windows[source]
            window = None
        if window is None:
            if len(self.login_windows) >= MAX_LOGIN_SOURCES:
                self.login_windows = {
                    host: entry
                    for host, entry in self.login_windows.items()
                    if entry.expires > now
                }
                if len(self.login_windows) >= MAX_LOGIN_SOURCES:
                    earliest_expiry = min(
                        entry.expires for entry in self.login_windows.values()
                    )
                    self._reject_login(earliest_expiry - now)
            window = self.login_windows[source] = LoginWindow(
                expires=now + LOGIN_WINDOW
            )
        if window.attempts >= LOGIN_ATTEMPTS:
            self._reject_login(window.expires - now)
        window.attempts += 1

    def login_succeeded(self, source: str) -> None:
        self.login_windows.pop(source, None)

    @staticmethod
    def _reject_login(wait: float) -> Never:
        raise HTTPException(
            status_code=429,
            detail="Too many sign-in attempts. Try again later.",
            headers={"Retry-After": str(math.ceil(wait))},
        )


class SetupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bootstrap_secret: Annotated[
        SecretStr, Field(min_length=TOKEN_LENGTH, max_length=TOKEN_LENGTH)
    ]
    mode: Literal["password", "disabled"]
    password: Annotated[SecretStr, Field(min_length=15, max_length=256)] | None = None

    @model_validator(mode="after")
    def check_mode(self) -> Self:
        if (self.mode == "password") != (self.password is not None):
            raise ValueError("Password is required only in password mode")
        return self


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    password: Annotated[SecretStr, Field(min_length=1, max_length=256)]


class AuthStatus(BaseModel):
    mode: AuthMode
    authenticated: bool


def _now() -> int:
    return int(time.time())


def _retry_clock() -> float:
    return time.monotonic()


def _token_digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _session_digest(request: Request) -> str | None:
    token = request.cookies.get(SESSION_COOKIE)
    if (
        request.url.scheme == "https"
        and token is not None
        and len(token) == TOKEN_LENGTH
    ):
        return _token_digest(token)
    return None


def _request_engine(request: Request) -> Engine:
    return request.app.state.database


def _auth_controls(request: Request) -> AuthControls:
    return request.app.state.auth_controls


def _require_https(request: Request) -> None:
    if request.url.scheme != "https":
        raise HTTPException(status_code=403, detail="HTTPS is required")


def _require_mutation(request: Request) -> None:
    _require_https(request)
    origin = request.headers.get("origin")
    expected_origin = f"{request.url.scheme}://{request.url.netloc}"
    # A cross-origin browser cannot send the header without an approved CORS
    # preflight. Also check Origin if supplied so future CORS cannot bypass this.
    if (
        request.headers.get("x-beepcorn-request") != "1"
        or request.headers.get("sec-fetch-site") == "cross-site"
        or (origin is not None and origin != expected_origin)
    ):
        raise HTTPException(status_code=403, detail="Request origin is not allowed")


@router.get("/status")
def auth_status(request: Request) -> AuthStatus:
    with _request_engine(request).connect() as connection:
        result = connection.execute(
            text(
                """
                SELECT mode, EXISTS (
                    SELECT 1 FROM auth_session
                    WHERE token_digest = :digest AND expires > :now
                ) AS has_session
                FROM auth_state WHERE id = 1
                """
            ),
            {"digest": _session_digest(request), "now": _now()},
        ).one()
    return AuthStatus(
        mode=result.mode,
        authenticated=result.mode == "password" and bool(result.has_session),
    )


def require_access(request: Request) -> None:
    _require_https(request)
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        _require_mutation(request)
    status = auth_status(request)
    if status.mode == "unclaimed":
        raise HTTPException(status_code=403, detail="Initial setup is required")
    if status.mode == "password" and not status.authenticated:
        raise HTTPException(status_code=401, detail="Sign-in is required")


def issue_bootstrap_secret(engine: Engine) -> str | None:
    """Rotate the short-lived bootstrap secret while the database is unclaimed."""
    secret = secrets.token_urlsafe(32)
    with engine.begin() as connection:
        changed = connection.execute(
            text(
                """
                UPDATE auth_state SET bootstrap_digest = :digest, bootstrap_expires = :expires
                WHERE id = 1 AND mode = 'unclaimed'
                RETURNING id
                """
            ),
            {"digest": _token_digest(secret), "expires": _now() + BOOTSTRAP_LIFETIME},
        ).scalar_one_or_none()
    return secret if changed is not None else None


def _complete_setup(engine: Engine, setup: SetupRequest) -> None:
    digest = _token_digest(setup.bootstrap_secret.get_secret_value())
    with engine.connect() as connection:
        current = connection.execute(
            text(
                "SELECT mode, bootstrap_digest, bootstrap_expires FROM auth_state WHERE id = 1"
            )
        ).one()
    if current.mode != "unclaimed":
        raise HTTPException(status_code=409, detail="Initial setup is complete")
    if (
        current.bootstrap_digest is None
        or current.bootstrap_expires <= _now()
        or not secrets.compare_digest(current.bootstrap_digest, digest)
    ):
        raise HTTPException(
            status_code=403, detail="Invalid or expired bootstrap secret"
        )

    password_hash = (
        password_hasher.hash(setup.password.get_secret_value())
        if setup.password
        else None
    )
    with engine.begin() as connection:
        # Recheck the credential atomically after hashing in case another request
        # claims the instance or the local operator rotates the secret.
        changed = connection.execute(
            text(
                """
                UPDATE auth_state
                SET mode = :mode, password_hash = :password_hash,
                    bootstrap_digest = NULL, bootstrap_expires = NULL
                WHERE id = 1 AND mode = 'unclaimed'
                  AND bootstrap_digest = :digest AND bootstrap_expires > :now
                RETURNING id
                """
            ),
            {
                "mode": setup.mode,
                "password_hash": password_hash,
                "digest": digest,
                "now": _now(),
            },
        ).scalar_one_or_none()
    if changed is None:
        raise HTTPException(
            status_code=409, detail="Initial setup changed. Retry with a current secret"
        )


@router.post("/setup", status_code=204)
async def setup_authentication(request: Request, setup: SetupRequest) -> None:
    _require_mutation(request)
    with _auth_controls(request).password_slot():
        await to_thread.run_sync(_complete_setup, _request_engine(request), setup)


def _login(engine: Engine, password: SecretStr) -> str:
    with engine.connect() as connection:
        state = connection.execute(
            text("SELECT mode, password_hash FROM auth_state WHERE id = 1")
        ).one()
    if state.mode != "password":
        raise HTTPException(status_code=409, detail="Password sign-in is unavailable")
    try:
        password_hasher.verify(state.password_hash, password.get_secret_value())
    except (InvalidHashError, VerificationError):
        raise HTTPException(status_code=401, detail="Invalid password") from None

    token = secrets.token_urlsafe(32)
    now = _now()
    with engine.begin() as connection:
        connection.execute(
            text("DELETE FROM auth_session WHERE expires <= :now"), {"now": now}
        )
        connection.execute(
            text(
                "INSERT INTO auth_session (token_digest, expires) VALUES (:digest, :expires)"
            ),
            {"digest": _token_digest(token), "expires": now + SESSION_LIFETIME},
        )
    return token


@router.post("/login", status_code=204)
async def login(
    request: Request, credentials: LoginRequest, response: Response
) -> None:
    _require_mutation(request)
    source = request.client.host if request.client is not None else ""
    controls = _auth_controls(request)
    with controls.password_slot():
        controls.register_login(source)
        token = await to_thread.run_sync(
            _login, _request_engine(request), credentials.password
        )
        controls.login_succeeded(source)
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=SESSION_LIFETIME,
        secure=True,
        httponly=True,
        samesite="strict",
    )


@router.post("/logout", status_code=204)
def logout(request: Request, response: Response) -> None:
    _require_mutation(request)
    digest = _session_digest(request)
    if digest is not None:
        with _request_engine(request).begin() as connection:
            connection.execute(
                text("DELETE FROM auth_session WHERE token_digest = :digest"),
                {"digest": digest},
            )
    response.delete_cookie(
        SESSION_COOKIE, secure=True, httponly=True, samesite="strict"
    )


def main() -> None:
    engine = create_database_engine(get_data_dir())
    try:
        migrate_database(engine)
        secret = issue_bootstrap_secret(engine)
    finally:
        engine.dispose()
    if secret is None:
        raise SystemExit("Initial setup is already complete.")
    print(secret)


if __name__ == "__main__":
    main()
