# SPDX-License-Identifier: AGPL-3.0-only

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import UUID

import httpx
import pytest

from beepcorn import auth
from beepcorn.app import create_app

DESTINATIONS = "/api/v1/playback-destinations"
READERS = "/api/v1/readers"
MUTATION = {"X-Beepcorn-Request": "1"}
DESTINATION = {
    "name": "Fixture TV",
    "tv_entity_id": "media_player.fixture_tv",
    "input_entity_id": "media_player.fixture_tv",
    "input_source": "HDMI 1",
    "player_entity_id": "media_player.fixture_player",
}
PROGRAMMING = {
    "name": "Fixture Writer",
    "ha_device_id": "fixture-writer",
    "role": "programming",
}


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@asynccontextmanager
async def reader_client(
    data_dir: Path, *, setup: bool = False
) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(data_dir)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="https://beepcorn.test"
        ) as client,
    ):
        if setup:
            assert (await client.get(READERS)).status_code == 403
            assert (await client.get(DESTINATIONS)).status_code == 403
            secret = auth.issue_bootstrap_secret(app.state.database)
            assert secret is not None
            response = await client.post(
                "/api/v1/auth/setup",
                json={"bootstrap_secret": secret, "mode": "disabled"},
                headers=MUTATION,
            )
            assert response.status_code == 204
        yield client


@pytest.mark.anyio
async def test_readers_share_destination_and_profiles_persist(tmp_path: Path) -> None:
    async with reader_client(tmp_path, setup=True) as client:
        destination = await client.post(
            DESTINATIONS, json=DESTINATION, headers=MUTATION
        )
        assert destination.status_code == 201
        destination_id = destination.json()["id"]
        assert (await client.post(READERS, json=PROGRAMMING)).status_code == 403
        writer = await client.post(READERS, json=PROGRAMMING, headers=MUTATION)
        assert writer.status_code == 201
        assert writer.json()["destination_id"] is None

        for name, role, profile in [
            ("Room A", "playback", "profile-a"),
            ("Room B", "both", "profile-b"),
        ]:
            response = await client.post(
                READERS,
                json={
                    "name": name,
                    "ha_device_id": f"device-{profile}",
                    "role": role,
                    "destination_id": destination_id,
                    "plex_profile_id": profile,
                },
                headers=MUTATION,
            )
            assert response.status_code == 201

    async with reader_client(tmp_path) as client:
        assert (await client.get(DESTINATIONS)).json() == [destination.json()]
        readers = (await client.get(READERS)).json()
        assert [record["role"] for record in readers] == [
            "programming",
            "playback",
            "both",
        ]
        assert [record["plex_profile_id"] for record in readers] == [
            None,
            "profile-a",
            "profile-b",
        ]
        assert [record["destination_id"] for record in readers] == [
            None,
            destination_id,
            destination_id,
        ]
        assert (
            await client.delete(f"{DESTINATIONS}/{destination_id}", headers=MUTATION)
        ).status_code == 409


@pytest.mark.anyio
async def test_incomplete_configuration_and_duplicate_devices_are_rejected(
    tmp_path: Path,
) -> None:
    async with reader_client(tmp_path, setup=True) as client:
        malformed = DESTINATION | {"input_entity_id": "https://example.test"}
        assert (
            await client.post(DESTINATIONS, json=malformed, headers=MUTATION)
        ).status_code == 422
        destination = await client.post(
            DESTINATIONS, json=DESTINATION, headers=MUTATION
        )
        assert destination.status_code == 201
        assert (
            await client.post(
                DESTINATIONS, json=DESTINATION | {"name": "Duplicate"}, headers=MUTATION
            )
        ).status_code == 409
        destination_id = destination.json()["id"]

        for invalid in [
            PROGRAMMING | {"role": "both", "destination_id": destination_id},
            PROGRAMMING | {"role": "playback", "plex_profile_id": "fixture-profile"},
            PROGRAMMING | {"destination_id": destination_id},
        ]:
            assert (
                await client.post(READERS, json=invalid, headers=MUTATION)
            ).status_code == 422

        unknown = PROGRAMMING | {
            "role": "playback",
            "destination_id": str(UUID(int=42)),
            "plex_profile_id": "fixture-profile",
        }
        assert (
            await client.post(READERS, json=unknown, headers=MUTATION)
        ).status_code == 409
        assert (await client.get(READERS)).json() == []
        assert (
            await client.post(READERS, json=PROGRAMMING, headers=MUTATION)
        ).status_code == 201
        assert (
            await client.post(
                READERS, json=PROGRAMMING | {"name": "Duplicate"}, headers=MUTATION
            )
        ).status_code == 409


@pytest.mark.anyio
async def test_updates_and_unassigns_reader_before_deleting_destination(
    tmp_path: Path,
) -> None:
    async with reader_client(tmp_path, setup=True) as client:
        destination = await client.post(
            DESTINATIONS, json=DESTINATION, headers=MUTATION
        )
        destination_url = f"{DESTINATIONS}/{destination.json()['id']}"
        updated = await client.put(
            destination_url,
            json=DESTINATION | {"input_source": "HDMI 2"},
            headers=MUTATION,
        )
        assert updated.status_code == 200
        assert updated.json()["input_source"] == "HDMI 2"
        reader = await client.post(
            READERS,
            json=PROGRAMMING
            | {
                "role": "both",
                "destination_id": destination.json()["id"],
                "plex_profile_id": "fixture-profile",
            },
            headers=MUTATION,
        )
        assert reader.status_code == 201
        reader_url = f"{READERS}/{reader.json()['id']}"
        response = await client.put(reader_url, json=PROGRAMMING, headers=MUTATION)
        assert response.status_code == 200
        assert response.json()["destination_id"] is None
        assert response.json()["plex_profile_id"] is None
        assert (
            await client.delete(destination_url, headers=MUTATION)
        ).status_code == 204
        assert (await client.delete(reader_url, headers=MUTATION)).status_code == 204
        assert (await client.delete(reader_url, headers=MUTATION)).status_code == 404


@pytest.mark.anyio
async def test_distinct_control_roles_survive_restart(tmp_path: Path) -> None:
    config = DESTINATION | {
        "remote_entity_id": "remote.box",
        "plex_entity_id": "media_player.plex_box",
        "scan_entity_id": "button.discover",
    }
    async with reader_client(tmp_path, setup=True) as client:
        for field in ("remote_entity_id", "plex_entity_id", "scan_entity_id"):
            invalid = config | {field: config["player_entity_id"]}
            assert (
                await client.post(DESTINATIONS, json=invalid, headers=MUTATION)
            ).status_code == 422
        saved = await client.post(DESTINATIONS, json=config, headers=MUTATION)
        assert saved.status_code == 201
        duplicate = config | {
            "player_entity_id": "media_player.other",
            "remote_entity_id": "remote.other",
        }
        assert (
            await client.post(DESTINATIONS, json=duplicate, headers=MUTATION)
        ).status_code == 409
    async with reader_client(tmp_path) as client:
        assert (await client.get(DESTINATIONS)).json() == [
            config | {"id": saved.json()["id"]}
        ]
