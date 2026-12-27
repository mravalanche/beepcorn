# SPDX-License-Identifier: AGPL-3.0-only
FROM node:22-bookworm-slim AS frontend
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

FROM python:3.12-slim-bookworm AS backend
WORKDIR /app
RUN pip install --no-cache-dir uv==0.13.7
COPY pyproject.toml uv.lock README.md LICENSE ./
COPY src src
RUN uv sync --locked --no-dev --no-editable --no-cache
COPY . /checkout
RUN tar --sort=name --owner=0 --group=0 --numeric-owner \
    -czf /beepcorn-source.tar.gz -C /checkout .

FROM python:3.12-slim-bookworm
LABEL org.opencontainers.image.title="Beepcorn" \
      org.opencontainers.image.licenses="AGPL-3.0-only"
WORKDIR /app
RUN mkdir /data && chown 10001:10001 /data && chmod 0700 /data
COPY --from=backend /app/.venv /app/.venv
COPY --from=backend /app/LICENSE /app/LICENSE
COPY --from=backend /beepcorn-source.tar.gz /app/beepcorn-source.tar.gz
COPY --from=frontend /build/frontend/dist /app/web
ENV PATH="/app/.venv/bin:$PATH" \
    BEEPCORN_DATA_DIR=/data \
    BEEPCORN_WEB_DIR=/app/web \
    BEEPCORN_SOURCE_ARCHIVE=/app/beepcorn-source.tar.gz \
    BEEPCORN_LICENSE_FILE=/app/LICENSE \
    UVICORN_PORT=8000
USER 10001:10001
EXPOSE 8000
CMD ["uvicorn", "beepcorn.app:app", "--host", "0.0.0.0"]
