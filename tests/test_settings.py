# SPDX-License-Identifier: AGPL-3.0-only

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest

from beepcorn.app import create_app
from beepcorn.auth import require_access
from beepcorn.settings import read_environment

SETTINGS_URL = "/api/v1/settings"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@asynccontextmanager
async def settings_client(data_dir: Path) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(data_dir)

    async def allow_test_access() -> None:
        pass

    app.dependency_overrides[require_access] = allow_test_access
    transport = httpx.ASGITransport(app=app)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=transport, base_url="https://beepcorn.test"
        ) as client,
    ):
        yield client


@pytest.mark.anyio
async def test_settings_persist_and_redact_tokens(tmp_path: Path) -> None:
    async with settings_client(tmp_path) as client:
        response = await client.patch(
            SETTINGS_URL,
            json={
                "home_assistant_url": "https://home.test",
                "home_assistant_token": "local-test-token",
            },
        )
        assert response.status_code == 200
        assert "local-test-token" not in response.text

    async with settings_client(tmp_path) as client:
        response = await client.get(SETTINGS_URL)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        assert response.json() == {
            "home_assistant_url": "https://home.test/",
            "home_assistant_token_configured": True,
            "locked": {},
        }
        cleared = await client.patch(SETTINGS_URL, json={"home_assistant_token": None})
        assert cleared.status_code == 200
        assert cleared.json()["home_assistant_token_configured"] is False
        assert cleared.json()["home_assistant_url"] == "https://home.test/"


@pytest.mark.anyio
async def test_environment_wins_without_changing_local_values(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with settings_client(tmp_path) as client:
        assert (
            await client.patch(
                SETTINGS_URL, json={"home_assistant_url": "https://local.test"}
            )
        ).status_code == 200

    with monkeypatch.context() as env:
        env.setenv("BEEPCORN_HA_URL", "https://managed.test")
        env.setenv("BEEPCORN_HA_TOKEN", "environment-test-token")
        async with settings_client(tmp_path) as client:
            result = await client.get(SETTINGS_URL)
            assert result.json()["home_assistant_url"] == "https://managed.test/"
            assert result.json()["home_assistant_token_configured"] is True
            assert "environment-test-token" not in result.text
            assert result.json()["locked"] == {
                "home_assistant_url": "BEEPCORN_HA_URL",
                "home_assistant_token": "BEEPCORN_HA_TOKEN",
            }
            rejected = await client.patch(
                SETTINGS_URL,
                json={"home_assistant_url": None},
            )
            assert rejected.status_code == 409

    with monkeypatch.context() as env:
        env.setenv("BEEPCORN_HA_URL", "https://managed.test")
        async with settings_client(tmp_path) as client:
            rejected = await client.patch(
                SETTINGS_URL,
                json={"home_assistant_url": None, "home_assistant_token": "new-token"},
            )
            assert rejected.status_code == 409
            assert "new-token" not in rejected.text

    async with settings_client(tmp_path) as client:
        result = await client.get(SETTINGS_URL)
        assert result.json()["home_assistant_url"] == "https://local.test/"
        assert result.json()["home_assistant_token_configured"] is False


@pytest.mark.anyio
async def test_settings_validation_does_not_echo_secrets(tmp_path: Path) -> None:
    async with settings_client(tmp_path) as client:
        invalid = await client.patch(
            SETTINGS_URL,
            json={
                "home_assistant_url": "https://user:url-secret@home.test",
                "home_assistant_token": ["token-secret"],
            },
        )
    assert invalid.status_code == 422
    assert invalid.json() == {"detail": "Invalid request."}


def test_invalid_environment_error_names_variable_without_its_value(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("BEEPCORN_HA_URL", "https://example.test?token=env-secret")
    with pytest.raises(
        RuntimeError, match=r"Invalid setting in BEEPCORN_HA_URL."
    ) as error:
        read_environment()
    assert "env-secret" not in str(error.value)


@pytest.mark.anyio
async def test_url_edits_do_not_redirect_saved_credentials(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    original = {
        "home_assistant_url": "https://ha.test",
        "home_assistant_token": "stored",
    }
    change = {"home_assistant_url": "http://other.test"}
    async with settings_client(tmp_path) as client:
        assert (await client.patch(SETTINGS_URL, json=original)).is_success
        assert (await client.patch(SETTINGS_URL, json=change)).status_code == 409
        assert (await client.get(SETTINGS_URL)).json()[
            "home_assistant_url"
        ] == "https://ha.test/"
    with monkeypatch.context() as env:
        env.setenv("BEEPCORN_HA_TOKEN", "managed")
        async with settings_client(tmp_path) as client:
            assert (await client.patch(SETTINGS_URL, json=change)).status_code == 409
    async with settings_client(tmp_path) as client:
        assert (
            await client.patch(
                SETTINGS_URL, json=change | {"home_assistant_token": None}
            )
        ).is_success
