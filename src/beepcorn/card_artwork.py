# SPDX-License-Identifier: AGPL-3.0-only

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Annotated

from anyio import to_thread
from fastapi import APIRouter, HTTPException, Path, Request, Response
from pydantic import SecretStr
from sqlalchemy import select

from beepcorn import cards, plex, plex_settings
from beepcorn.artwork import ArtworkError, normalize_artwork

router = APIRouter(prefix="/api/v1/cards/{card_id}/plex-artwork")
PosterId = Annotated[str, Path(pattern=r"^[a-f0-9]{64}$")]


@dataclass(frozen=True)
class _ArtworkSource:
    token: SecretStr
    client_id: str
    selection: plex_settings.PlexSelection
    rating_key: str
    revision: int


def _read_source(request: Request, card_id: int) -> _ArtworkSource:
    with request.app.state.database.connect() as connection:
        row = connection.execute(
            select(cards.cards.c.server_id, cards.cards.c.media_key).where(
                cards.cards.c.id == card_id
            )
        ).one_or_none()
        if row is None:
            raise HTTPException(404, "Card not found.")
        stored = plex_settings.read_stored_settings(connection)
    selection = stored.selection
    token = request.app.state.plex_token_override or stored.token
    if selection is None or token is None or row.server_id != selection.server_id:
        raise HTTPException(409, "Configure the Plex server for this card.")
    return _ArtworkSource(
        token, stored.client_id, selection, row.media_key, stored.revision
    )


@contextmanager
def _upstream_errors() -> Iterator[None]:
    try:
        yield
    except plex.PlexPosterUnavailableError:
        raise HTTPException(404, "Plex artwork is no longer available.") from None
    except plex.PlexSelectionError:
        raise HTTPException(409, "Verify the saved Plex account and server.") from None
    except (plex.PlexProbeError, ArtworkError):
        raise HTTPException(502, "Could not load usable artwork from Plex.") from None


@router.get("")
async def list_options(
    card_id: cards.ResourceId, request: Request
) -> tuple[plex.PlexPoster, ...]:
    source = await to_thread.run_sync(_read_source, request, card_id)
    with cards.artwork_slot(), _upstream_errors():
        return await plex.fetch_posters(
            source.token.get_secret_value(),
            source.client_id,
            account_profile_id=source.selection.account_profile_id,
            server_id=source.selection.server_id,
            server_url=source.selection.server_url,
            rating_key=source.rating_key,
            transport=request.app.state.plex_transport,
        )


async def _fetch_image(
    request: Request, source: _ArtworkSource, poster_id: str
) -> bytes:
    content = await plex.fetch_poster(
        source.token.get_secret_value(),
        source.client_id,
        account_profile_id=source.selection.account_profile_id,
        server_id=source.selection.server_id,
        server_url=source.selection.server_url,
        rating_key=source.rating_key,
        poster_id=poster_id,
        transport=request.app.state.plex_transport,
    )
    return await to_thread.run_sync(normalize_artwork, content)


@router.get("/{poster_id}", response_class=Response)
async def preview_option(
    card_id: cards.ResourceId, poster_id: PosterId, request: Request
) -> Response:
    source = await to_thread.run_sync(_read_source, request, card_id)
    with cards.artwork_slot(), _upstream_errors():
        return cards.artwork_response(await _fetch_image(request, source, poster_id))


@router.post("/{poster_id}", status_code=201)
async def select_option(
    card_id: cards.ResourceId, poster_id: PosterId, request: Request
) -> cards.DesignRevision:
    source = await to_thread.run_sync(_read_source, request, card_id)
    with cards.artwork_slot(), _upstream_errors():
        image = await _fetch_image(request, source, poster_id)
        return await to_thread.run_sync(
            cards.save_artwork, request, card_id, image, source.revision
        )
