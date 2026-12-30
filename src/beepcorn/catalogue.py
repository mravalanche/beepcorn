# SPDX-License-Identifier: AGPL-3.0-only

import logging
import os
from asyncio import Lock
from collections.abc import Awaitable, Callable
from dataclasses import asdict
from typing import Annotated, Literal

from anyio import sleep, to_thread
from fastapi import APIRouter, HTTPException, Query, Request
from httpx import AsyncBaseTransport
from pydantic import BaseModel, SecretStr
from sqlalchemy import (
    Boolean,
    Column,
    Engine,
    Integer,
    MetaData,
    String,
    Table,
    select,
    update,
)
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.exc import SQLAlchemyError

from beepcorn import plex, plex_settings

catalogue_items = Table(
    "catalogue_items",
    MetaData(),
    Column("server_id", String, primary_key=True),
    Column("account_profile_id", String, primary_key=True),
    Column("rating_key", String, primary_key=True),
    Column("library_id", String, nullable=False),
    Column("title", String, nullable=False),
    Column("search_title", String, nullable=False),
    Column("kind", String, nullable=False),
    Column("year", Integer),
    Column("guid", String),
    Column("missing", Boolean, nullable=False),
)

MediaKind = Literal["film", "series"]
router = APIRouter(prefix="/api/v1/catalogue")
_LOGGER = logging.getLogger(__name__)
_INTERVAL_VARIABLE = "BEEPCORN_CATALOGUE_SYNC_INTERVAL_SECONDS"


def read_sync_interval() -> int:
    try:
        interval = int(os.environ.get(_INTERVAL_VARIABLE, "3600"))
    except ValueError:
        interval = -1
    if not 0 <= interval <= 2**31 - 1:
        raise RuntimeError(f"Invalid setting in {_INTERVAL_VARIABLE}.")
    return interval


class CatalogueItemView(BaseModel):
    server_id: str
    rating_key: str
    library_id: str
    title: str
    kind: MediaKind
    year: int | None
    guid: str | None
    missing: bool


class CataloguePage(BaseModel):
    items: list[CatalogueItemView]
    next_offset: int | None


class CatalogueSyncResult(BaseModel):
    items_seen: int


def _scope(selection: plex_settings.PlexSelection):
    return (
        catalogue_items.c.server_id == selection.server_id,
        catalogue_items.c.account_profile_id == selection.account_profile_id,
        catalogue_items.c.library_id.in_(selection.library_ids),
    )


def _save_snapshot(
    engine: Engine,
    selection: plex_settings.PlexSelection,
    revision: int,
    items: tuple[plex.CatalogueItem, ...],
) -> None:
    with engine.begin() as connection:
        # Obtain the write lock while comparing the configuration used for the fetch.
        settings = plex_settings.plex_settings
        matched = connection.execute(
            update(settings)
            .where(settings.c.id == 1, settings.c.revision == revision)
            .values(revision=revision)
        )
        if matched.rowcount != 1:
            raise HTTPException(409, "Plex settings changed. Retry the refresh.")
        connection.execute(
            update(catalogue_items).where(*_scope(selection)).values(missing=True)
        )
        if items:
            statement = insert(catalogue_items)
            changeable = (
                "library_id",
                "title",
                "search_title",
                "kind",
                "year",
                "guid",
                "missing",
            )
            connection.execute(
                statement.on_conflict_do_update(
                    index_elements=["server_id", "account_profile_id", "rating_key"],
                    set_={key: statement.excluded[key] for key in changeable},
                ),
                [
                    {
                        **asdict(item),
                        "server_id": selection.server_id,
                        "account_profile_id": selection.account_profile_id,
                        "search_title": item.title.casefold(),
                        "missing": False,
                    }
                    for item in items
                ],
            )


@router.get("")
def search_catalogue(
    request: Request,
    q: Annotated[str, Query(max_length=200)] = "",
    kind: MediaKind | None = None,
    library_id: plex_settings.LibraryId | None = None,
    include_missing: bool = False,
    offset: Annotated[int, Query(ge=0, le=2**31 - 1)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 40,
) -> CataloguePage:
    with request.app.state.database.connect() as connection:
        selection = plex_settings.read_stored_settings(connection).selection
        if selection is None:
            return CataloguePage(items=[], next_offset=None)
        statement = select(catalogue_items).where(*_scope(selection))
        if q.strip():
            statement = statement.where(
                catalogue_items.c.search_title.contains(
                    q.strip().casefold(), autoescape=True
                )
            )
        if kind is not None:
            statement = statement.where(catalogue_items.c.kind == kind)
        if library_id is not None:
            statement = statement.where(catalogue_items.c.library_id == library_id)
        if not include_missing:
            statement = statement.where(catalogue_items.c.missing.is_(False))
        rows = (
            connection.execute(
                statement.order_by(
                    catalogue_items.c.search_title, catalogue_items.c.rating_key
                )
                .offset(offset)
                .limit(limit + 1)
            )
            .mappings()
            .all()
        )
    return CataloguePage(
        items=[CatalogueItemView.model_validate(row) for row in rows[:limit]],
        next_offset=offset + limit if len(rows) > limit else None,
    )


@router.post("/sync")
async def sync_catalogue(request: Request) -> CatalogueSyncResult:
    refresher: CatalogueRefresher = request.app.state.catalogue_refresher
    result = await refresher.refresh()
    if result is None:
        raise HTTPException(
            409, "Choose Plex libraries before refreshing the catalogue."
        )
    return result


class CatalogueRefresher:
    def __init__(
        self,
        engine: Engine,
        token_override: SecretStr | None,
        transport: AsyncBaseTransport | None,
        *,
        sleep_for: Callable[[float], Awaitable[None]] | None = None,
    ) -> None:
        self._sleep = sleep_for or sleep
        self.engine = engine
        self.token_override = token_override
        self.transport = transport
        self.lock = Lock()

    def _settings(self) -> plex_settings.StoredPlexSettings:
        with self.engine.connect() as connection:
            return plex_settings.read_stored_settings(connection)

    async def refresh(self) -> CatalogueSyncResult | None:
        if self.lock.locked():
            raise HTTPException(409, "A catalogue refresh is already running.")
        async with self.lock:
            return await self._refresh()

    async def _refresh(self) -> CatalogueSyncResult | None:
        stored = await to_thread.run_sync(self._settings)
        selection = stored.selection
        token = self.token_override or stored.token
        if selection is None or token is None:
            return None
        try:
            items = await plex.fetch_catalogue(
                token.get_secret_value(),
                stored.client_id,
                account_profile_id=selection.account_profile_id,
                server_id=selection.server_id,
                server_url=selection.server_url,
                library_ids=tuple(selection.library_ids),
                transport=self.transport,
            )
        except plex.PlexSelectionError:
            raise HTTPException(
                409, "Verify the Plex account and selected libraries."
            ) from None
        except plex.PlexProbeError:
            raise HTTPException(502, "Plex catalogue refresh failed.") from None
        await to_thread.run_sync(
            _save_snapshot, self.engine, selection, stored.revision, items
        )
        return CatalogueSyncResult(items_seen=len(items))

    async def maintain(self, interval: int) -> None:
        while True:
            await self._sleep(interval)
            try:
                await self.refresh()
            except HTTPException as error:
                if error.status_code != 409:
                    _LOGGER.warning("Scheduled Plex catalogue refresh failed.")
            except SQLAlchemyError:
                _LOGGER.warning(
                    "Scheduled Plex catalogue refresh could not use the cache."
                )
