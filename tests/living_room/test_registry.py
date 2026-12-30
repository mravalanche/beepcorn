# SPDX-License-Identifier: AGPL-3.0-only

from pathlib import Path
from uuid import UUID

import httpx
import pytest
from test_host import (
    GUARD,
    HA,
    ORIGIN,
    PLEX,
    SETTINGS,
    host_client,
    isolated,  # noqa: F401 - remove ambient integration overrides
)
from test_plex_transport import SELECTION

from dev.living_room.ha_peer import PRESENCE, ROOMS
from dev.living_room.library import SERVER
from dev.living_room.plex_transport import ACCOUNT_TOKEN, RESTRICTED_TOKEN

pytestmark = pytest.mark.anyio
DESTINATIONS = "/api/v1/playback-destinations"
READERS = "/api/v1/readers"
PAIRING = "/api/v1/pairing"
PLAY = "/api/v1/play"
DESK = {"name": "Desk", "ha_device_id": "desk", "role": "programming"}


def destination(alias: str = "lounge") -> dict[str, str]:
    room = ROOMS[alias]
    return {
        "name": alias,
        "tv_entity_id": room.tv_entity_id,
        "input_entity_id": room.input_entity_id,
        "input_source": room.input_source,
        "player_entity_id": room.player_entity_id,
    }


def both(key: str) -> dict[str, str]:
    return DESK | {"role": "both", "plex_profile_id": "701", "destination_id": key}


async def card(client: httpx.AsyncClient, *, film: bool = False) -> int:
    response = await client.post(
        "/api/v1/cards",
        json={
            "target": {
                "server_id": SERVER.id,
                "kind": "film" if film else "series",
                "media_key": "42" if film else "50",
                "title": "Stored snapshot",
            }
        },
    )
    assert response.status_code == 201
    return response.json()["id"]


async def configure(client: httpx.AsyncClient) -> tuple[str, str, int]:
    assert (await client.patch(SETTINGS, json=HA)).status_code == 200
    assert (
        await client.put(PLEX, json=SELECTION | {"token": ACCOUNT_TOKEN})
    ).status_code == 200
    assert (await client.post("/api/v1/catalogue/sync")).status_code == 200
    key = (await client.post(DESTINATIONS, json=destination())).json()["id"]
    reader = (await client.post(READERS, json=both(key))).json()["id"]
    return key, reader, await card(client)


async def test_live_registration_and_source_scope(tmp_path: Path) -> None:
    async with host_client(tmp_path) as (room, client):
        assert room.app
        registry = room.registry
        assert room.app.state.pairing.ports is registry.writers
        assert room.app.state.playback.ports is registry.players
        assert not registry.enabled and not registry.writers and not registry.players
        reader = (await client.post(READERS, json=DESK)).json()["id"]
        key = (await client.post(DESTINATIONS, json=destination())).json()["id"]
        assert (await client.get(PAIRING + "/readers")).json()[0]["methods"] == []
        assert (await client.patch(SETTINGS, json=HA)).status_code == 200
        assert registry.enabled and not registry.players
        assert (await client.get(PAIRING + "/readers")).json()[0]["methods"] == [
            "writer"
        ]
        writer = registry.writers["desk"]
        assert (
            await client.put(PLEX, json=SELECTION | {"token": ACCOUNT_TOKEN})
        ).status_code == 200
        assert registry.by_room("lounge") is registry.players[key]
        assert not registry.permits(reader, key)
        assert (
            await client.put(f"{READERS}/{reader}", json=both(key))
        ).status_code == 200
        assert writer.retired and not writer.methods
        assert registry.permits(reader, key)
        current = registry.players[key]
        for field, value in (
            ("tv_entity_id", ROOMS["study"].tv_entity_id),
            ("input_entity_id", ROOMS["study"].input_entity_id),
            ("input_source", "HDMI 3"),
            ("player_entity_id", "media_player.unknown"),
        ):
            response = await client.put(
                f"{DESTINATIONS}/{key}", json=destination() | {field: value}
            )
            assert response.status_code == 200
            assert not registry.players and not current.current()
            assert (
                await client.put(f"{DESTINATIONS}/{key}", json=destination())
            ).status_code == 200
            assert registry.players[key] is not current and not current.current()
            current = registry.players[key]
        assert (await client.delete(f"{DESTINATIONS}/{key}")).status_code == 409
        assert registry.players[key] is current
        assert (await client.delete(f"{READERS}/{reader}")).status_code == 204
        assert not registry.writers and not registry.permits(reader, key)
        assert (await client.delete(f"{DESTINATIONS}/{key}")).status_code == 204
        assert not registry.players and not registry.by_room("lounge")
    assert not registry.enabled


