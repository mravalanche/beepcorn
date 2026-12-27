# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import aclosing, asynccontextmanager
from http import HTTPStatus
from pathlib import Path
from typing import Any

import httpx
import pytest
from websockets.asyncio.server import ServerConnection, serve
from websockets.http11 import Request, Response

from beepcorn import auth
from beepcorn import home_assistant as ha
from beepcorn.app import create_app
from beepcorn.settings import Settings

TEST_TOKEN = "fake-home-assistant-token"


@pytest.mark.anyio
@pytest.mark.parametrize("accepted", [True, False])
async def test_settings_probe_authenticates_without_returning_states_or_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, accepted: bool
) -> None:
    async def handler(socket: ServerConnection) -> None:
        await authenticate(socket, accepted=accepted)
        if accepted:
            assert json.loads(await socket.recv()) == {
                "id": 1,
                "type": "config/device_registry/list",
            }
            await socket.send(
                json.dumps(
                    {
                        "id": 1,
                        "type": "result",
                        "success": True,
                        "result": [
                            {
                                "id": "device-id",
                                "name": "Generic",
                                "name_by_user": "Reader",
                            }
                        ],
                    }
                )
            )
            assert json.loads(await socket.recv()) == {"id": 2, "type": "get_states"}
            await socket.send(
                json.dumps(
                    {
                        "id": 2,
                        "type": "result",
                        "success": True,
                        "result": [
                            {"entity_id": "sensor.fixture", "state": "private state"}
                        ],
                    }
                )
            )
        await socket.wait_closed()

    async with fake_server(handler) as url:
        monkeypatch.setenv("BEEPCORN_HA_URL", url)
        monkeypatch.setenv("BEEPCORN_HA_TOKEN", TEST_TOKEN)
        app = create_app(tmp_path)
        headers = {"X-Beepcorn-Request": "1"}
        path = "/api/v1/settings/home-assistant/check"
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="https://beepcorn.test"
            ) as client,
        ):
            assert (await client.post(path, headers=headers)).status_code == 403
            secret = auth.issue_bootstrap_secret(app.state.database)
            setup = await client.post(
                "/api/v1/auth/setup",
                headers=headers,
                json={"bootstrap_secret": secret, "mode": "disabled"},
            )
            assert setup.status_code == 204
            assert (await client.post(path)).status_code == 403
            response = await client.post(path, headers=headers)
            assert response.status_code == (200 if accepted else 502)
            if accepted:
                assert response.json() == {
                    "status": "connected",
                    "devices": [{"id": "device-id", "name": "Reader"}],
                    "entity_ids": ["sensor.fixture"],
                }
            assert "private state" not in response.text
            assert TEST_TOKEN not in response.text


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@asynccontextmanager
async def fake_server(
    handler: Callable[[ServerConnection], Awaitable[None]],
    *,
    redirect: str | None = None,
) -> AsyncIterator[str]:
    def process_request(socket: ServerConnection, _: Request) -> Response | None:
        if redirect is None:
            return None
        response = socket.respond(HTTPStatus.TEMPORARY_REDIRECT, "")
        response.headers["Location"] = redirect
        return response

    async with serve(
        handler, "127.0.0.1", 0, process_request=process_request
    ) as server:
        yield f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"


def client_for(url: str) -> ha.HomeAssistantClient:
    return ha.HomeAssistantClient(
        Settings.model_validate(
            {"home_assistant_url": url, "home_assistant_token": TEST_TOKEN}
        )
    )


def test_client_requires_a_url_and_token() -> None:
    settings = Settings.model_validate({"home_assistant_url": "http://ha.test"})
    with pytest.raises(ha.HomeAssistantError, match="URL and token are required"):
        ha.HomeAssistantClient(settings)


async def authenticate(socket: ServerConnection, *, accepted: bool = True) -> None:
    await socket.send(json.dumps({"type": "auth_required"}))
    assert json.loads(await socket.recv()) == {
        "type": "auth",
        "access_token": TEST_TOKEN,
    }
    if accepted:
        await socket.send(json.dumps({"type": "auth_ok"}))
    else:
        await socket.send(json.dumps({"type": "auth_invalid", "message": TEST_TOKEN}))


async def subscribe(socket: ServerConnection) -> None:
    assert json.loads(await socket.recv()) == {"id": 1, "type": "subscribe_entities"}
    await socket.send(json.dumps({"id": 1, "type": "result", "success": True}))


async def publish(socket: ServerConnection, event: dict[str, Any]) -> None:
    await socket.send(json.dumps({"id": 1, "type": "event", "event": event}))


@pytest.mark.anyio
async def test_discovers_states_and_applies_deltas() -> None:
    paths: list[str] = []

    async def handler(socket: ServerConnection) -> None:
        assert socket.request is not None
        paths.append(socket.request.path)
        await authenticate(socket)
        await subscribe(socket)
        await publish(socket, {"a": {"light.lounge": {"s": "off"}}})
        await publish(
            socket, {"c": {"light.lounge": {"+": {"a": {"brightness": 100}}}}}
        )
        await publish(
            socket,
            {
                "a": {"media_player.tv": {"s": "idle"}},
                "c": {"light.lounge": {"+": {"s": "on"}}},
            },
        )
        await publish(socket, {"r": ["light.lounge"]})
        await socket.wait_closed()

    async with (
        asyncio.timeout(5),
        fake_server(handler) as url,
        aclosing(client_for(f"{url}/home/").watch_states()) as states,
    ):
        assert await anext(states) == ha.StateSnapshot({"light.lounge": "off"})
        assert await anext(states) == ha.StateChanges(
            {"light.lounge": "on", "media_player.tv": "idle"}, ()
        )
        assert await anext(states) == ha.StateChanges({}, ("light.lounge",))
    assert paths == ["/home/api/websocket"]


