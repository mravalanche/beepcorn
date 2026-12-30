# SPDX-License-Identifier: AGPL-3.0-only

from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select
from test_pairing import CARDS, HEADERS, READERS
from test_playback_session import Device
from test_readers import DESTINATION, DESTINATIONS

from beepcorn.activity import events
from beepcorn.app import create_app
from beepcorn.auth import issue_bootstrap_secret
from beepcorn.cards import bindings
from beepcorn.playback_api import Pipeline, PlayerPort
from beepcorn.plex_playback import StreamEvidence
from beepcorn.scan_dispatcher import DestinationSnapshot, ObservedSession

pytestmark = pytest.mark.anyio
URL = "/api/v1/play"
TAG = {
    "event_type": "tag_scanned",
    "data": {"device_id": "desk", "tag_id": "secret-tag"},
}


@pytest.fixture
def anyio_backend():
    return "asyncio"


class Player(Device):
    key = ""

    async def observe_start(self, request_id: str):
        return StreamEvidence(self.key, self.state)


@asynccontextmanager
async def running(path: Path, *, enabled=True, **options):
    ports: dict[str, PlayerPort] = {}
    cues: list[str] = []

    async def feedback(device: str, cue: str):
        assert device == "desk"
        cues.append(cue)

    app = create_app(path, playback_ports=ports, feedback=feedback, **options)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="https://fixture.test"
        ) as client,
    ):
        pipe: Pipeline = app.state.playback
        secret = issue_bootstrap_secret(pipe.engine)
        if secret:
            assert (await client.post(URL, json={})).status_code == 403
            await client.post(
                "/api/v1/auth/setup",
                json={"mode": "disabled", "bootstrap_secret": secret},
                headers=HEADERS,
            )
            await client.post(
                CARDS,
                json={
                    "target": {
                        "kind": "series",
                        "server_id": "local",
                        "media_key": "123",
                        "title": "Orbit",
                    }
                },
                headers=HEADERS,
            )
            key = (
                await client.post(DESTINATIONS, json=DESTINATION, headers=HEADERS)
            ).json()["id"]
            await client.post(
                READERS,
                json={
                    "name": "Desk",
                    "ha_device_id": "desk",
                    "role": "both",
                    "destination_id": key,
                    "plex_profile_id": "child",
                },
                headers=HEADERS,
            )
            with pipe.engine.begin() as db:
                db.execute(bindings.insert().values(card_id=1, tag_id="secret-tag"))
        reader = (await client.get(READERS)).json()[0]
        player = Player()
        player.key = reader["destination_id"]
        if enabled:
            ports[player.key] = player
        yield client, pipe, player, cues, {"reader_id": reader["id"], "card_id": 1}


async def test_scan_once_shared_with_web_and_logged(tmp_path: Path):
    async with running(tmp_path) as (client, pipe, player, cues, body):
        assert (await pipe.scan(TAG)).outcome == "submitted"
        assert (await pipe.scan(TAG)).outcome == "ignored"
        assert cues == ["read", "success"]
        assert (await client.post(URL, json=body)).status_code == 403
        assert (await client.post(URL, json=body, headers=HEADERS)).json()[
            "outcome"
        ] == "submitted"
        assert player.commands[-2:] == ["one", "pause"]
        pipe.pairing.removed("desk")
        await pipe.scan(TAG)
        assert player.commands[-1] == "resume"
        with pipe.engine.connect() as db:
            rows = db.execute(
                select(events).where(events.c.request_id.is_not(None))
            ).all()
        assert [row.kind for row in rows[:3]] == [
            "scan",
            "playback_request",
            "playback_outcome",
        ]
        assert rows[0].request_id == rows[2].request_id
        assert "secret-tag" not in str(rows)


async def test_visible_web_confirmation_no_replay(tmp_path: Path):
    async with running(tmp_path) as (client, _pipe, player, cues, body):
        player.state = DestinationSnapshot(
            4, ObservedSession("other", "owner", "other", "playing")
        )

        async def send(**kwargs):
            return (
                await client.post(URL, json={**body, **kwargs}, headers=HEADERS)
            ).json()

        assert (await send())["outcome"] == "confirm"
        token = (await send())["confirmation"]
        assert token and not player.commands
        assert (await send(confirmation=token))["outcome"] == "submitted"
        assert (await send(confirmation=token))["outcome"] == "unavailable"
        assert player.commands[-1] == "one"
        assert not cues


async def test_web_and_scan_cannot_confirm_each_other(tmp_path: Path):
    async with running(tmp_path) as (client, pipe, player, cues, body):
        player.state = DestinationSnapshot(
            4, ObservedSession("other", "owner", "other", "playing")
        )
        await client.post(URL, json=body, headers=HEADERS)
        assert (await pipe.scan(TAG)).outcome == "confirm"
        assert cues == ["read", "confirm"]
        assert not player.commands
        pipe.pairing.removed("desk")
        assert (await pipe.scan(TAG)).outcome == "submitted"


