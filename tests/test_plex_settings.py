# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path

import httpx
import pytest
from PIL import Image

from beepcorn import auth, catalogue, plex_sign_in
from beepcorn.app import create_app

SETTINGS = "/api/v1/settings/plex"
DISCOVER = f"{SETTINGS}/discover"
SIGN_IN = f"{SETTINGS}/sign-in"
MUTATION = {"X-Beepcorn-Request": "1"}
TOKEN_VARIABLE = "BEEPCORN_PLEX_TOKEN"
ACCOUNT_TOKEN = "fixture-plex-account-token"
ENV_TOKEN = "fixture-plex-environment-token"
REPLACEMENT_TOKEN = "fixture-plex-replacement-token"
SERVER_TOKEN = "fixture-plex-server-token"
ACCOUNT_HOST = "plex.tv"
RESOURCE_HOST = "clients.plex.tv"
SERVER_HOST = "plex-server.example.test"
SERVER_URL = f"https://{SERVER_HOST}:32400"
SERVER_ID = "fixture-plex-server"
SERVER = {"server_id": SERVER_ID, "server_url": SERVER_URL}
SELECTION = SERVER | {"library_ids": ["1", "2"]}


@dataclass
class PlexFixture:
    requests: list[httpx.Request] = field(default_factory=list)
    revoked: set[str] = field(default_factory=set)
    home_status: int = 200
    section_barrier: asyncio.Barrier | None = None
    pin_status: int = 200
    pin_token: str | None = None
    catalogue_pages: dict[tuple[str, int], dict[str, object]] = field(
        default_factory=dict
    )
    catalogue_started: asyncio.Event | None = None
    catalogue_release: asyncio.Event | None = None
    catalogue_outage: bool = False
    poster_version: int = 1
    poster_png: bytes = b""
    posters_offline: bool = False

    async def respond(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.host == ACCOUNT_HOST and request.url.path.startswith(
            "/api/v2/pins"
        ):
            assert "X-Plex-Token" not in request.headers
            if request.url.path == "/api/v2/pins":
                assert request.method == "POST"
                assert request.url.params["strong"] == "true"
                return httpx.Response(
                    201, json={"id": 71, "code": "fixture-pin-code", "expiresIn": 180}
                )
            assert request.url.path == "/api/v2/pins/71"
            assert request.method == "GET"
            return httpx.Response(
                self.pin_status, json={"id": 71, "authToken": self.pin_token}
            )
        assert request.method == "GET"
        assert request.url.scheme == "https"
        assert not request.content
        assert "X-Plex-Token" not in request.url.params
        token = request.headers.get("X-Plex-Token")
        if request.url.host == SERVER_HOST and request.url.path.endswith("/all"):
            assert token == SERVER_TOKEN
            if (
                self.catalogue_started is not None
                and self.catalogue_release is not None
            ):
                self.catalogue_started.set()
                await self.catalogue_release.wait()
            if self.catalogue_outage:
                return httpx.Response(503)
            library = request.url.path.split("/")[-2]
            start = int(request.url.params["X-Plex-Container-Start"])
            return httpx.Response(
                200, json={"MediaContainer": self.catalogue_pages[library, start]}
            )
        match request.url.host, request.url.path:
            case "plex.tv", "/api/v2/user":
                assert token in (ACCOUNT_TOKEN, ENV_TOKEN, REPLACEMENT_TOKEN)
                if token in self.revoked:
                    return httpx.Response(401, text=f"Rejected {token}")
                account_id = 800 if token == ENV_TOKEN else 700
                return httpx.Response(
                    200,
                    json={
                        "id": account_id,
                        "authToken": token,
                        "email": "private@example.test",
                    },
                )
            case "plex.tv", "/api/v2/home/users":
                assert token in (ACCOUNT_TOKEN, ENV_TOKEN, REPLACEMENT_TOKEN)
                if self.home_status != 200:
                    return httpx.Response(self.home_status, text=f"Denied {token}")
                return httpx.Response(
                    200,
                    text='<home><users><user id="700"/><user id="701"/></users></home>',
                )
            case "clients.plex.tv", "/api/v2/resources":
                assert token in (ACCOUNT_TOKEN, ENV_TOKEN, REPLACEMENT_TOKEN)
                return httpx.Response(
                    200,
                    json=[
                        {
                            "clientIdentifier": "fixture-player",
                            "name": "Player",
                            "provides": "player",
                        },
                        {
                            "clientIdentifier": SERVER_ID,
                            "name": "Fixture Plex",
                            "provides": "server",
                            "accessToken": SERVER_TOKEN,
                            "connections": [
                                {"uri": SERVER_URL},
                                {"uri": f"http://{SERVER_HOST}:32400"},
                            ],
                        },
                    ],
                )
            case "plex-server.example.test", "/identity":
                assert token is None
                return httpx.Response(
                    200, text=f'<MediaContainer machineIdentifier="{SERVER_ID}"/>'
                )
            case "plex-server.example.test", "/library/metadata/42/posters":
                assert token == SERVER_TOKEN
                if self.posters_offline:
                    return httpx.Response(503)
                return httpx.Response(
                    200,
                    text=(
                        '<MediaContainer size="1">'
                        f'<Photo thumb="/library/metadata/42/thumb/{self.poster_version}" selected="1"/>'
                        "</MediaContainer>"
                    ),
                )
            case "plex-server.example.test", path if (
                path == f"/library/metadata/42/thumb/{self.poster_version}"
            ):
                assert token == SERVER_TOKEN
                return httpx.Response(
                    200, content=self.poster_png, headers={"Content-Type": "image/png"}
                )
            case "plex-server.example.test", "/library/sections":
                assert token == SERVER_TOKEN
                if self.section_barrier is not None:
                    await self.section_barrier.wait()
                return httpx.Response(
                    200,
                    json={
                        "MediaContainer": {
                            "size": 3,
                            "Directory": [
                                {"key": "1", "type": "movie", "title": "Films"},
                                {"key": "2", "type": "show", "title": "TV"},
                                {"key": "3", "type": "artist", "title": "Music"},
                            ],
                        }
                    },
                )
        raise AssertionError(f"Unexpected Plex request to {request.url.host}")


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def plex(monkeypatch: pytest.MonkeyPatch) -> PlexFixture:
    monkeypatch.delenv(TOKEN_VARIABLE, raising=False)
    return PlexFixture()


@asynccontextmanager
async def settings_client(
    data_dir: Path, plex: PlexFixture, *, setup: bool = True
) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(data_dir, plex_transport=httpx.MockTransport(plex.respond))
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="https://beepcorn.test"
        ) as client,
    ):
        if setup:
            secret = auth.issue_bootstrap_secret(app.state.database)
            assert secret is not None
            claimed = await client.post(
                "/api/v1/auth/setup",
                json={"bootstrap_secret": secret, "mode": "disabled"},
                headers=MUTATION,
            )
            assert claimed.status_code == 204
        yield client


