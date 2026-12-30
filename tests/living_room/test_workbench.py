# SPDX-License-Identifier: AGPL-3.0-only

from pathlib import Path

import pytest
from test_control import action, send, unlock
from test_host import isolated  # noqa: F401
from test_household import home

from dev.living_room.access import API
from dev.living_room.workbench import PATH

pytestmark = pytest.mark.anyio


async def test_preview_and_reset_require_explicit_consent(tmp_path: Path):
    async with home(tmp_path, "clean") as (house, client):
        room = house.room
        generation = room.world.generation
        assert (await client.get(PATH)).status_code == 401
        await unlock(room, client)
        assert len((await client.get(PATH)).json()["presets"]) == 13
        select = PATH + "/select"
        body = {"name": "slow-wake"}
        assert (
            await client.post(select, json=body, headers={"X-Room-CSRF": "bad"})
        ).status_code == 403
        preview = (await client.post(select, json=body)).json()["selected"]
        assert preview["faults"] == 1 and preview["reset"]
        saved = (await client.get(PATH + "/export")).content
        for raw in [
            b'{"name":"unsafe-canary"}',
            b'{"version":1,' + saved[1:],
            b"[" * 3000,
        ]:
            response = await client.post(PATH + "/import", content=raw)
            assert response.status_code == 422 and b"canary" not in response.content
        assert (
            await client.post(PATH + "/import", content=b"x" * 1048577)
        ).status_code == 413
        for value in [False, 1, "true", None]:
            assert (
                await client.post(PATH + "/begin", json={"confirm": value})
            ).status_code == 422
        assert room.world.generation == generation
        assert (await client.get(PATH + "/export")).content == saved
        for _ in range(2):
            assert (await client.post(PATH + "/begin", json={"confirm": True})).json()[
                "replaying"
            ]
            assert room.world.generation != generation
            generation = room.world.generation
            assert (await client.get(PATH)).status_code == 401
            await unlock(room, client)
            assert (
                await client.post(API + "/actions", json=action(room, "desk", "lift"))
            ).status_code == 409
            assert (await client.post("/api/v1/auth/login", json={})).status_code == 409
            assert (await client.post(select, json=body)).status_code == 409
            assert (await client.post(PATH + "/step", json={})).json()["index"] == 1
            result = (await client.post(PATH + "/run", json={})).json()
            assert result["complete"] and not result["replaying"]
            assert not result["failure"] and not result["divergence"]
            assert result["index"] == preview["steps"]


async def test_record_failing_run_and_abort(tmp_path: Path):
    async with home(tmp_path, "clean") as (house, client):
        room = house.room
        await unlock(room, client)
        await client.post(PATH + "/record", json={"name": "failed-tap"})
        await send(room, client, "desk", "present", card="blank")
        assert (
            await client.post(
                PATH + "/expect", json={"metric": "lounge.owned", "equals": True}
            )
        ).status_code == 200
        status = (await client.post(PATH + "/stop", json={})).json()
        assert status["selected"]["steps"] == 2
        raw = (await client.get(PATH + "/export")).content
        assert (await client.post(PATH + "/import", content=raw)).status_code == 200
        for op in ["abort", "run", "run"]:
            await client.post(PATH + "/begin", json={"confirm": True})
            await unlock(room, client)
            result = (await client.post(PATH + "/" + op, json={})).json()
            assert not result["complete"] and not result["replaying"]
            assert bool(result["failure"]) == (op == "run")


async def test_incomplete_recording_cannot_export_a_previous_selection(tmp_path: Path):
    async with home(tmp_path, "clean") as (house, client):
        await unlock(house.room, client)
        await client.post(PATH + "/select", json={"name": "film-night"})
        await client.post(PATH + "/record", json={"name": "empty"})
        report = (await client.post(PATH + "/stop", json={})).json()
        assert report["recording"]["incomplete"] and not report["selected"]
        assert (await client.get(PATH + "/export")).status_code == 409
