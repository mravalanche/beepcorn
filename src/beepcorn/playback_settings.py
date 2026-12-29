# SPDX-License-Identifier: AGPL-3.0-only

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy import JSON, Column, Engine, Integer, MetaData, Table, select
from sqlalchemy.dialects.sqlite import insert

from beepcorn.activity import ActivityDetails, ActivityEvent, record_activity
from beepcorn.playback_policy import PlaybackPolicy
from beepcorn.playback_session import EndPolicy
from beepcorn.scan_dispatcher import FilmRescan, SeriesRescan


class Preferences(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    policy: PlaybackPolicy = Field(default_factory=PlaybackPolicy)
    film_rescan: FilmRescan = "pause_resume"
    series_rescan: SeriesRescan = "pause_resume"
    confirmation_seconds: int = Field(default=5, strict=True, ge=1, le=300)
    end: EndPolicy = Field(default_factory=EndPolicy)
    feedback: StrictBool = True


settings = Table(
    "playback_settings",
    MetaData(),
    Column("id", Integer, primary_key=True),
    Column("preferences", JSON, nullable=False),
)
router = APIRouter(prefix="/api/v1/settings")


def load(engine: Engine) -> Preferences:
    with engine.connect() as db:
        data = db.scalar(select(settings.c.preferences))
    return Preferences.model_validate(data) if data is not None else Preferences()


@router.get("/playback")
async def read_playback(request: Request) -> Preferences:
    return request.app.state.playback.preferences


@router.put("/playback")
async def save_playback(request: Request, body: Preferences) -> Preferences:
    data = body.model_dump(mode="json")
    with request.app.state.database.begin() as db:
        db.execute(
            insert(settings)
            .values(id=1, preferences=data)
            .on_conflict_do_update(index_elements=["id"], set_={"preferences": data})
        )
        record_activity(
            db,
            ActivityEvent(
                kind="configuration_edit",
                outcome="success",
                details=ActivityDetails(operation="updated"),
            ),
        )
    request.app.state.playback.configure(body)
    return body
