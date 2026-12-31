# SPDX-License-Identifier: AGPL-3.0-only

from typing import Literal

from anyio import to_thread
from fastapi import APIRouter, HTTPException, Request

from beepcorn.ha_runtime import Readiness
from beepcorn.home_assistant import (
    HomeAssistantAuthenticationError,
    HomeAssistantClient,
    HomeAssistantDiscovery,
    HomeAssistantError,
)
from beepcorn.settings import Settings, read_settings

router = APIRouter(prefix="/api/v1/settings/home-assistant")


class ConnectionCheck(HomeAssistantDiscovery):
    status: Literal["connected"] = "connected"


def _effective_settings(request: Request) -> Settings:
    with request.app.state.database.connect() as connection:
        return read_settings(connection, request.app.state.settings_overrides)


@router.post("/check")
async def check_connection(request: Request) -> ConnectionCheck:
    settings = await to_thread.run_sync(_effective_settings, request)
    if settings.home_assistant_url is None or settings.home_assistant_token is None:
        raise HTTPException(
            status_code=409, detail="Save a Home Assistant URL and token first."
        )
    try:
        client: HomeAssistantClient = request.app.state.ha_client(settings)
        discovery = await client.discover()
    except HomeAssistantAuthenticationError:
        raise HTTPException(
            status_code=502, detail="Home Assistant rejected the token."
        ) from None
    except HomeAssistantError:
        raise HTTPException(
            status_code=502, detail="Home Assistant connection failed."
        ) from None
    except TimeoutError:
        raise HTTPException(
            status_code=504, detail="Home Assistant connection timed out."
        ) from None
    return ConnectionCheck(devices=discovery.devices, entity_ids=discovery.entity_ids)


@router.get("/readiness")
async def readiness(request: Request) -> Readiness:
    household = request.app.state.household
    if household is None:
        return Readiness(connected=False, destinations={}, readers={})
    return household.readiness()