@pytest.mark.anyio
async def test_discovery_is_read_only_and_selection_survives_restart(
    tmp_path: Path, plex: PlexFixture
) -> None:
    async with settings_client(tmp_path, plex) as client:
        initial = await client.get(SETTINGS)
        assert initial.status_code == 200
        assert initial.json() == {
            "token_configured": False,
            "locked": {},
            "selection": None,
        }
        assert not plex.requests

        discovered = await client.post(
            DISCOVER, json={"token": ACCOUNT_TOKEN}, headers=MUTATION
        )
        assert discovered.status_code == 200
        assert discovered.headers["cache-control"] == "no-store"
        assert discovered.json() == {
            "account_profile_id": "700",
            "home_profile_ids": ["700", "701"],
            "servers": [
                {"id": SERVER_ID, "name": "Fixture Plex", "https_origins": [SERVER_URL]}
            ],
            "libraries": None,
        }
        assert {request.url.host for request in plex.requests} == {
            ACCOUNT_HOST,
            RESOURCE_HOST,
        }
        assert (await client.get(SETTINGS)).json() == initial.json()

        libraries = await client.post(
            DISCOVER, json=SERVER | {"token": ACCOUNT_TOKEN}, headers=MUTATION
        )
        assert libraries.status_code == 200
        assert libraries.json()["libraries"] == [
            {"id": "1", "name": "Films", "kind": "film"},
            {"id": "2", "name": "TV", "kind": "series"},
        ]
        local_requests = [
            req.url.path for req in plex.requests if req.url.host == SERVER_HOST
        ]
        assert local_requests == ["/identity", "/library/sections"]

        saved = await client.put(
            SETTINGS, json=SELECTION | {"token": ACCOUNT_TOKEN}, headers=MUTATION
        )
        assert saved.status_code == 200
        assert saved.json() == {
            "token_configured": True,
            "locked": {},
            "selection": SELECTION | {"account_profile_id": "700"},
        }
        for response in (discovered, libraries, saved):
            assert ACCOUNT_TOKEN not in response.text
            assert SERVER_TOKEN not in response.text
            assert "private@example.test" not in response.text

    plex.requests.clear()
    async with settings_client(tmp_path, plex, setup=False) as client:
        assert (await client.get(SETTINGS)).json() == saved.json()
        assert not plex.requests
        refreshed = await client.post(DISCOVER, json=SERVER, headers=MUTATION)
        assert refreshed.status_code == 200
        assert refreshed.json() == libraries.json()
        assert any(
            req.url.host == ACCOUNT_HOST
            and req.headers.get("X-Plex-Token") == ACCOUNT_TOKEN
            for req in plex.requests
        )


