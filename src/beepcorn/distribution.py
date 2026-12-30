# SPDX-License-Identifier: AGPL-3.0-only

import os
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

SPA_ROUTES = (
    "/",
    "/cards",
    "/cards/{card_id:int}/design",
    "/library",
    "/print",
    "/pair",
    "/activity",
    "/settings",
    "/sign-in",
)


def mount_distribution(app: FastAPI) -> None:
    """Expose only configured build artifacts at fixed public paths."""
    web_directory = os.environ.get("BEEPCORN_WEB_DIR")
    if web_directory:
        web_root = Path(web_directory).resolve()
        index = web_root / "index.html"
        if not index.is_file():
            raise RuntimeError("The configured web directory has no built index.html.")
        for name in ("assets", "notices"):
            directory = web_root / name
            if directory.is_dir():
                app.mount(f"/{name}", StaticFiles(directory=directory), name=name)

        async def index_page() -> FileResponse:
            return FileResponse(index, headers={"Cache-Control": "no-cache"})

        for route in SPA_ROUTES:
            app.add_api_route(route, index_page, include_in_schema=False)

        @app.get("/favicon.ico", include_in_schema=False)
        async def favicon() -> FileResponse:
            icon = web_root / "favicon.ico"
            if not icon.is_file():
                raise HTTPException(status_code=404, detail="Favicon unavailable.")
            return FileResponse(icon, media_type="image/vnd.microsoft.icon")

    archive = os.environ.get("BEEPCORN_SOURCE_ARCHIVE")
    if archive:
        archive_file = Path(archive).resolve(strict=True)
        if not archive_file.is_file():
            raise RuntimeError("The configured source archive must be a file.")

        @app.get("/source", include_in_schema=False)
        async def source_code() -> FileResponse:
            if not archive_file.is_file():
                raise HTTPException(
                    status_code=404, detail="Source archive unavailable."
                )
            return FileResponse(
                archive_file,
                media_type="application/gzip",
                filename="beepcorn-source.tar.gz",
            )

    license_location = os.environ.get("BEEPCORN_LICENSE_FILE")
    if license_location:
        license_file = Path(license_location).resolve(strict=True)
        if not license_file.is_file():
            raise RuntimeError("The configured licence must be a file.")

        @app.get("/license", include_in_schema=False)
        async def software_license() -> FileResponse:
            return FileResponse(license_file, media_type="text/plain")
