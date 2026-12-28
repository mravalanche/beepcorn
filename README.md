# Beepcorn 🍿
*Tap. Watch. Enjoy.*

A self-hosted app for making physical film and TV cards and playing them on a TV with one tap. The backend supports local setup, login and persisted settings. Keep the reference boards local until reviewed for publication.

## Local development

Install [uv](https://docs.astral.sh/uv/) and Python 3.12 or newer, then run

```sh
uv run --locked pytest
```

The tests exercise the app and a temporary SQLite database without Plex, Home Assistant or devices.
Run lint and formatting checks with `uv run --locked ruff check` and
`uv run --locked ruff format --check`.

To run the service locally, use `uv run --locked uvicorn beepcorn.app:app`
and visit `http://127.0.0.1:8000/health`. The endpoint returns
`{"status":"ok"}` when the application can serve requests.

## Local database

Service startup applies the SQLite migrations. To run migrations separately,
use `uv run --locked python -m beepcorn.db`. The database defaults to
`./data/beepcorn.db` relative to the working directory.
Set `BEEPCORN_DATA_DIR` to an absolute path on writable local storage when the
database should persist independently of the checkout.

On POSIX keep the database file owner-only and give only the service account
or a trusted administrator write access to the data directory. Set an existing
database file to mode `0600` before use if it has broader permissions.
The file and its backups contain local settings, including any tokens supplied
through the settings API. Keep the directory and its backups private.

## First run API

Use HTTPS for setup, login and protected routes. Run Uvicorn with
`--ssl-certfile` and `--ssl-keyfile` for a local TLS certificate trusted by
your client, or terminate TLS at a trusted reverse proxy. At a proxy, preserve
the external Host and forward the HTTPS scheme. Restrict Uvicorn's forwarded
header trust to the proxy's address.

On the service host, use the same `BEEPCORN_DATA_DIR` as Uvicorn and generate
a short-lived setup secret.

```sh
uv run --locked python -m beepcorn.auth
```

The command prints a secret valid for 15 minutes. Rerunning the command before
setup replaces it. Keep the output private. POST and PATCH requests require
the header `X-Beepcorn-Request: 1`. Browser requests that supply an Origin
must use the service's own origin.

| Method and route | Request or result |
| --- | --- |
| `GET /api/v1/auth/status` | Returns setup mode and whether the request has a valid session. |
| `POST /api/v1/auth/setup` | Send `bootstrap_secret`, `mode` set to `password` or `disabled`, and a 15–256 character `password` in password mode. Setup can be completed once. |
| `POST /api/v1/auth/login` | Send `password` and retain the returned Secure session cookie. |
| `POST /api/v1/auth/logout` | Revokes the current session and clears its cookie. |
| `GET /api/v1/settings` | Returns effective Home Assistant settings, whether a token is configured, and environment locks. |
| `PATCH /api/v1/settings` | Send `home_assistant_url` or `home_assistant_token`. Omit fields to keep their value or send `null` to clear them. |

Password mode protects the settings routes with the session cookie. Disabled
mode deliberately grants access to clients that can reach the service. Use it
only on a network where every client is trusted.

Password sessions expire after 12 hours. Login allows five attempts per
client address per minute and clears the limit after a successful sign-in.
Clients behind the same address share a limit. Rate limits reset on restart
and use client addresses supplied by Uvicorn.

`BEEPCORN_HA_URL` and `BEEPCORN_HA_TOKEN` override the corresponding stored
settings at service startup. A PATCH touching an overridden field returns 409
and saves no changes. The API reports whether a token is configured and returns
the URL without credentials, query or fragment. Setup and settings persist
across restarts when the same data directory is used.

## Home Assistant WebSocket client

The Python client in `beepcorn.home_assistant` opens a read-only entity
subscription using the configured Home Assistant base URL and token. Consume
`HomeAssistantClient(settings).watch_states()` with `contextlib.aclosing` so
the socket closes when the consumer stops. The stream yields a full snapshot,
state changes and entity removals. Changes limited to attributes are skipped.
On a disconnect or stream error, discard the old snapshot. A successful
reconnect provides a replacement. A rejected token ends the stream with a
redacted error.

The client connects directly to the configured host and rejects redirects.
An HTTP base URL sends the token over an unencrypted WebSocket. An HTTPS base
URL uses an encrypted WebSocket with certificate verification. The adapter
runs only when a caller starts the stream.

Run the fake-server checks with `uv run --locked pytest tests/test_home_assistant.py`.
They use loopback sockets and a fixture token.

## Read-only Plex probe

The probe resolves a selected Plex Media Server, the profile associated with
the supplied token, and any Plex Home profile IDs the account can list. It
checks optional target visibility and reports how many active sessions the
server token can observe.

Provide `BEEPCORN_PLEX_TOKEN` through the process environment and reuse a
stable `BEEPCORN_PLEX_CLIENT_ID` for this installation. Supply the server's
machine identifier and an HTTPS connection origin advertised by Plex for
that server. The origin uses a trusted certificate and includes the port
when needed. The probe verifies the server identity before sending the
server access token.

```sh
uv run --locked python -m beepcorn.plex_probe \
  --server-url https://server.example.test:32400 \
  --server-id example-server \
  --profile-id 700 --target 42
```

Omit `--profile-id` and `--target` for discovery alone. A target is a
numeric Plex rating key. Visibility is `visible`, `not_visible`,
`profile_mismatch`, or `not_requested`. For a different profile, use that
profile's token. The probe makes no profile switch and cannot establish which
profile is selected on the TV.

The output has only identifiers, visibility and the active-session count.
A `null` home list or session count means the corresponding read was
unavailable. A count of zero means the read succeeded and found no active
sessions. Keep the probe's output local to the operator. The probe uses GET
requests and sends credentials in headers over HTTPS. See the
[Plex API reference](https://developer.plex.tv/pms/).

Run `uv run --locked pytest tests/test_plex_probe.py` for the mocked checks.

## Plex token onboarding API

Plex discovery and settings require the same protected HTTPS access and
request guard as the other settings routes.

In Settings, open **Plex setup** and choose **Guided sign-in**, **Use Plex
token**, or **Use configured token** when one is available. For guided
sign-in, finish authorization in the Plex tab before choosing **Check
sign-in**. Select a server, load its libraries, and choose which ones to
sync. **Save Plex settings** applies the selection.

| Method and route | Request or result |
| --- | --- |
| `GET /api/v1/settings/plex` | Returns whether a token is configured, environment locks and the saved selection. |
| `POST /api/v1/settings/plex/discover` | Send a token for preview or omit it to use effective settings. Returns profile IDs and available servers. Include both `server_id` and an advertised HTTPS `server_url` to list that server's film and series libraries. |
| `PUT /api/v1/settings/plex` | Send `server_id`, `server_url` and an ordered list of unique `library_ids`. Include a token to save it with the selection or omit it to reuse the effective token. The service verifies all selections before saving. |

`BEEPCORN_PLEX_TOKEN` overrides a saved token and locks the request's token
field. The original saved token becomes effective again when the override is
removed. The service keeps a client identifier in the data directory and
stores supplied tokens with the same file permissions as other settings.
The API never returns credentials. For restricted accounts, Plex Home
profiles can be unavailable even when shared libraries are accessible.

For guided sign-in, POST `/api/v1/settings/plex/sign-in` and open the
returned `authorization_url`. POST `/api/v1/settings/plex/sign-in/{id}/check`
to check the attempt. After authorization, pass `sign_in_id` to discovery
and save in place of a pasted token. DELETE the attempt URL to cancel.
The service holds one attempt in memory for up to five minutes and
persists the credential only when the library selection is saved.
An explicit refusal is reported as denial. A browser flow that never
returns an authorization remains pending until expiry.

## Catalogue API

POST `/api/v1/catalogue/sync` after choosing Plex libraries to refresh the
cached film and series metadata. The cache updates only after all selected
libraries have been read and their pagination validated. The refresh reports
the number of items seen.

The service schedules a refresh every hour by default and shares one refresh
lock with the manual endpoint. Set `BEEPCORN_CATALOGUE_SYNC_INTERVAL_SECONDS`
to change the interval or to `0` to disable scheduled refreshes.

GET `/api/v1/catalogue` searches the local cache and works while Plex is
unavailable. Use `q` for a case-insensitive title substring and `kind` or
`library_id` to filter. Use `limit` and the returned `next_offset` to page
through results. Set `include_missing=true` to show items absent from the
latest completed refresh. Search is scoped to the saved account, server and
library selection.

## Cards API

The protected `/api/v1/cards` collection accepts a `target` with a `kind`
of `film` or `series`, a `server_id`, a `media_key` and a title snapshot.
POST creates one card. POST to `/api/v1/cards/batch` with a `cards` array
creates up to 100 cards in one transaction. GET lists cards by ID with
`limit` and `offset`, or reads one at `/api/v1/cards/{card_id}`.
PATCH at the individual route replaces `playback_overrides`. Pass null or
an empty overrides object to inherit defaults. DELETE removes the card and
its design and print records.

Design history is available under `/api/v1/cards/{card_id}/design-revisions`.
POST there appends a revision specifying the `template` preset,
`template_version` and `crop` mode (`fill` or `fit`). Version 1 is
supported for `borderless`, `framed` and `branded`. The default is
`borderless` with `fill`. Each revision starts unprinted.
PUT `{"printed":true}` or `{"printed":false}` at
`/api/v1/cards/{card_id}/design-revisions/{revision}/print-state` records
that revision's print status. Media references and designs are assigned
locally. Plex discovery, artwork and pairing are covered by later milestones.

## Reader configuration API

Use GET to list and POST to create resources at the protected
`/api/v1/playback-destinations` and `/api/v1/readers` routes. PUT to a
resource's `/{id}` replaces its configuration. DELETE removes it. Each
destination has a name, `tv_entity_id`, `input_entity_id`, `input_source`
and unique `player_entity_id`. It can be shared by several readers and can
only be deleted once those readers have been unassigned.

A reader has a name, a unique `ha_device_id` and a role. A `programming`
reader has no playback fields. A `playback` or `both` reader requires
a saved `destination_id` and a `plex_profile_id` for the configured Plex
server. Readers that share a player can use different profiles. Home Assistant
entity IDs and Plex profile references are validated locally as configuration.
Plex profile access and physical device capabilities have separate checks.

The Settings screen can test the saved Home Assistant connection and suggest
discovered device and entity IDs. It reads references from Home Assistant only
when the operator requests a check. Manual entry remains available. The check
returns IDs and device names and omits raw entity states and credentials.

## Playback selection

`beepcorn.media_selector` selects one film or episode from progress for the
chosen Plex profile. The caller supplies episode order, policy defaults and
any saved card overrides. Films default to starting from the beginning.
Series resume unfinished progress first, then select the next unwatched
episode. When all episodes are watched, the policy can stop, pick the least
recently watched, or use a caller-supplied random chooser that excludes the
last played episode when another option exists.

The result gives a media key, an offset in milliseconds and, for episodes,
the total session budget including the selected episode. The default budget
is one episode. Selection has no side effects.

Use `beepcorn.scan_dispatcher.ScanDispatcher` to turn normalized reader
presence and removal events into playback intents. It serializes observation
and submission for each destination and ignores repeats while a tag is held.
Switching content requires lifting and retapping the candidate within the
confirmation window while the observed session remains the same. The observer
must advance its revision on material state changes. The submission callback
must make the next observation current before it returns. An intent alone
does not establish that playback started.

## Print sheet measurements

Use `beepcorn.sheet_geometry.layout_sheet(Size(58, 87), "A4")` to calculate
unscaled insert positions. It fits nine of these inserts on A4 and US Letter
with 5 mm margins and 2 mm gaps. A3, Legal and custom sizes are also supported.
Pass `unit="in"` to `Size` for imperial dimensions. Coordinates are measured
in millimetres from the top-left corner. The result reports paper orientation,
insert rotation and a zero count if the insert cannot fit. Measure the insert
separately from the pouch exterior.

## Activity API

GET `/api/v1/activity` lists recent activity, newest first. Filters include
kind, outcome, card, reader, destination, request and time range. Pass the
returned `next_before_id` as `before_id` to fetch an older page. Card, reader
and configuration edits produce events within the same transaction.
Event details use allowlisted fields and omit raw request data and tokens.

GET `/api/v1/activity/stream` emits named `activity` events and heartbeat
comments over server-sent events. Start after a known ID with `after_id`.
Automatic reconnects resume from `Last-Event-ID`. GET and PUT
`/api/v1/activity/retention` read and update the number of retained days
(30 by default). The service purges old events on startup, hourly, and
immediately after a retention change.

## Frontend development

Use Node 22 and npm. Run `npm ci` in `frontend/`, then `npm test` for
the UI tests, `npm run build` for the production build, or
`npm run build-storybook` for the component library. Use `npm run storybook`
to inspect the light and dark stories. The theme initially follows the system
preference, and an explicit choice is stored in the browser. DM Sans and
Fredoka are bundled locally with their licence notices.

CI runs the backend, frontend, Storybook screenshot comparisons and local
container smoke checks. After building Storybook, run the screenshot checks
in the matching browser environment from the repository root.

```sh
docker run --rm --shm-size=256m -v "$PWD/frontend:/work" -w /work \
  mcr.microsoft.com/playwright:v1.58.2-noble npm run test:visual
```

To check an already-built local container image, run
`bash scripts/smoke-image.sh beepcorn:ci`.

The manual **Release dry run** workflow takes an existing `vMAJOR.MINOR.PATCH`
tag whose version matches both package manifests. It builds offline-verifiable
OCI manifests for Linux amd64 and arm64 from that tag's Git archive and checks
the revision, version, licence and matching source in both images. The workflow
uses a read-only token and leaves the OCI archive on the runner.

## Run the container locally

`docker compose up --build` starts the service on loopback port 8000.
Set `BEEPCORN_PORT` to choose another host port. Compose keeps the database in
the named `beepcorn-data` volume mounted at `/data`. Back up that volume
before upgrading. Startup applies database migrations.

For setup and sign-in, place the service behind HTTPS and configure trusted
forwarding as described above. Generate the short-lived setup secret with
`docker compose exec beepcorn python -m beepcorn.auth`. The image runs as an
unprivileged user. It serves the exact build-context source at `/source`,
the Beepcorn licence at `/license` and bundled frontend notices under
`/notices/`.

## Start here

Give Codex this prompt in a fresh session.

> Read AGENTS.md and PROGRESS.md. Take the next ready milestone from MILESTONES.md. Read the relevant requirements and design notes. Complete just that slice, run its checks and update PROGRESS.md. If hardware is unavailable, write a reproducible check and mark it pending. Never claim hardware results from mocks. Finish with evidence, remaining risks and the exact next prompt.

- [Product decisions](SPEC.md)
- [Technical design and device checks](ARCHITECTURE.md)
- [Visual rules](design/DESIGN.md) and [starter tokens](design/tokens.json)
- The approved light and dark reference boards are kept locally in `design/`.
- [Build sequence](MILESTONES.md) and [handover](PROGRESS.md)

Release target is a documented, public, versioned GHCR image for linux/amd64 and linux/arm64. See [release checks](LICENSING.md). No live credentials, household names or real library data belong in this repository.

## Licence

Beepcorn software is licensed under the [GNU Affero General Public License, version 3 only](LICENSE) (`AGPL-3.0-only`). It comes without warranty to the extent permitted by law. Contributions to the software use the same terms. See [LICENSING.md](LICENSING.md) for distribution and asset guidance.