@pytest.mark.anyio
async def test_environment_token_locks_replacement_without_overwriting_saved_token(
    tmp_path: Path, plex: PlexFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with settings_client(tmp_path, plex) as client:
        saved = await client.put(
            SETTINGS, json=SELECTION | {"token": ACCOUNT_TOKEN}, headers=MUTATION
        )
        assert saved.status_code == 200
    plex.requests.clear()

    with monkeypatch.context() as env:
        env.setenv(TOKEN_VARIABLE, ENV_TOKEN)
        async with settings_client(tmp_path, plex, setup=False) as client:
            locked = await client.get(SETTINGS)
            assert locked.json()["token_configured"] is True
            assert locked.json()["locked"] == {"token": TOKEN_VARIABLE}
            for response in (
                await client.post(
                    DISCOVER, json={"token": REPLACEMENT_TOKEN}, headers=MUTATION
                ),
                await client.put(
                    SETTINGS,
                    json=SELECTION | {"token": REPLACEMENT_TOKEN},
                    headers=MUTATION,
                ),
            ):
                assert response.status_code == 409
                assert REPLACEMENT_TOKEN not in response.text
                assert ENV_TOKEN not in response.text
            assert not plex.requests
            discovered = await client.post(DISCOVER, json={}, headers=MUTATION)
            assert discovered.status_code == 200
            assert discovered.json()["account_profile_id"] == "800"
            assert ENV_TOKEN not in discovered.text

    async with settings_client(tmp_path, plex, setup=False) as client:
        assert (await client.get(SETTINGS)).json() == saved.json()
        discovered = await client.post(DISCOVER, json={}, headers=MUTATION)
        assert discovered.status_code == 200
        assert discovered.json()["account_profile_id"] == "700"


@pytest.mark.anyio
async def test_discovery_can_list_libraries_when_home_profiles_are_restricted(
    tmp_path: Path, plex: PlexFixture
) -> None:
    plex.home_status = 403
    async with settings_client(tmp_path, plex) as client:
        discovered = await client.post(
            DISCOVER, json=SERVER | {"token": ACCOUNT_TOKEN}, headers=MUTATION
        )
        assert discovered.status_code == 200
        assert discovered.json()["account_profile_id"] == "700"
        assert discovered.json()["home_profile_ids"] is None
        assert discovered.json()["libraries"]
        assert ACCOUNT_TOKEN not in discovered.text


@pytest.mark.anyio
async def test_requests_require_setup_and_mutation_guard(
    tmp_path: Path, plex: PlexFixture
) -> None:
    async with settings_client(tmp_path, plex, setup=False) as client:
        assert (await client.get(SETTINGS)).status_code == 403
        unclaimed = await client.post(
            DISCOVER, json={"token": ACCOUNT_TOKEN}, headers=MUTATION
        )
        assert unclaimed.status_code == 403

    async with settings_client(tmp_path, plex) as client:
        absent = await client.post(DISCOVER, json={}, headers=MUTATION)
        assert absent.status_code == 409
        blocked = await client.put(SETTINGS, json=SELECTION | {"token": ACCOUNT_TOKEN})
        assert blocked.status_code == 403
        cross_origin = await client.post(
            DISCOVER,
            json={"token": ACCOUNT_TOKEN},
            headers=MUTATION | {"Origin": "https://cross-origin.example.test"},
        )
        assert cross_origin.status_code == 403
    assert not plex.requests


@pytest.mark.anyio
async def test_invalid_inputs_and_revoked_credentials_are_redacted(
    tmp_path: Path, plex: PlexFixture, caplog: pytest.LogCaptureFixture
) -> None:
    plex.revoked.add(ACCOUNT_TOKEN)
    async with settings_client(tmp_path, plex) as client:
        invalid = await client.post(
            DISCOVER, json={"token": [ACCOUNT_TOKEN]}, headers=MUTATION
        )
        assert invalid.status_code == 422
        incomplete = await client.post(
            DISCOVER,
            json={"token": ACCOUNT_TOKEN, "server_id": SERVER_ID},
            headers=MUTATION,
        )
        assert incomplete.status_code == 422
        assert not plex.requests

        revoked = await client.post(
            DISCOVER, json={"token": ACCOUNT_TOKEN}, headers=MUTATION
        )
        assert revoked.status_code == 502
        assert [request.url.path for request in plex.requests] == ["/api/v2/user"]
        for response in (invalid, incomplete, revoked):
            assert ACCOUNT_TOKEN not in response.text
            assert response.headers["cache-control"] == "no-store"
        assert ACCOUNT_TOKEN not in caplog.text


@pytest.mark.anyio
async def test_rejects_invalid_replacements_without_losing_settings(
    tmp_path: Path, plex: PlexFixture
) -> None:
    async with settings_client(tmp_path, plex) as client:
        saved = await client.put(
            SETTINGS, json=SELECTION | {"token": ACCOUNT_TOKEN}, headers=MUTATION
        )
        assert saved.status_code == 200

        for invalid in (
            {"server_id": "another-server"},
            {"server_url": "https://unadvertised.example.test"},
            {"library_ids": ["3"]},
            {"library_ids": ["99"]},
        ):
            rejected = await client.put(
                SETTINGS,
                json=SELECTION | {"token": REPLACEMENT_TOKEN} | invalid,
                headers=MUTATION,
            )
            assert rejected.status_code == 422
            assert REPLACEMENT_TOKEN not in rejected.text
            assert (await client.get(SETTINGS)).json() == saved.json()
        plex.requests.clear()
        refreshed = await client.post(DISCOVER, json=SERVER, headers=MUTATION)
        assert refreshed.status_code == 200
        assert any(
            request.url.path == "/api/v2/user"
            and request.headers.get("X-Plex-Token") == ACCOUNT_TOKEN
            for request in plex.requests
        )


@pytest.mark.anyio
async def test_concurrent_validated_selections_cannot_overwrite_each_other(
    tmp_path: Path, plex: PlexFixture
) -> None:
    async with settings_client(tmp_path, plex) as client:
        plex.section_barrier = asyncio.Barrier(2)
        async with asyncio.timeout(5):
            first, second = await asyncio.gather(
                client.put(
                    SETTINGS,
                    json=SERVER | {"token": ACCOUNT_TOKEN, "library_ids": ["1"]},
                    headers=MUTATION,
                ),
                client.put(
                    SETTINGS,
                    json=SERVER | {"token": REPLACEMENT_TOKEN, "library_ids": ["2"]},
                    headers=MUTATION,
                ),
            )
        assert sorted([first.status_code, second.status_code]) == [200, 409]
        winner, winner_token = (
            (first, ACCOUNT_TOKEN)
            if first.status_code == 200
            else (second, REPLACEMENT_TOKEN)
        )
        assert (await client.get(SETTINGS)).json() == winner.json()

        plex.requests.clear()
        discovery = await client.post(DISCOVER, json={}, headers=MUTATION)
        assert discovery.status_code == 200
        assert plex.requests[0].url.path == "/api/v2/user"
        assert plex.requests[0].headers.get("X-Plex-Token") == winner_token


@pytest.mark.anyio
async def test_guided_sign_in_authorizes_and_saves_once(
    tmp_path: Path, plex: PlexFixture
) -> None:
    async with settings_client(tmp_path, plex) as client:
        assert (await client.post(SIGN_IN)).status_code == 403
        started = await client.post(SIGN_IN, headers=MUTATION)
        assert started.status_code == 201
        details = started.json()
        assert details["status"] == "pending"
        target = f"{SIGN_IN}/{details['id']}"
        candidate = {"sign_in_id": details["id"]}
        assert details["authorization_url"].startswith("https://app.plex.tv/auth#")
        assert details["expires_in"] == 180
        assert (await client.post(SIGN_IN, headers=MUTATION)).status_code == 409
        assert (
            await client.post(DISCOVER, headers=MUTATION, json=candidate)
        ).status_code == 409
        pending = await client.post(f"{target}/check", headers=MUTATION)
        assert pending.json()["status"] == "pending"

        plex.pin_token = ACCOUNT_TOKEN
        authorized = await client.post(f"{target}/check", headers=MUTATION)
        assert authorized.json() == {"id": details["id"], "status": "authorized"}
        assert ACCOUNT_TOKEN not in authorized.text
        assert (await client.get(SETTINGS)).json()["token_configured"] is False
        preview = await client.post(DISCOVER, headers=MUTATION, json=candidate | SERVER)
        assert preview.json()["libraries"][0]["kind"] == "film"
        assert ACCOUNT_TOKEN not in preview.text
        rejected = await client.put(
            SETTINGS,
            headers=MUTATION,
            json=candidate | SERVER | {"library_ids": ["99"]},
        )
        assert rejected.status_code == 422
        saved = await client.put(SETTINGS, headers=MUTATION, json=candidate | SELECTION)
        assert saved.status_code == 200
        assert saved.json()["token_configured"] is True
        assert ACCOUNT_TOKEN not in saved.text
        assert (await client.post(f"{target}/check", headers=MUTATION)).json()[
            "status"
        ] == "saved"
        assert (
            await client.put(SETTINGS, headers=MUTATION, json=candidate | SELECTION)
        ).status_code == 409


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("upstream_status", "expected"), [(403, "denied"), (404, "expired")]
)
async def test_guided_sign_in_terminal_provider_status(
    tmp_path: Path, plex: PlexFixture, upstream_status: int, expected: str
) -> None:
    plex.pin_status = upstream_status
    async with settings_client(tmp_path, plex) as client:
        started = await client.post(SIGN_IN, headers=MUTATION)
        target = f"{SIGN_IN}/{started.json()['id']}/check"
        assert (await client.post(target, headers=MUTATION)).json()[
            "status"
        ] == expected
        count = len(plex.requests)
        assert (await client.post(target, headers=MUTATION)).json()[
            "status"
        ] == expected
        assert len(plex.requests) == count