async def test_scope_and_capability_intersection(tmp_path: Path) -> None:
    async with host_client(tmp_path) as (room, client):
        key, reader, card_id = await configure(client)
        registry = room.registry
        restricted = ""
        for device, profile, methods in (
            ("unknown", "701", ()),
            ("phone", "absent", ("phone",)),
            ("den", "703", ()),
        ):
            record = both(key) | {
                "name": device,
                "ha_device_id": device,
                "plex_profile_id": profile,
            }
            saved = (await client.post(READERS, json=record)).json()["id"]
            writer = registry.writers.get(device)
            assert (writer.methods if writer else ()) == methods
            assert registry.permits(saved, key) == (device == "den")
            if device != "den":
                outcome = (
                    await client.post(
                        PLAY, json={"reader_id": saved, "card_id": card_id}
                    )
                ).json()["outcome"]
                assert outcome == "unavailable"
                assert not room.televisions["lounge"].shield.power
            else:
                restricted = saved
        assert registry.permits(reader, key)
        current = registry.players[key]
        limited = SELECTION | {"library_ids": ["2"], "token": RESTRICTED_TOKEN}
        assert (await client.put(PLEX, json=limited)).status_code == 200
        assert not current.current()
        assert not registry.permits(reader, key)
        assert registry.permits(restricted, key)
        assert not room.sessions.current("lounge")
        assert (
            await client.patch(SETTINGS, json={"home_assistant_token": None})
        ).status_code == 200
        assert not registry.enabled and not registry.players and not registry.writers


async def test_retiring_writer_cancels_active_lease_and_pending_effect(
    tmp_path: Path,
) -> None:
    async with host_client(tmp_path) as (room, client):
        assert room.app
        key, reader, card_id = await configure(client)
        writer = room.registry.writers["desk"]
        started = await client.post(
            PAIRING + "/sessions",
            json={"reader_id": reader, "card_ids": [card_id], "method": "writer"},
        )
        assert started.status_code == 201
        path = PAIRING + "/sessions/" + started.json()["id"]
        room.readers.place("desk", "blank")
        await room.peer.update({PRESENCE["desk"]: "on"})
        assert not room.app.state.pairing.present("desk", None)
        assert (await client.get(path)).json()["status"] == "verify"
        await room.world.clock.advance(499)
        assert (
            await client.put(
                f"{READERS}/{reader}", json=both(key) | {"role": "playback"}
            )
        ).status_code == 200
        assert writer.retired and not writer.methods and not room.registry.writers
        assert (await client.get(path)).json()["status"] == "disconnected"
        await room.world.clock.advance(1000)
        assert room.readers.props["blank"].content is None
        assert not (await client.get(f"/api/v1/cards/{card_id}")).json()["paired"]


@pytest.mark.parametrize("wrapped", [True, False])
async def test_during_delayed_command_check_saved_destination(
    tmp_path: Path, wrapped: bool
) -> None:
    async with host_client(tmp_path) as (room, client):
        assert room.app
        key, reader, card_id = await configure(client)
        old = room.registry.players[key]
        tv = room.televisions["lounge"]
        tv.delay_ms["wake_player"] = 100
        pipeline = room.app.state.playback
        lock = pipeline.dispatcher.lock(key)
        task = room.world.clock.spawn(
            pipeline.route(UUID(reader), card_id), name="delayed"
        )
        await room.world.clock.advance(99)
        assert not task.done() and lock.locked()
        # The unwrapped mutation represents the gap after a successful commit
        # and before the host has sent the response or refreshed its registry.
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=room.app), base_url=ORIGIN, headers=GUARD
        ) as direct:
            update = client if wrapped else direct
            reply = await update.put(
                f"{DESTINATIONS}/{key}", json=destination() | {"input_source": "HDMI 2"}
            )
            assert reply.status_code == 200
        assert not old.current()
        assert (key not in room.registry.players) == wrapped
        await room.world.clock.advance(1)
        assert task.result().outcome in ("failed", "mismatch", "unavailable")
        assert not tv.shield.power and not room.sessions.current("lounge")
        assert pipeline.dispatcher.lock(key) is lock and not lock.locked()


