# SPDX-License-Identifier: AGPL-3.0-only
# x-release-please-start-version
ARG BEEPCORN_VERSION="0.1.0"
# x-release-please-end
FROM --platform=$BUILDPLATFORM node:22-bookworm-slim AS frontend
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY design/tokens.json /build/design/tokens.json
COPY frontend/index.html frontend/tsconfig.json frontend/vite.config.ts ./
COPY frontend/.storybook .storybook
COPY frontend/src src
COPY frontend/public public
RUN npm run build \
    && cp node_modules/react/LICENSE dist/notices/React.txt \
    && cp node_modules/react-dom/LICENSE dist/notices/ReactDOM.txt \
    && cp node_modules/scheduler/LICENSE dist/notices/Scheduler.txt \
    && cp node_modules/tailwindcss/LICENSE dist/notices/TailwindCSS.txt

FROM --platform=$BUILDPLATFORM python:3.12-slim-bookworm AS backend
ARG TARGETARCH
WORKDIR /build
RUN pip install --no-cache-dir uv==0.13.7
COPY pyproject.toml uv.lock README.md LICENSE ./
COPY src src
RUN case "$TARGETARCH" in \
      amd64) wheel_platform=x86_64-manylinux_2_36 ;; \
      arm64) wheel_platform=aarch64-manylinux_2_36 ;; \
      *) printf 'Unsupported architecture: %s\n' "$TARGETARCH" >&2; exit 1 ;; \
    esac \
    && uv export --quiet --locked --no-dev --no-emit-project --output-file /build/requirements.txt \
    && uv pip install --no-cache --no-build --no-deps --require-hashes --python-version 3.12 \
      --python-platform "$wheel_platform" --target /packages -r /build/requirements.txt \
    && uv build --wheel --no-sources --out-dir /wheels \
    && uv pip install --no-cache --no-deps --target /packages /wheels/*.whl \
    && install -d -m 0700 /empty-data

FROM --platform=$BUILDPLATFORM python:3.12-slim-bookworm AS source
ARG BEEPCORN_REVISION=""
ARG BEEPCORN_VERSION
ARG BEEPCORN_SOURCE_URL=""
ARG BEEPCORN_SOURCE_ARCHIVE_URL=""
COPY . /checkout
RUN <<'SH'
set -eu
python - <<'PY'
import json
import os
from pathlib import Path

fields = ("REVISION", "VERSION", "SOURCE_URL", "SOURCE_ARCHIVE_URL")
manifest = {field.lower(): os.environ["BEEPCORN_" + field] for field in fields}
manifest["license"] = "AGPL-3.0-only"
Path("/checkout/source-build.json").write_text(json.dumps(manifest, sort_keys=True) + "\n")
PY
tar --sort=name --mtime=@0 --owner=0 --group=0 --numeric-owner \
  -cf /beepcorn-source.tar -C /checkout .
gzip -n /beepcorn-source.tar
SH

FROM python:3.12-slim-bookworm
ARG BEEPCORN_REVISION=""
ARG BEEPCORN_VERSION
ARG BEEPCORN_SOURCE_URL=""
ARG BEEPCORN_SOURCE_ARCHIVE_URL=""
LABEL org.opencontainers.image.title="Beepcorn" \
      org.opencontainers.image.description="Download corresponding source without signing in at /source on this instance or from the matching GitHub release." \
      org.opencontainers.image.licenses="AGPL-3.0-only" \
      org.opencontainers.image.revision="$BEEPCORN_REVISION" \
      org.opencontainers.image.version="$BEEPCORN_VERSION" \
      org.opencontainers.image.source="$BEEPCORN_SOURCE_URL" \
      io.beepcorn.source.archive="$BEEPCORN_SOURCE_ARCHIVE_URL"
WORKDIR /app
COPY --from=backend --chown=10001:10001 --chmod=0700 /empty-data/ /data/
COPY --from=backend /packages /app/packages
COPY --from=backend --chmod=0644 /build/LICENSE /app/LICENSE
COPY --from=source /beepcorn-source.tar.gz /app/beepcorn-source.tar.gz
COPY --from=frontend /build/frontend/dist /app/web
ENV PYTHONPATH=/app/packages \
    PYTHONDONTWRITEBYTECODE=1 \
    BEEPCORN_DATA_DIR=/data \
    BEEPCORN_WEB_DIR=/app/web \
    BEEPCORN_SOURCE_ARCHIVE=/app/beepcorn-source.tar.gz \
    BEEPCORN_LICENSE_FILE=/app/LICENSE \
    UVICORN_PORT=8000
USER 10001:10001
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "beepcorn.app:app", "--host", "0.0.0.0"]
