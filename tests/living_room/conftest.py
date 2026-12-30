# SPDX-License-Identifier: AGPL-3.0-only

import pytest


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def playback_only(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the independent hourly catalogue timer out of playback timer counts."""
    monkeypatch.setenv("BEEPCORN_CATALOGUE_SYNC_INTERVAL_SECONDS", "0")
