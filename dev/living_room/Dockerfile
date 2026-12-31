# SPDX-License-Identifier: AGPL-3.0-only
ARG APP_IMAGE=beepcorn-room:local
FROM node:22-bookworm-slim AS dashboard
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY design/tokens.json /build/design/tokens.json
COPY frontend/tsconfig.json ./
COPY frontend/src src
COPY frontend/public/assets/fixture-posters.webp public/assets/fixture-posters.webp
COPY frontend/room room
RUN npm run build:room

FROM caddy:2.11.9-alpine@sha256:003a97808e781aa9f7e75cc2f43d34d461099031faf5e20faefb9f61126836f0 AS proxy
FROM python:3.12-slim-bookworm AS gateway
COPY --from=proxy /usr/bin/caddy /usr/bin/caddy
COPY dev/living_room/Caddyfile /etc/caddy/Caddyfile
RUN install -d -m 0700 -o 10001 -g 10001 /data /run/gateway
ENV XDG_CONFIG_HOME=/tmp XDG_DATA_HOME=/data
USER 10001:10001
CMD ["caddy", "run", "--config", "/etc/caddy/Caddyfile"]

FROM ${APP_IMAGE} AS room
USER 0
RUN install -d -m 0700 -o 10001 -g 10001 /run/gateway /run/room-admin
COPY --from=dashboard /build/frontend/dist-room /app/dashboard
COPY dev/living_room /app/dev/living_room
USER 10001:10001
CMD ["python", "-m", "dev.living_room.runtime"]

FROM python:3.12-slim-bookworm AS test-dependencies
WORKDIR /build
RUN pip install --no-cache-dir uv==0.13.7
COPY pyproject.toml uv.lock ./
RUN uv export --quiet --locked --only-group dev --no-emit-project -o tests.txt \
    && uv pip install --no-cache --no-build --no-deps --require-hashes --target /tools -r tests.txt

FROM room AS resilience
COPY --from=test-dependencies /tools /app/tools
COPY tests tests
COPY frontend/public/assets/fixture-posters.webp frontend/public/assets/fixture-posters.webp
ENV PYTHONPATH=/app/packages:/app/tools
