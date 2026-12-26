# SPDX-License-Identifier: AGPL-3.0-only

from pathlib import Path

import anyio
import httpx
import pytest
from sqlalchemy import text

from beepcorn import auth
from beepcorn.app import create_app

BASE_URL = "https://beepcorn.test"
AUTH = "/api/v1/auth"
SETTINGS = "/api/v1/settings"
MUTATION = {"X-Beepcorn-Request": "1", "Origin": BASE_URL}
PASSWORD = "a long test password"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.mark.anyio
async def test_password_login_persists_across_restart_and_logout_revokes_session(
    tmp_path: Path,
) -> None:
    app = create_app(tmp_path)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url=BASE_URL
        ) as client,
    ):
        assert (await client.get(SETTINGS)).status_code == 403
        assert (await client.get(f"{AUTH}/status")).json() == {
            "mode": "unclaimed",
            "authenticated": False,
        }

        bootstrap = auth.issue_bootstrap_secret(app.state.database)
        assert bootstrap is not None
        setup = {
            "bootstrap_secret": bootstrap,
            "mode": "password",
            "password": PASSWORD,
        }
        assert (
            await client.post(f"{AUTH}/setup", json=setup, headers=MUTATION)
        ).status_code == 204
        assert auth.issue_bootstrap_secret(app.state.database) is None
        assert (
            await client.post(f"{AUTH}/setup", json=setup, headers=MUTATION)
        ).status_code == 409
        assert (await client.get(SETTINGS)).status_code == 401

        response = await client.post(
            f"{AUTH}/login", json={"password": "wrong"}, headers=MUTATION
        )
        assert response.status_code == 401
        assert auth.SESSION_COOKIE not in client.cookies
        response = await client.post(
            f"{AUTH}/login", json={"password": PASSWORD}, headers=MUTATION
        )
        assert response.status_code == 204
        cookie = response.headers["set-cookie"].lower()
        assert (
            "secure" in cookie and "httponly" in cookie and "samesite=strict" in cookie
        )
        session = client.cookies.get(auth.SESSION_COOKIE)
        assert session is not None
        with app.state.database.connect() as connection:
            state = connection.execute(
                text("SELECT password_hash, bootstrap_digest FROM auth_state")
            ).one()
            assert state.password_hash.startswith("$argon2id$")
            assert state.bootstrap_digest is None
            assert (
                connection.execute(
                    text("SELECT token_digest FROM auth_session")
                ).scalar_one()
                != session
            )
        assert (await client.get(SETTINGS)).status_code == 200
        assert (await client.patch(SETTINGS, json={})).status_code == 403
        response = await client.patch(
            SETTINGS, json={"home_assistant_url": "https://home.test"}, headers=MUTATION
        )
        assert response.status_code == 200

    restarted_app = create_app(tmp_path)
    async with (
        restarted_app.router.lifespan_context(restarted_app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=restarted_app),
            base_url=BASE_URL,
            cookies={auth.SESSION_COOKIE: session},
        ) as client,
    ):
        assert (await client.get(f"{AUTH}/status")).json() == {
            "mode": "password",
            "authenticated": True,
        }
        response = await client.get(SETTINGS)
        assert response.status_code == 200
        assert response.json()["home_assistant_url"] == "https://home.test/"
        assert (await client.post(f"{AUTH}/logout")).status_code == 403
        assert (
            await client.post(f"{AUTH}/logout", headers=MUTATION)
        ).status_code == 204
        response = await client.get(
            SETTINGS, headers={"Cookie": f"{auth.SESSION_COOKIE}={session}"}
        )
        assert response.status_code == 401


@pytest.mark.anyio
async def test_expired_bootstrap_and_session_are_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(auth, "_now", lambda: 1000)
    app = create_app(tmp_path)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url=BASE_URL
        ) as client,
    ):
        previous_secret = auth.issue_bootstrap_secret(app.state.database)
        current_secret = auth.issue_bootstrap_secret(app.state.database)
        assert previous_secret is not None and current_secret is not None
        assert previous_secret != current_secret
        setup = {
            "bootstrap_secret": previous_secret,
            "mode": "password",
            "password": PASSWORD,
        }
        assert (
            await client.post(f"{AUTH}/setup", json=setup, headers=MUTATION)
        ).status_code == 403

        monkeypatch.setattr(auth, "_now", lambda: 1000 + auth.BOOTSTRAP_LIFETIME)
        setup["bootstrap_secret"] = current_secret
        assert (
            await client.post(f"{AUTH}/setup", json=setup, headers=MUTATION)
        ).status_code == 403
        replacement = auth.issue_bootstrap_secret(app.state.database)
        assert replacement is not None
        setup["bootstrap_secret"] = replacement
        assert (
            await client.post(f"{AUTH}/setup", json=setup, headers=MUTATION)
        ).status_code == 204
        response = await client.post(
            f"{AUTH}/login", json={"password": PASSWORD}, headers=MUTATION
        )
        assert response.status_code == 204

        monkeypatch.setattr(
            auth, "_now", lambda: 1000 + auth.BOOTSTRAP_LIFETIME + auth.SESSION_LIFETIME
        )
        assert (await client.get(SETTINGS)).status_code == 401


