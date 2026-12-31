# SPDX-License-Identifier: AGPL-3.0-only

import random
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import asynccontextmanager
from importlib.metadata import version
from pathlib import Path

from anyio import create_task_group
from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from httpx import AsyncBaseTransport
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from beepcorn import (
    activity,
    auth,
    card_artwork,
    cards,
    catalogue,
    home_assistant_settings,
    pairing,
    pairing_api,
    playback_api,
    playback_settings,
    plex_settings,
    print_pdf,
    print_queue,
    readers,
    settings,
)
from beepcorn.db import create_database_engine, get_data_dir, migrate_database
from beepcorn.distribution import mount_distribution
from beepcorn.ha_runtime import Household
from beepcorn.home_assistant import HomeAssistantClient
from beepcorn.plex import suppress_wire_debug
from beepcorn.plex_sign_in import PlexSignIn
from beepcorn.timing import Timing


def create_app(
    data_dir: Path | None = None,
    *,
    plex_transport: AsyncBaseTransport | None = None,
    ha_client: Callable[[settings.Settings], HomeAssistantClient] = HomeAssistantClient,
    catalogue_interval: int | None = None,
    pairing_ports: Mapping[str, pairing.ReaderPort] | None = None,
    playback_ports: Mapping[str, playback_api.PlayerPort] | None = None,
    observer: playback_api.PlaybackObserver | None = None,
    feedback: playback_api.Feedback | None = None,
    disabled_feedback: Callable[[str, playback_api.Cue], None] | None = None,
    reader_allowed: Callable[[str, str], bool] | None = None,
    timing: Timing | None = None,
    choose: Callable[[tuple[str, ...]], str] = random.choice,
) -> FastAPI:
    timers = timing or Timing()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.settings_overrides = settings.read_environment()
        app.state.plex_token_override = plex_settings.read_environment()
        app.state.plex_sign_in = PlexSignIn(timing.monotonic if timing else None)
        interval = (
            catalogue.read_sync_interval()
            if catalogue_interval is None
            else catalogue_interval
        )
        suppress_wire_debug()
        engine = create_database_engine(
            get_data_dir() if data_dir is None else data_dir
        )
        try:
            migrate_database(engine)
            app.state.database = engine
            household = (
                Household(app)
                if pairing_ports is None
                and playback_ports is None
                and ha_client is HomeAssistantClient
                else None
            )
            app.state.household = household
            app.state.pairing_ports = pairing_ports if pairing_ports is not None else {}
            app.state.pairing = pairing.Pairing(
                engine,
                app.state.pairing_ports,
                clock=timers.monotonic,
            )
            app.state.playback = playback_api.Pipeline(
                engine,
                app.state.pairing,
                household.players
                if household
                else (playback_ports if playback_ports is not None else {}),
                feedback,
                observer=observer,
                disabled_feedback=disabled_feedback,
                reader_allowed=reader_allowed,
                timing=timers,
                choose=choose,
            )
            refresher = catalogue.CatalogueRefresher(
                engine,
                app.state.plex_token_override,
                plex_transport,
                sleep_for=timing.sleep if timing else None,
            )
            app.state.catalogue_refresher = refresher
            async with create_task_group() as tasks:
                await tasks.start(activity.maintain_activity, engine)
                if household:
                    tasks.start_soon(household.run)
                if interval:
                    tasks.start_soon(refresher.maintain, interval)
                try:
                    yield
                finally:
                    tasks.cancel_scope.cancel()
        finally:
            engine.dispose()

    app = FastAPI(title="Beepcorn", version=version("beepcorn"), lifespan=lifespan)
    app.state.auth_controls = auth.AuthControls()
    app.state.plex_transport = plex_transport
    app.state.ha_client = ha_client
    app.include_router(auth.router)
    app.include_router(settings.router, dependencies=[Depends(auth.require_access)])
    app.include_router(
        home_assistant_settings.router, dependencies=[Depends(auth.require_access)]
    )
    app.include_router(
        plex_settings.router, dependencies=[Depends(auth.require_access)]
    )
    app.include_router(pairing_api.router, dependencies=[Depends(auth.require_access)])
    app.include_router(playback_api.router, dependencies=[Depends(auth.require_access)])
    app.include_router(
        playback_settings.router, dependencies=[Depends(auth.require_access)]
    )
    app.include_router(cards.router, dependencies=[Depends(auth.require_access)])
    app.include_router(print_pdf.router, dependencies=[Depends(auth.require_access)])
    app.include_router(print_queue.router, dependencies=[Depends(auth.require_access)])
    app.include_router(card_artwork.router, dependencies=[Depends(auth.require_access)])
    app.include_router(catalogue.router, dependencies=[Depends(auth.require_access)])
    app.include_router(readers.router, dependencies=[Depends(auth.require_access)])
    app.include_router(activity.router, dependencies=[Depends(auth.require_access)])
    mount_distribution(app)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.exception_handler(RequestValidationError)
    async def invalid_request(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        # Validation errors may include passwords and tokens from the request body.
        return JSONResponse(
            status_code=422,
            content={"detail": "Invalid request."},
            headers={"Cache-Control": "no-store"},
        )

    app.add_middleware(_PreventAPICaching)
    return app


class _PreventAPICaching:
    """Keep endpoints in the caller's task, including when waiting on a player."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not scope["path"].startswith("/api/v1/"):
            return await self.app(scope, receive, send)

        async def prevent(message: Message) -> None:
            if message["type"] == "http.response.start":
                if (
                    scope["method"] in {"PATCH", "POST", "PUT", "DELETE"}
                    and message["status"] < 300
                    and scope["path"].startswith(
                        (
                            "/api/v1/settings",
                            "/api/v1/readers",
                            "/api/v1/playback-destinations",
                        )
                    )
                    and (household := scope["app"].state.household)
                ):
                    household.reconfigure(
                        remap=scope["method"] == "PUT"
                        and scope["path"].startswith("/api/v1/playback-destinations/")
                    )
                MutableHeaders(scope=message)["Cache-Control"] = "no-store"
            await send(message)

        await self.app(scope, receive, prevent)


app = create_app()