@pytest.mark.anyio
async def test_reconnect_replaces_snapshot_and_restores_one_subscription(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(ha, "uniform", lambda *_: 0)
    subscriptions: list[int] = []
    disconnect = asyncio.Event()
    completed = asyncio.Event()

    async def handler(socket: ServerConnection) -> None:
        await authenticate(socket)
        await subscribe(socket)
        subscriptions.append(1)
        if len(subscriptions) == 1:
            await publish(socket, {"a": {"sensor.old": {"s": "online"}}})
            await disconnect.wait()
            socket.transport.abort()
        else:
            await publish(socket, {"a": {"media_player.tv": {"s": "idle"}}})
            await publish(socket, {"c": {"media_player.tv": {"+": {"s": "playing"}}}})
            await publish(socket, {"c": {"media_player.tv": {"+": {"s": "paused"}}}})
            async for _ in socket:
                subscriptions.append(1)
            completed.set()

    async with asyncio.timeout(5), fake_server(handler) as url:
        async with aclosing(client_for(url).watch_states()) as states:
            assert await anext(states) == ha.StateSnapshot({"sensor.old": "online"})
            disconnect.set()
            assert await anext(states) == ha.Disconnected()
            assert await anext(states) == ha.StateSnapshot({"media_player.tv": "idle"})
            assert await anext(states) == ha.StateChanges(
                {"media_player.tv": "playing"}, ()
            )
            assert await anext(states) == ha.StateChanges(
                {"media_player.tv": "paused"}, ()
            )
        await completed.wait()
    assert subscriptions == [1, 1]


@pytest.mark.anyio
async def test_auth_failure_is_terminal_and_redacted(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    connections = 0

    async def handler(socket: ServerConnection) -> None:
        nonlocal connections
        connections += 1
        await authenticate(socket, accepted=False)

    # An echo in the server response must not appear in errors or client debug logs.
    server_logger = logging.getLogger("websockets.server")
    caplog.set_level(logging.ERROR, logger=server_logger.name)
    async with (
        asyncio.timeout(5),
        fake_server(handler) as url,
        aclosing(client_for(url).watch_states()) as states,
    ):
        with pytest.raises(
            ha.HomeAssistantAuthenticationError, match="rejected the token"
        ) as error:
            await anext(states)
    assert connections == 1
    assert TEST_TOKEN not in str(error.value)
    assert TEST_TOKEN not in caplog.text


@pytest.mark.anyio
async def test_disconnect_retries_are_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    connections = 0
    delays: list[tuple[float, float]] = []

    def no_delay(low: float, high: float) -> float:
        delays.append((low, high))
        return 0

    async def handler(socket: ServerConnection) -> None:
        nonlocal connections
        connections += 1
        await socket.close()

    monkeypatch.setattr(ha, "uniform", no_delay)
    async with (
        asyncio.timeout(5),
        fake_server(handler) as url,
        aclosing(client_for(url).watch_states()) as states,
    ):
        with pytest.raises(ha.HomeAssistantError, match="reconnect attempts exhausted"):
            await anext(states)
    assert connections == 6
    assert delays == [(0.25, 0.5), (0.5, 1), (1, 2), (2, 4), (4, 8)]


@pytest.mark.anyio
async def test_redirect_is_refused_before_authentication() -> None:
    redirected_connections = 0

    async def redirected(socket: ServerConnection) -> None:
        nonlocal redirected_connections
        redirected_connections += 1
        await authenticate(socket)

    async def refuse_upgrade(_: ServerConnection) -> None:
        pytest.fail("Redirecting endpoint should not complete the WebSocket upgrade")

    async with (
        asyncio.timeout(5),
        fake_server(redirected) as target,
        fake_server(
            refuse_upgrade, redirect=target.replace("http://", "ws://")
        ) as configured,
        aclosing(client_for(configured).watch_states()) as states,
    ):
        with pytest.raises(ha.HomeAssistantError, match="refused the connection"):
            await anext(states)
    assert redirected_connections == 0


@pytest.mark.anyio
@pytest.mark.parametrize(
    "event",
    [
        {"unexpected": TEST_TOKEN},
        {"a": {"sensor.example": {"s": {"unexpected": TEST_TOKEN}}}},
    ],
)
async def test_malformed_snapshot_is_rejected_without_exposing_payload(
    event: dict[str, Any],
) -> None:
    async def handler(socket: ServerConnection) -> None:
        await authenticate(socket)
        await subscribe(socket)
        await publish(socket, event)

    async with (
        asyncio.timeout(5),
        fake_server(handler) as url,
        aclosing(client_for(url).watch_states()) as states,
    ):
        with pytest.raises(
            ha.HomeAssistantError, match="Invalid Home Assistant state"
        ) as error:
            await anext(states)
    assert TEST_TOKEN not in str(error.value)