@pytest.mark.anyio
async def test_explicit_auth_off_requires_one_successful_same_origin_setup(
    tmp_path: Path,
) -> None:
    app = create_app(tmp_path)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url=BASE_URL
        ) as client,
    ):
        secret = auth.issue_bootstrap_secret(app.state.database)
        assert secret is not None
        setup = {"bootstrap_secret": secret, "mode": "disabled"}
        assert (await client.post(f"{AUTH}/setup", json=setup)).status_code == 403
        assert (
            await client.post(
                f"{AUTH}/setup",
                json=setup,
                headers=MUTATION | {"Origin": "https://somewhere-else.test"},
            )
        ).status_code == 403
        assert (
            await client.post(
                "http://beepcorn.test" + AUTH + "/setup",
                json=setup,
                headers={"X-Beepcorn-Request": "1"},
            )
        ).status_code == 403
        assert (await client.get(SETTINGS)).status_code == 403
        response = await client.post(
            f"{AUTH}/setup", json=setup | {"password": PASSWORD}, headers=MUTATION
        )
        assert response.status_code == 422
        assert PASSWORD not in response.text and secret not in response.text

        results: list[int] = []

        async def claim() -> None:
            results.append(
                (
                    await client.post(f"{AUTH}/setup", json=setup, headers=MUTATION)
                ).status_code
            )

        async with anyio.create_task_group() as tasks:
            tasks.start_soon(claim)
            tasks.start_soon(claim)

        assert sorted(results) == [204, 409]
        assert (await client.get(f"{AUTH}/status")).json() == {
            "mode": "disabled",
            "authenticated": False,
        }
        assert (await client.get(SETTINGS)).status_code == 200
        assert (await client.patch(SETTINGS, json={})).status_code == 403
        assert (
            await client.post(
                f"{AUTH}/login", json={"password": PASSWORD}, headers=MUTATION
            )
        ).status_code == 409


@pytest.mark.anyio
async def test_login_backpressure_and_retry_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = 1000.0
    monkeypatch.setattr(auth, "_retry_clock", lambda: now)
    monkeypatch.setattr(auth, "LOGIN_ATTEMPTS", 2)
    app = create_app(tmp_path)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url=BASE_URL
        ) as client,
    ):
        secret = auth.issue_bootstrap_secret(app.state.database)
        assert secret is not None
        response = await client.post(
            f"{AUTH}/setup",
            json={"bootstrap_secret": secret, "mode": "password", "password": PASSWORD},
            headers=MUTATION,
        )
        assert response.status_code == 204

        async def sign_in(password: str) -> httpx.Response:
            return await client.post(
                f"{AUTH}/login", json={"password": password}, headers=MUTATION
            )

        workers = app.state.auth_controls.password_workers
        borrowers = [object() for _ in range(auth.PASSWORD_CONCURRENCY)]
        for borrower in borrowers:
            workers.acquire_on_behalf_of_nowait(borrower)
        try:
            response = await sign_in(PASSWORD)
            assert response.status_code == 429
            assert response.headers["Retry-After"] == "1"
        finally:
            for borrower in borrowers:
                workers.release_on_behalf_of(borrower)

        assert (await sign_in("wrong")).status_code == 401
        assert (await sign_in("wrong")).status_code == 401
        response = await sign_in(PASSWORD)
        assert response.status_code == 429
        assert response.headers["Retry-After"] == str(auth.LOGIN_WINDOW)

        now += auth.LOGIN_WINDOW
        assert (await sign_in("wrong")).status_code == 401
        assert (await sign_in(PASSWORD)).status_code == 204
        assert (await sign_in("wrong")).status_code == 401
        assert (await sign_in(PASSWORD)).status_code == 204
