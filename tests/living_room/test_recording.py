# SPDX-License-Identifier: AGPL-3.0-only

import json
from pathlib import Path

import pytest
from starlette.types import Message
from test_control import send, unlock
from test_host import isolated  # noqa: F401
from test_household import home
from test_ingress import lease
from test_plex_transport import ATLAS
from test_registry import PLAY, READERS, both, configure

from beepcorn.auth import SESSION_COOKIE, issue_bootstrap_secret
from dev.living_room import scenario as s
from dev.living_room.ha_peer import HA_TOKEN
from dev.living_room.interpreter import Interpreter, ReplayError
from dev.living_room.plex_transport import ACCOUNT_TOKEN
from dev.living_room.recording import RecordingError, preview
from dev.living_room.runner import execute

pytestmark = pytest.mark.anyio


async def test_clean_claim_aliases_pairing_time_and_remote_round_trip(
    tmp_path: Path,
) -> None:
    async with home(tmp_path, "clean") as (house, client):
        room = house.room
        assert room.app
        await unlock(room, client)
        recorder = room.recorder
        recorder.start("first-film")
        password = "PRIVATE-DEMO-SIGN-IN"
        secret = issue_bootstrap_secret(room.app.state.database)
        assert secret
        assert (
            await client.post(
                "/api/v1/auth/setup",
                json={
                    "mode": "password",
                    "password": password,
                    "bootstrap_secret": secret,
                },
            )
        ).status_code == 204
        assert (
            await client.post("/api/v1/auth/login", json={"password": password})
        ).status_code == 204
        key, reader, card = await configure(client)
        settings = both(key) | {"name": "PERSONAL-READER-LABEL"}
        assert (await client.put(f"{READERS}/{reader}", json=settings)).is_success
        art = f"/api/v1/cards/{card}/plex-artwork"
        poster = (await client.get(art)).json()[0]["id"]
        assert (await client.post(f"{art}/{poster}")).is_success
        path = await lease(client, reader, card)
        await send(room, client, "desk", "present", card="series")
        await send(room, client, "clock", "advance", ms=1000)
        assert (await client.get(path)).json()["status"] == "complete"
        await send(room, client, "desk", "lift")
        await send(room, client, "desk", "present", card="series")
        await send(room, client, "clock", "advance", ms=2222)
        await send(room, client, "lounge", "pause")
        recorder.add(
            s.Expect(at_ms=0, op="expect", metric="lounge.status", equals="paused")
        )
        recorder.add(
            s.Expect(at_ms=0, op="expect", metric="lounge.position_ms", equals=332222)
        )
        assert recorder.stop().incomplete is None
        raw = recorder.export().model_dump_json()
        tag = room.readers.props["series"].content
        assert tag
        for value in (
            password,
            secret,
            HA_TOKEN,
            ACCOUNT_TOKEN,
            reader,
            key,
            tag,
            poster,
            path.rsplit("/", 1)[-1],
            client.cookies[SESSION_COOKIE],
            "PERSONAL-READER-LABEL",
            "Stored snapshot",
        ):
            if value in raw:
                pytest.fail("Private value in scenario")
        safe = preview(raw)
        assert safe.reset and safe.fixture == "clean@1" and safe.duration_ms == 3222
        assert safe.assertions == 2 and safe.household >= 7
        script = s.parse_scenario(raw)
        assert any(
            isinstance(step, s.Pair) and step.cards == ("card-1",)
            for step in script.steps
        )
    first = await execute(script, ATLAS)
    assert first.diff(await execute(script, ATLAS)) is None
    requests = [e.request for e in first.events if e.request]
    assert requests and all(
        first.events[alias - 1].action == "request" for alias in requests
    )