@pytest.mark.anyio
async def test_guided_sign_in_cancellation_expiry_and_environment_lock(
    tmp_path: Path, plex: PlexFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = 100.0
    monkeypatch.setattr(plex_sign_in, "monotonic", lambda: now)
    async with settings_client(tmp_path, plex) as client:
        started = await client.post(SIGN_IN, headers=MUTATION)
        target = f"{SIGN_IN}/{started.json()['id']}"
        plex.pin_token = ACCOUNT_TOKEN
        assert (await client.post(f"{target}/check", headers=MUTATION)).json()[
            "status"
        ] == "authorized"
        assert (await client.delete(target, headers=MUTATION)).json()[
            "status"
        ] == "cancelled"
        rejected = await client.post(
            DISCOVER, headers=MUTATION, json={"sign_in_id": started.json()["id"]}
        )
        assert rejected.status_code == 409

        started = await client.post(SIGN_IN, headers=MUTATION)
        now += 180
        count = len(plex.requests)
        target = f"{SIGN_IN}/{started.json()['id']}/check"
        assert (await client.post(target, headers=MUTATION)).json()[
            "status"
        ] == "expired"
        assert len(plex.requests) == count
    monkeypatch.setenv(TOKEN_VARIABLE, ENV_TOKEN)
    async with settings_client(tmp_path, plex, setup=False) as client:
        assert (await client.post(SIGN_IN, headers=MUTATION)).status_code == 409


def page(offset: int, total: int, *entries: Mapping[str, object]) -> dict[str, object]:
    return {
        "offset": offset,
        "totalSize": total,
        "size": len(entries),
        "Metadata": entries,
    }


@pytest.mark.anyio
async def test_catalogue_repeat_sync_search_and_missing_items(
    tmp_path: Path, plex: PlexFixture
) -> None:
    film = {"ratingKey": "31", "type": "movie", "title": "Straße 100%", "year": 2026}
    second_film = {"ratingKey": "32", "type": "movie", "title": "Night"}
    series = {
        "ratingKey": "41",
        "type": "show",
        "title": "Evening News",
        "guid": "plex://show/example",
    }
    plex.catalogue_pages = {
        ("1", 0): page(0, 2, film),
        ("1", 1): page(1, 2, second_film),
        ("2", 0): page(0, 1, series),
    }
    async with settings_client(tmp_path, plex, setup=False) as client:
        assert (await client.get("/api/v1/catalogue")).status_code == 403
    async with settings_client(tmp_path, plex) as client:
        assert (
            await client.post("/api/v1/catalogue/sync", headers=MUTATION)
        ).status_code == 409
        assert (
            await client.put(
                SETTINGS, json=SELECTION | {"token": ACCOUNT_TOKEN}, headers=MUTATION
            )
        ).status_code == 200
        assert (await client.post("/api/v1/catalogue/sync")).status_code == 403
        for _ in range(2):
            synced = await client.post("/api/v1/catalogue/sync", headers=MUTATION)
            assert synced.json() == {"items_seen": 3}
        page_one = await client.get("/api/v1/catalogue?limit=2")
        assert page_one.json()["next_offset"] == 2
        assert [row["rating_key"] for row in page_one.json()["items"]] == ["41", "32"]
        search = await client.get(
            "/api/v1/catalogue", params={"q": "STRASSE 100%", "kind": "film"}
        )
        assert [row["rating_key"] for row in search.json()["items"]] == ["31"]
        percent = await client.get("/api/v1/catalogue", params={"q": "%"})
        assert len(percent.json()["items"]) == 1
        plex.catalogue_pages["1", 0] = page(0, 1, second_film)
        assert (
            await client.post("/api/v1/catalogue/sync", headers=MUTATION)
        ).json() == {"items_seen": 2}
    plex.requests.clear()
    async with settings_client(tmp_path, plex, setup=False) as client:
        assert len((await client.get("/api/v1/catalogue")).json()["items"]) == 2
        all_films = await client.get(
            "/api/v1/catalogue?include_missing=true&library_id=1"
        )
        assert [
            (row["rating_key"], row["missing"]) for row in all_films.json()["items"]
        ] == [("32", False), ("31", True)]
        assert not plex.requests


@pytest.mark.anyio
async def test_interrupted_catalogue_sync_preserves_previous_snapshot(
    tmp_path: Path, plex: PlexFixture
) -> None:
    original = {"ratingKey": "31", "type": "movie", "title": "Original"}
    plex.catalogue_pages = {("1", 0): page(0, 1, original), ("2", 0): page(0, 0)}
    async with settings_client(tmp_path, plex) as client:
        assert (
            await client.put(
                SETTINGS, json=SELECTION | {"token": ACCOUNT_TOKEN}, headers=MUTATION
            )
        ).status_code == 200
        assert (
            await client.post("/api/v1/catalogue/sync", headers=MUTATION)
        ).status_code == 200
        before = (await client.get("/api/v1/catalogue?include_missing=true")).json()
        changed = original | {"title": "Changed"}
        # The first page is valid but the second would skip an unseen item.
        plex.catalogue_pages["1", 0] = page(0, 2, changed)
        plex.catalogue_pages["1", 1] = page(2, 2)
        assert (
            await client.post("/api/v1/catalogue/sync", headers=MUTATION)
        ).status_code == 502
        assert (
            await client.get("/api/v1/catalogue?include_missing=true")
        ).json() == before


@pytest.mark.anyio
async def test_scheduled_catalogue_refresh_shares_lock_and_preserves_offline_search(
    tmp_path: Path, plex: PlexFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("BEEPCORN_CATALOGUE_SYNC_INTERVAL_SECONDS", "60")
    ticks: asyncio.Queue[float] = asyncio.Queue()
    advance: asyncio.Queue[None] = asyncio.Queue()

    async def wait_for_tick(interval: float) -> None:
        ticks.put_nowait(interval)
        await advance.get()

    monkeypatch.setattr(catalogue, "sleep", wait_for_tick)
    film = {"ratingKey": "31", "type": "movie", "title": "Available offline"}
    plex.catalogue_pages = {("1", 0): page(0, 1, film), ("2", 0): page(0, 0)}
    plex.catalogue_started = asyncio.Event()
    plex.catalogue_release = asyncio.Event()
    async with asyncio.timeout(5), settings_client(tmp_path, plex) as client:
        assert await ticks.get() == 60
        assert not plex.requests
        assert (
            await client.put(
                SETTINGS, json=SELECTION | {"token": ACCOUNT_TOKEN}, headers=MUTATION
            )
        ).status_code == 200
        advance.put_nowait(None)
        await plex.catalogue_started.wait()
        conflicting = await client.post("/api/v1/catalogue/sync", headers=MUTATION)
        assert conflicting.status_code == 409
        assert "already running" in conflicting.json()["detail"]
        plex.catalogue_release.set()
        assert await ticks.get() == 60
        initial = (await client.get("/api/v1/catalogue")).json()
        assert initial["items"][0]["title"] == film["title"]

        plex.catalogue_outage = True
        advance.put_nowait(None)
        assert await ticks.get() == 60
        assert (await client.get("/api/v1/catalogue")).json() == initial
        failed = await client.post("/api/v1/catalogue/sync", headers=MUTATION)
        assert failed.status_code == 502
        assert (await client.get("/api/v1/catalogue")).json() == initial

        plex.catalogue_outage = False
        advance.put_nowait(None)
        assert await ticks.get() == 60
        assert (await client.get("/api/v1/catalogue")).json() == initial


def poster_fixture(colour: str) -> bytes:
    output = BytesIO()
    Image.new("RGB", (20, 30), colour).save(output, "PNG")
    return output.getvalue()


@pytest.mark.anyio
async def test_selected_plex_artwork_is_local_when_upstream_changes_or_disappears(
    tmp_path: Path,
    plex: PlexFixture,
) -> None:
    plex.poster_png = poster_fixture("red")
    async with settings_client(tmp_path, plex) as client:
        settings = await client.put(
            SETTINGS, json=SELECTION | {"token": ACCOUNT_TOKEN}, headers=MUTATION
        )
        assert settings.status_code == 200
        created = await client.post(
            "/api/v1/cards",
            json={
                "target": {
                    "kind": "film",
                    "title": "Fixture film",
                    "media_key": "42",
                    "server_id": SERVER_ID,
                }
            },
            headers=MUTATION,
        )
        base = f"/api/v1/cards/{created.json()['id']}"
        options = f"{base}/plex-artwork"
        listed = await client.get(options)
        assert listed.status_code == 200
        (choice,) = listed.json()
        assert choice["selected"] is True
        assert set(choice) == {"id", "selected"}
        option = f"{options}/{choice['id']}"
        preview = await client.get(option)
        assert preview.status_code == 200
        assert preview.headers["content-type"] == "image/png"
        count = len(plex.requests)
        assert (await client.post(option)).status_code == 403
        assert len(plex.requests) == count
        selected = await client.post(option, headers=MUTATION)
        assert selected.status_code == 201
        assert selected.json()["revision"] == 2
        frozen = f"{base}/design-revisions/2/artwork"

        plex.poster_version = 2
        plex.poster_png = poster_fixture("blue")
        assert (await client.post(option, headers=MUTATION)).status_code == 404
        (next_choice,) = (await client.get(options)).json()
        assert next_choice["id"] != choice["id"]
        assert (await client.get(frozen)).content == preview.content

    plex.posters_offline = True
    async with settings_client(tmp_path, plex, setup=False) as client:
        assert (await client.get(options)).status_code == 502
        count = len(plex.requests)
        assert (await client.get(frozen)).content == preview.content
        assert len(plex.requests) == count