async def test_configuration_edit_revokes_switch_and_owner_only_in_affected_room(
    tmp_path: Path,
) -> None:
    async with host_client(tmp_path) as (room, client):
        assert room.app
        key, reader, card_id = await configure(client)
        other_key = (await client.post(DESTINATIONS, json=destination("study"))).json()[
            "id"
        ]
        study = room.registry.players[other_key]
        previous = room.registry.players[key]
        pipe = room.app.state.playback
        lock = pipe.dispatcher.lock(key)
        assert (
            await client.post(PLAY, json={"reader_id": reader, "card_id": card_id})
        ).json()["outcome"] == "submitted"
        assert pipe.owners[key].current
        candidate = {"reader_id": reader, "card_id": await card(client, film=True)}
        token = (await client.post(PLAY, json=candidate)).json()["confirmation"]
        stream = room.sessions.current("lounge")
        assert stream and token
        other = (
            await client.post(READERS, json=both(key) | {"ha_device_id": "unknown"})
        ).json()["id"]
        invalid = await client.post(PLAY, json=candidate | {"reader_id": other})
        assert invalid.json()["outcome"] == "unavailable"
        assert pipe.owners[key].current and previous.current()
        assert (
            await client.put(
                f"{READERS}/{reader}", json=both(key) | {"plex_profile_id": "702"}
            )
        ).status_code == 200
        assert not pipe.owners[key].current and not previous.current()
        assert room.registry.players[other_key] is study and study.current()
        assert pipe.dispatcher.lock(key) is lock
        assert (
            await client.put(f"{READERS}/{reader}", json=both(key))
        ).status_code == 200
        replay = await client.post(PLAY, json=candidate | {"confirmation": token})
        assert replay.json()["outcome"] == "unavailable"
        active = room.sessions.current("lounge")
        assert active and active.id == stream.id
        observed = await room.registry.players[key].snapshot()
        assert observed.session and not observed.session.card_id


async def test_active_reader_needs_fresh_ha_configuration_and_observation(
    tmp_path: Path,
) -> None:
    async with host_client(tmp_path) as (room, client):
        assert room.app
        key, reader, _ = await configure(client)
        registry = room.registry
        original = registry.writers["desk"]
        await room.peer.update({PRESENCE["desk"]: None})
        assert not original.methods
        assert not registry.permits(reader, key)
        await room.peer.update({PRESENCE["desk"]: "off"})
        writer = registry.writers["desk"]
        assert writer is not original and original.retired
        assert writer.methods == ("writer",) and registry.permits(reader, key)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=room.app), base_url=ORIGIN, headers=GUARD
        ) as direct:
            assert (
                await direct.patch(SETTINGS, json={"home_assistant_token": None})
            ).status_code == 200
        assert not writer.methods
        assert not registry.permits(reader, key)
        assert not (await registry.players[key].snapshot()).available


async def test_registry_rebuilds_from_committed_settings_on_restart(
    tmp_path: Path,
) -> None:
    async with host_client(tmp_path) as (room, client):
        key, reader, _ = await configure(client)
        writer, player = room.registry.writers["desk"], room.registry.players[key]
        await room.stop()
        assert writer.retired and not writer.methods and not player.current()
        await room.start()
        assert room.registry.enabled and room.registry.permits(reader, key)
        assert room.registry.writers["desk"] is not writer
        assert room.registry.players[key] is not player
        assert not writer.methods and not player.current()
