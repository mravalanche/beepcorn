# HTTP API

The API is served by your Beepcorn instance. Open `/docs` for the interactive
schema or `/openapi.json` for the machine-readable contract. A source-only
backend can also serve these paths. Use HTTPS for authenticated requests.

## Authentication and request headers

Generate the one-time setup secret on the service host as described under
[claim the instance](install.md#claim-the-instance). When calling protected
routes in password mode, keep the Secure session cookie returned by login.
Sessions last 12 hours. Beepcorn limits password retries to five per client
address per minute and resets the counter on successful login or service
restart. Clients sharing an address share the limit.

Each protected write requires `X-Beepcorn-Request: 1`. Browser requests
that supply an Origin must match the service origin. Send JSON bodies with
`Content-Type: application/json`. Logout revokes the session. In
password-disabled mode, network access to the HTTPS service grants access
to protected routes.

| Method and route | Request or result |
| --- | --- |
| `GET /api/v1/auth/status` | Returns setup mode and whether the request has a valid session. |
| `POST /api/v1/auth/setup` | Send `bootstrap_secret`, `mode` set to `password` or `disabled`, and a 15–256 character `password` in password mode. Setup can be completed once. |
| `POST /api/v1/auth/login` | Send `password` and retain the returned Secure session cookie. |
| `POST /api/v1/auth/logout` | Revokes the current session and clears its cookie. |

## Home Assistant settings

| Method and route | Request or result |
| --- | --- |
| `GET /api/v1/settings` | Returns effective Home Assistant settings, whether a token is configured, and environment locks. |
| `PATCH /api/v1/settings` | Send `home_assistant_url` or `home_assistant_token`. Omit fields to keep their value or send `null` to clear them. |

When changing the URL, explicitly replace or clear any configured token in the same request. Environment overrides lock matching fields. A PATCH touching a locked field
returns 409 without saving any of the update. See [configuration](install.md#configuration).

## Plex onboarding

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
to check the attempt. After authorisation, pass `sign_in_id` to discovery
and save in place of a pasted token. DELETE the attempt URL to cancel.
The service holds one attempt in memory for up to five minutes and
persists the credential only when the library selection is saved.
An explicit refusal is reported as denial. A browser flow that never
returns an authorisation remains pending until expiry.

## Catalogue

POST `/api/v1/catalogue/sync` after choosing Plex libraries to refresh the
cached film and series metadata. The cache updates only after all selected
libraries have been read and their pagination validated. The refresh reports
the number of items seen.

Scheduled and manual refreshes share a lock. A request during an active
refresh returns 409. See [configuration](install.md#configuration) for
the refresh interval.

GET `/api/v1/catalogue` searches the local cache and works while Plex is
unavailable. Use `q` for a case-insensitive title substring and `kind` or
`library_id` to filter. Use `limit` and the returned `next_offset` to page
through results. Set `include_missing=true` to show items absent from the
latest completed refresh. Search is scoped to the saved account, server and
library selection.

## Cards

The protected `/api/v1/cards` collection accepts a `target` with a `kind`
of `film` or `series`, a `server_id`, a `media_key` and a title snapshot.
POST creates one card. POST to `/api/v1/cards/batch` with a `cards` array
creates up to 100 cards in one transaction. A card title snapshot can contain
up to 1,024 characters. GET lists cards by ID with `limit` and `offset`, or
reads one at `/api/v1/cards/{card_id}`. List filters apply before pagination.
Use `q` for a case-insensitive title substring, `kind` for film or series, and
`printed=true` or `printed=false` to filter the current design's print state.
Use `paired=true` or `paired=false` to filter by whether the card has at
least one verified tag. The `paired` field is independent of design revisions.
PATCH at the individual route replaces `playback_overrides`. Pass null or
an empty overrides object to inherit defaults. DELETE removes the card and
its design, print and tag binding records.

Design history is available under `/api/v1/cards/{card_id}/design-revisions`.
POST there appends a revision specifying the `template` preset,
`template_version` and `crop` mode (`fill` or `fit`). Version 1 is
supported for `borderless`, `framed` and `branded`. Choose `fredoka` or
`dm-sans` for the title `font`. The defaults are `borderless`, `fill` and
`fredoka`. Designs saved before the font setting use Fredoka. Each revision starts unprinted.
PUT `{"printed":true}` or `{"printed":false}` at
`/api/v1/cards/{card_id}/design-revisions/{revision}/print-state` records
that revision's print status.

POST raw image bytes to `/api/v1/cards/{card_id}/artwork` to save an
uploaded still image with the current design settings as a new revision.
The upload accepts PNG, JPEG and WebP, up to 8 MiB, 4,096 pixels per side
and 12 megapixels. Beepcorn removes source metadata and saves an
orientation-corrected PNG, also capped at 8 MiB. The new revision starts
unprinted. An edit to the layout carries its current artwork forward.

GET `/api/v1/cards/{card_id}/design-revisions/{revision}/artwork` returns
the PNG stored for that revision or 404 if it has no saved artwork.
The image remains available offline. Card and revision responses include
`has_artwork` so clients can check for a saved PNG before loading it.

For Plex artwork, GET `/api/v1/cards/{card_id}/plex-artwork` to list the
server's available poster choices. Each choice includes an opaque `id`
and a `selected` flag for the active Plex poster. GET the same route with
`/{id}` appended to preview it. POST that option URL to freeze the image
in a new unprinted design revision. Only eligible image paths on the
saved Plex server are offered. A choice removed from Plex returns 404.
Previews need Plex access and do not store the image.

## Print sheets

POST to `/api/v1/print/pdf` with one to 100 saved revisions in print order.
Repeat a reference for multiple copies. The response is a PDF attachment.
Export reads local artwork and leaves the print status unchanged.

```json
{
  "cards": [{"card_id": 1, "revision": 2}],
  "sheet": {
    "paper": "A4", "orientation": "auto",
    "insert_width_mm": 58, "insert_height_mm": 87,
    "margin_mm": 5, "gap_mm": 2,
    "allow_rotation": true, "cut_marks": true,
    "offset_x_mm": 0, "offset_y_mm": 0
  }
}
```

The example shows the defaults for the optional `sheet`. Paper can also be
`A3`, `Letter`, `Legal` or an object with `width_mm` and `height_mm`.
Use `portrait` or `landscape` to force orientation. Positive offsets move
inserts right and down. Offsets are limited to ±50 mm. An impossible fit
or clipped insert returns 422. Missing revisions return 404. A batch over
48 MiB of stored artwork returns 413. A concurrent PDF request returns 429.

POST the sheet object alone to `/api/v1/print/calibration` for two 100 mm
rulers on the selected paper. Each paper dimension must be at least 120 mm.
The rulers meet 10 mm from the left and 15 mm from the top, independently
of card offsets. Check that the viewer prints at actual size.

POST the same body as a PDF export to `/api/v1/print/preview` for the
paper dimensions, capacity (`count`), rotation, occupied first-sheet slots
and cut marks per slot. Coordinates are in millimetres from the top left.
Reuse the slots on subsequent pages. Preview calculates geometry only.

GET `/api/v1/print/queue` for the shared queue. PUT replaces it atomically
using the PDF body with a required `sheet` and an additional `unit` value of
`mm` or `in`. The unit controls display. Measurements always use millimetres.
An empty `cards` array clears the queue. Both responses include an ordered
`items` array with title, kind, design, artwork availability and print state.
Deleting a card removes its queued copies.

POST `cards` and a boolean `printed` to `/api/v1/print/printed` to update
one to 100 references in a single transaction. The server returns 204 on
success. A missing revision returns 404 and leaves all statuses unchanged.

## Pairing sessions

GET `/api/v1/pairing/readers` lists programming and dual-role readers with
their saved `id`, `name` and available `methods`. Methods require an active HA event subscription and positive presence capability. A scan-only device reports an empty list.

- POST `/api/v1/pairing/sessions` with a saved `reader_id`, an ordered
  `card_ids` array of one to 100 distinct card IDs and an advertised
  `method` (`writer` or `phone`). Success returns 201 and the session.
  A missing reader or card returns 404. An unavailable method, busy
  reader, held tag or reserved card returns 409.
- GET `/api/v1/pairing/sessions/{id}` for the latest `version`, `status`
  and number of `completed` cards. Start at `present`. A known tag needs
  `confirm` and shows `replace_title`. Only the `phone` step exposes a
  `tag_url`. A writer waits in `verify`. After readback, `remove` waits
  for a lift before the next card. The final successful step is `complete`.
- POST to that session URL with `/confirm`, `/retry` or `/cancel` appended.
  Send the current version, for example `{"version":2}`. Retry a `mismatch`
  after lifting the tag. On 409, fetch the current session before acting.
  The browser cannot submit tag IDs, reader events or verification results.
- Each session reserves its reader and cards. The five-minute timeout
  restarts after each verified card. Polling does not extend it. States
  `cancelled`, `expired`, `disconnected` and `failed` end the session.
  A restart discards sessions. If a session returns 404, check the saved
  cards before starting another batch. Earlier verified bindings persist.

## Reader and destination configuration

Use GET to list and POST to create resources at the protected
`/api/v1/playback-destinations` and `/api/v1/readers` routes. PUT to a
resource's `/{id}` replaces its configuration. DELETE removes it. Each
destination has a name, `tv_entity_id`, `input_entity_id`, `input_source`
and unique Android TV `player_entity_id`. Nullable fields are `remote_entity_id`
(remote on the same device), `plex_entity_id` (separate Plex media player)
and `scan_entity_id` (Plex discovery button). A missing client blocks playback.
PUT authorises rediscovery of the registry identities. A destination can be shared by several readers and can
only be deleted once those readers have been unassigned.

A reader has a name, a unique `ha_device_id` and a role. Set `apollo_verified` only after physical testing. It defaults to false. A `programming`
reader has no playback fields. A `playback` or `both` reader requires
a saved `destination_id` and a `plex_profile_id` for the configured Plex
server. Readers can save different profiles, but the live driver requires the authenticated account. Home Assistant
entity IDs and Plex profile references are validated locally as configuration.
Plex profile access and physical device capabilities have separate checks.

POST `/api/v1/settings/home-assistant/check` uses effective saved settings
to discover device names and IDs and entity IDs. The response omits raw
entity states and credentials. See [device settings](using-beepcorn.md#connect-home-assistant).

GET `/api/v1/settings/home-assistant/readiness` returns `connected` and two
objects, `destinations` and `readers`, keyed by saved UUID. Each value is a
list of safe diagnostic messages. An empty list means the local checks passed.
This route never sends a command or authorises playback.

## Playback

GET and PUT `/api/v1/settings/playback` read and replace the global
[playback preferences](using-beepcorn.md#set-playback-preferences).
Omitted values revert to these defaults.

```json
{
  "policy": {"film_start":"start","exhaustion":"random","episode_limit":1},
  "film_rescan":"pause_resume",
  "series_rescan":"pause_resume",
  "confirmation_seconds":5,
  "end":{"action":"leave","delay_seconds":0},
  "feedback":true
}
```

Use `start` or `resume` for films. Exhaustion accepts `random`,
`least_recently_watched` or `stop`. An episode limit must be a positive
integer. Each rescan action accepts `pause_resume`, `ignore` or `restart`.
Series also accept `next_episode`. End actions are `leave`, `home` and
`off`. The last requires a TV explicitly woken by Beepcorn.

POST `/api/v1/play` with a saved playback reader UUID in `reader_id` and
a positive integer `card_id`. The optional `action` defaults to `play`.
Use `stop` without a confirmation for the same reader and card to stop
a verified, owned stream. A failed stop cannot initiate playback. Check the response's `outcome`. The standard
installation returns `unavailable` without an enabled destination adapter.
A `confirm` response includes a one-use `confirmation` UUID. After the
viewer approves, send it with the same IDs before the window expires.
A changed session invalidates the confirmation. A tap already in flight when
the switch prompt appears cannot approve it. Present the card again after
the prompt. A scan queued across a change of playback settings fails closed.
Only `submitted` indicates a verified action. Other outcomes are `ignored`, `unknown_tag`, `timeout`,
`mismatch` and `failed`. Inspect Activity and the player before retrying.

## Activity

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
