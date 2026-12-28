# SPDX-License-Identifier: AGPL-3.0-only

import pytest


@pytest.fixture(autouse=True)
def clear_settings_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("BEEPCORN_HA_URL", raising=False)
    monkeypatch.delenv("BEEPCORN_HA_TOKEN", raising=False)
    monkeypatch.delenv("BEEPCORN_PLEX_TOKEN", raising=False)