async def test_failure_from_controls_replays_twice_and_in_room(tmp_path: Path) -> None:
    async with home(tmp_path) as (house, client):
        room = house.room
        await unlock(room, client)
        tape = room.recorder
        tape.start("reply-lost")
        await send(
            room,
            client,
            "lounge",
            "fault",
            on="start",
            phase="after",
            effect="drop",
            ttl_ms=20000,
        )
        await send(room, client, "desk", "present", card="film")
        await send(room, client, "clock", "step")
        assert room.sessions.current("lounge")
        assert any(
            e.cue == "failure" and e.outcome == "delivered" for e in room.ingress.cues
        )
        tape.add(s.Expect(at_ms=0, op="expect", metric="desk.failure_cues", equals=1))
        tape.add(s.Expect(at_ms=0, op="expect", metric="lounge.owned", equals=False))
        tape.add(
            s.Count(
                at_ms=0, op="forbid", target="desk", action="scan", outcome="success"
            )
        )
        assert tape.stop().incomplete is None
        script = s.parse_scenario(tape.export().model_dump_json())
        await room.reset("family", seed=script.seed)
        live = await Interpreter(room, script).run()
        assert not room.recorder.active
    first = await execute(script, ATLAS)
    assert first.diff(live) is None
    assert first.diff(await execute(script, ATLAS)) is None
    wrong = s.Expect(
        at_ms=script.steps[-1].at_ms, op="expect", metric="lounge.owned", equals=True
    )
    changed = script.model_copy(update={"steps": script.steps + (wrong,)})
    with pytest.raises(ReplayError, match="observed False"):
        await execute(changed, ATLAS)


async def test_approval_is_an_intent_without_reusing_the_browser_token(
    tmp_path: Path,
) -> None:
    async with home(tmp_path) as (house, client):
        assert house.password
        tape = house.room.recorder
        tape.start()
        assert (
            await client.post(
                "/api/v1/auth/login",
                json={"password": house.password.get_secret_value()},
            )
        ).is_success
        intent = {"reader_id": house.readers["desk"], "card_id": house.cards["film"]}
        assert (await client.post(PLAY, json=intent)).json()["outcome"] == "submitted"
        intent["card_id"] = house.cards["series"]
        response = (await client.post(PLAY, json=intent)).json()
        assert response["outcome"] == "confirm"
        token = response["confirmation"]
        assert (await client.post(PLAY, json=intent | {"confirmation": token})).json()[
            "outcome"
        ] == "submitted"
        tape.add(
            s.Expect(at_ms=0, op="expect", metric="lounge.item", equals="series-1-3")
        )
        assert not tape.stop().incomplete
        raw = tape.export().model_dump_json()
        assert token not in raw
        script = s.parse_scenario(raw)
        assert [step.op for step in script.steps] == [
            "play",
            "play",
            "approve_switch",
            "expect",
        ]
    await execute(script, ATLAS)


async def test_unsupported_upload_never_blocks_household_and_never_exports(
    tmp_path: Path,
) -> None:
    async with home(tmp_path) as (house, client):
        assert house.password
        tape = house.room.recorder
        tape.start()
        assert (
            await client.post(
                "/api/v1/auth/login",
                json={"password": house.password.get_secret_value()},
            )
        ).is_success
        with pytest.raises(RecordingError):
            tape.export()
        card = house.cards["film"]
        path = f"/api/v1/cards/{card}"
        before = (await client.get(path)).json()["current_design"]["revision"]
        updated = await client.post(path + "/artwork", content=ATLAS.read_bytes())
        assert updated.status_code == 201
        assert (await client.get(path)).json()["current_design"]["revision"] > before
        assert "family@1" in (tape.stop().incomplete or "")
        with pytest.raises(RecordingError, match="Unsupported"):
            tape.export()


async def test_late_or_unknown_baseline_rejected(tmp_path: Path) -> None:
    async with home(tmp_path) as (house, client):
        room = house.room
        await unlock(room, client)
        with pytest.raises(RecordingError):
            room.recorder.start("../unsafe")
        await send(room, client, "desk", "present", card="unknown")
        with pytest.raises(RecordingError, match="fresh"):
            room.recorder.start()


def test_preview_validates_without_executing() -> None:
    path = Path(__file__).parents[2] / "dev/living_room/presets/slow-wake.json"
    info = preview(path.read_bytes())
    assert info.name == "slow-wake" and info.reset
    assert info.duration_ms == 6000 and info.faults == 1
    with pytest.raises(s.ScenarioError):
        preview(path.read_text().replace('"film"', '"https://untrusted.example"'))


