# SPDX-License-Identifier: AGPL-3.0-only

import os
from typing import Annotated

from fastapi import APIRouter, HTTPException, Request
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    SecretStr,
    ValidationError,
    field_validator,
)
from sqlalchemy import Column, Connection, MetaData, String, Table, Text, delete, select
from sqlalchemy.dialects.sqlite import insert

from beepcorn.activity import ActivityDetails, ActivityEvent, record_activity

ENVIRONMENT_VARIABLES = {
    "home_assistant_url": "BEEPCORN_HA_URL",
    "home_assistant_token": "BEEPCORN_HA_TOKEN",
}

settings_table = Table(
    "settings",
    MetaData(),
    Column("name", String, primary_key=True),
    Column("value", Text, nullable=False),
)


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    home_assistant_url: HttpUrl | None = None
    home_assistant_token: Annotated[SecretStr, Field(min_length=1)] | None = None

    @field_validator("home_assistant_url")
    @classmethod
    def validate_base_url(cls, url: HttpUrl | None) -> HttpUrl | None:
        if url is not None and (
            url.username is not None
            or url.password is not None
            or url.query is not None
            or url.fragment is not None
        ):
            raise ValueError("Use a base URL without credentials, query or fragment.")
        return url


class SettingsView(BaseModel):
    home_assistant_url: HttpUrl | None
    home_assistant_token_configured: bool
    locked: dict[str, str]


def read_environment() -> Settings:
    values = {
        key: os.environ[name]
        for key, name in ENVIRONMENT_VARIABLES.items()
        if name in os.environ
    }
    try:
        return Settings.model_validate(values)
    except ValidationError as error:
        variables = sorted(
            ENVIRONMENT_VARIABLES[str(item["loc"][0])]
            for item in error.errors(include_input=False)
        )
        raise RuntimeError(f"Invalid setting in {', '.join(variables)}.") from None


def _locked_fields(overrides: Settings) -> dict[str, str]:
    return {
        key: name
        for key, name in ENVIRONMENT_VARIABLES.items()
        if key in overrides.model_fields_set
    }


def read_settings(connection: Connection, overrides: Settings) -> Settings:
    stored = {name: value for name, value in connection.execute(select(settings_table))}
    effective = stored | overrides.model_dump(exclude_unset=True)
    try:
        return Settings.model_validate(effective)
    except ValidationError:
        raise RuntimeError("Invalid setting in the database.") from None


def _settings_view(connection: Connection, overrides: Settings) -> SettingsView:
    effective = read_settings(connection, overrides)
    return SettingsView(
        home_assistant_url=effective.home_assistant_url,
        home_assistant_token_configured=effective.home_assistant_token is not None,
        locked=_locked_fields(overrides),
    )


router = APIRouter(prefix="/api/v1/settings")


@router.get("")
def get_settings(request: Request) -> SettingsView:
    with request.app.state.database.connect() as connection:
        return _settings_view(connection, request.app.state.settings_overrides)


@router.patch("")
def update_settings(update: Settings, request: Request) -> SettingsView:
    overrides = request.app.state.settings_overrides
    locked = _locked_fields(overrides)
    if update.model_fields_set & locked.keys():
        raise HTTPException(status_code=409, detail="A requested setting is locked.")

    values = {
        "home_assistant_url": (
            str(update.home_assistant_url)
            if update.home_assistant_url is not None
            else None
        ),
        "home_assistant_token": (
            update.home_assistant_token.get_secret_value()
            if update.home_assistant_token is not None
            else None
        ),
    }
    with request.app.state.database.begin() as connection:
        current = read_settings(connection, overrides)
        if (
            "home_assistant_url" in update.model_fields_set
            and update.home_assistant_url != current.home_assistant_url
            and current.home_assistant_token is not None
            and "home_assistant_token" not in update.model_fields_set
        ):
            raise HTTPException(
                409, "Replace or clear the token when changing the Home Assistant URL."
            )
        for name in sorted(update.model_fields_set):
            value = values[name]
            if value is None:
                connection.execute(
                    delete(settings_table).where(settings_table.c.name == name)
                )
            else:
                statement = insert(settings_table).values(name=name, value=value)
                connection.execute(
                    statement.on_conflict_do_update(
                        index_elements=[settings_table.c.name], set_={"value": value}
                    )
                )
        if update.model_fields_set:
            record_activity(
                connection,
                ActivityEvent(
                    kind="configuration_edit",
                    outcome="success",
                    details=ActivityDetails(operation="updated"),
                ),
            )
        return _settings_view(connection, overrides)
