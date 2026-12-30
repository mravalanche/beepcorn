# SPDX-License-Identifier: AGPL-3.0-only

import pytest


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"