async def test_fragmented_result_preserves_admission_order_without_labels(
    tmp_path: Path,
) -> None:
    async with home(tmp_path) as (house, _):
        tape = house.room.recorder
        tape.start()

        async def receive() -> Message:
            return {"type": "http.disconnect"}

        sent = []

        async def send_message(message: Message) -> None:
            sent.append(message["type"])

        _, write = tape.wrap(
            {"path": "/api/v1/readers", "method": "POST"}, receive, send_message
        )
        data = json.dumps(
            {
                "id": house.readers["desk"],
                "ha_device_id": "desk",
                "role": "programming",
                "name": "PRIVATE LABEL",
            }
        ).encode()
        await write({"type": "http.response.start", "status": 201})
        await write(
            {"type": "http.response.body", "body": data[:12], "more_body": True}
        )
        tape.add(s.Expect(at_ms=0, op="expect", metric="desk.connected", equals=True))
        await write(
            {"type": "http.response.body", "body": data[12:], "more_body": True}
        )
        await write({"type": "http.response.body", "body": b""})
        assert not tape.stop().incomplete and len(sent) == 4
        result = tape.export()
        assert [step.op for step in result.steps] == ["save_reader", "expect"]
        assert "PRIVATE LABEL" not in result.model_dump_json()


async def test_expired_web_approval_cannot_be_replayed_as_a_fresh_grant(
    tmp_path: Path,
) -> None:
    async with home(tmp_path) as (house, client):
        room = house.room
        assert house.password
        await unlock(room, client)
        room.recorder.start()
        assert (
            await client.post(
                "/api/v1/auth/login",
                json={"password": house.password.get_secret_value()},
            )
        ).is_success
        intent = {"reader_id": house.readers["desk"], "card_id": house.cards["film"]}
        assert (await client.post(PLAY, json=intent)).json()["outcome"] == "submitted"
        intent["card_id"] = house.cards["series"]
        token = (await client.post(PLAY, json=intent)).json()["confirmation"]
        await send(room, client, "clock", "advance", ms=5000)
        response = await client.post(PLAY, json=intent | {"confirmation": token})
        assert response.json()["outcome"] == "unavailable"
        assert room.recorder.stop().incomplete
        with pytest.raises(RecordingError):
            room.recorder.export()


async def test_owned_stop_replays_as_stop_and_never_as_play(tmp_path: Path) -> None:
    async with home(tmp_path) as (house, client):
        assert house.password
        tape = house.room.recorder
        tape.start()
        assert (
            await client.post(
                "/api/v1/auth/login",
                json={"password": house.password.get_secret_value()},
            )
        ).is_success
        intent = {"reader_id": house.readers["desk"], "card_id": house.cards["film"]}
        assert (await client.post(PLAY, json=intent)).json()["outcome"] == "submitted"
        assert house.room.sessions.current("lounge")
        assert (await client.post(PLAY, json=intent | {"action": "stop"})).json()[
            "outcome"
        ] == "submitted"
        assert house.room.sessions.current("lounge") is None
        await house.room.world.clock.advance(0)
        tape.add(s.Expect(at_ms=0, op="expect", metric="lounge.owned", equals=False))
        assert not tape.stop().incomplete
        script = s.parse_scenario(tape.export().model_dump_json())
        assert [step.op for step in script.steps] == ["play", "stop_card", "expect"]
    await execute(script, ATLAS)


async def test_rejected_stop_cannot_become_a_replayable_action(tmp_path: Path) -> None:
    async with home(tmp_path) as (house, client):
        assert house.password
        tape = house.room.recorder
        tape.start()
        assert (
            await client.post(
                "/api/v1/auth/login",
                json={"password": house.password.get_secret_value()},
            )
        ).is_success
        stop = {
            "reader_id": house.readers["desk"],
            "card_id": house.cards["film"],
            "action": "stop",
        }
        assert (await client.post(PLAY, json=stop)).json()["outcome"] == "unavailable"
        assert tape.stop().incomplete
        with pytest.raises(RecordingError):
            tape.export()