async def test_stale_web_confirmation_never_becomes_fresh_play(tmp_path: Path):
    async with running(tmp_path) as (client, _pipe, player, _cues, body):
        player.state = DestinationSnapshot(
            4, ObservedSession("other", "owner", "other", "playing")
        )
        token = (await client.post(URL, json=body, headers=HEADERS)).json()[
            "confirmation"
        ]
        player.state = DestinationSnapshot(5)
        response = await client.post(
            URL, json={**body, "confirmation": token}, headers=HEADERS
        )
        assert response.json()["outcome"] == "unavailable"
        assert not player.commands


@pytest.mark.parametrize("mode", ["missing", "wrong", "timeout", "unknown"])
async def test_failure_cues(tmp_path: Path, mode):
    async with running(tmp_path, enabled=mode != "missing") as (
        _,
        pipe,
        player,
        cues,
        _,
    ):
        player.wrong = mode == "wrong"
        player.timeout = mode == "timeout"
        event = (
            TAG
            if mode != "unknown"
            else {**TAG, "data": {"device_id": "desk", "tag_id": "unknown"}}
        )
        result = await pipe.scan(event)
        assert result.outcome in ("timeout", "unavailable", "mismatch", "unknown_tag")
        assert cues == ["read", "unknown_tag" if mode == "unknown" else "failure"]
        with pipe.engine.connect() as db:
            assert not db.scalar(
                select(events.c.id).where(
                    events.c.kind == "playback_outcome", events.c.outcome == "success"
                )
            )


async def test_feedback_outage_does_not_retry_playback(tmp_path: Path):
    async with running(tmp_path) as (_, pipe, player, _cues, _):

        async def failed(device, cue):
            raise OSError("private")

        pipe.feedback = failed
        assert (await pipe.scan(TAG)).outcome == "submitted"
        assert player.commands.count("one") == 1


async def test_intervening_revision_prevents_success(tmp_path: Path):
    async with running(tmp_path) as (_, pipe, player, cues, _):

        async def changed(request_id: str):
            evidence = StreamEvidence(player.key, player.state)
            player.state = DestinationSnapshot(
                player.state.revision + 1, player.state.session
            )
            return evidence

        player.observe_start = changed
        assert (await pipe.scan(TAG)).outcome == "mismatch"
        assert cues == ["read", "failure"]
        assert not pipe.owners[player.key].current


async def test_binding_removed_during_acknowledgement(tmp_path: Path):
    async with running(tmp_path) as (_, pipe, player, _cues, _):

        async def remove_binding(device, cue):
            with pipe.engine.begin() as db:
                db.execute(bindings.delete())

        pipe.feedback = remove_binding
        assert (await pipe.scan(TAG)).outcome == "mismatch"
        assert not player.commands


async def test_two_readers_and_reconnect_cannot_supply_second_tap(tmp_path: Path):
    async with running(tmp_path) as (client, pipe, player, _cues, _body):
        pipe.feedback = None
        hall = {
            "event_type": "tag_scanned",
            "data": {"device_id": "hall", "tag_id": "secret-tag"},
        }
        second = await client.post(
            READERS,
            json={
                "name": "Hall",
                "ha_device_id": "hall",
                "role": "playback",
                "destination_id": player.key,
                "plex_profile_id": "child",
            },
            headers=HEADERS,
        )
        assert second.status_code == 201
        player.state = DestinationSnapshot(
            4, ObservedSession("other", "owner", "other", "playing")
        )
        assert (await pipe.scan(TAG)).outcome == "confirm"
        pipe.pairing.removed("desk")
        assert (await pipe.scan(hall)).outcome == "confirm"
        pipe.disconnect("hall")
        assert (await pipe.scan(hall)).outcome == "ignored"
        pipe.pairing.removed("hall")
        assert (await pipe.scan(hall)).outcome == "confirm"
        assert not player.commands
        pipe.pairing.removed("hall")
        assert (await pipe.scan(hall)).outcome == "submitted"
        assert player.commands.count("one") == 1


async def test_failed_observation_consumes_candidate(tmp_path: Path):
    async with running(tmp_path) as (_, pipe, player, _cues, _body):
        player.state = DestinationSnapshot(
            4, ObservedSession("other", "owner", "other", "playing")
        )
        original = player.snapshot

        async def unavailable() -> DestinationSnapshot:
            raise ConnectionError

        assert (await pipe.scan(TAG)).outcome == "confirm"
        pipe.pairing.removed("desk")
        player.snapshot = unavailable
        assert (await pipe.scan(TAG)).outcome == "failed"
        pipe.pairing.removed("desk")
        player.snapshot = original
        assert (await pipe.scan(TAG)).outcome == "confirm"
        assert not player.commands


async def test_disconnected_during_acknowledgement_drops_queued_scan(tmp_path: Path):
    async with running(tmp_path) as (_, pipe, player, _cues, _body):

        async def offline(device, cue):
            if cue == "read":
                pipe.disconnect(device)

        pipe.feedback = offline
        assert (await pipe.scan(TAG)).outcome == "unavailable"
        assert not player.commands
