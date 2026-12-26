# SPDX-License-Identifier: AGPL-3.0-only

from fastapi import FastAPI

app = FastAPI(title="Beepcorn")


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
