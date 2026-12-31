# How the room works

A tap crosses the same Beepcorn services as a household request. The simulator supplies external behaviour. It never decides which episode deserves to play, whether a switch is authorised or whether a sticker may be paired.

## Follow a presentation

1. The [room client](../../../frontend/room/client.ts) submits a typed action to the [development host](../../../dev/living_room/host.py). The [world](../../../dev/living_room/world.py) checks the generation, unique action and target version, then records admission. The reader now holds one physical prop. A repeated report leaves occupancy unchanged.
2. The [HA peer](../../../dev/living_room/ha_peer.py) delivers tag reports and entity updates over private WebSockets. The [bus](../../../dev/living_room/ha_bus.py) tracks connection generations and correlates replies independently of observations. The [ingress](../../../dev/living_room/ingress.py) passes trusted reports to the household. Pairing, lift detection, confirmation and destination serialisation belong to Beepcorn.
3. The [registry](../../../dev/living_room/registry.py) reconciles saved settings, device capability and current observations. A retired port cannot send late commands. The [destination](../../../dev/living_room/destination.py) supplies progress and control operations to the application pipeline. It checks the active reader, target and any tag binding again at delayed effects.
4. Commands can change [TV and Shield state](../../../dev/living_room/television.py) and [server sessions](../../../dev/living_room/sessions.py). Independent [player evidence](../../../dev/living_room/player.py) can arrive late, disagree or never arrive. Only verified playback grants authority. The [lifecycle](../../../dev/living_room/lifecycle.py) forwards completion and intervention to the application. Changing power manually or losing state can revoke authority.
5. [Evidence](../../../dev/living_room/evidence.py) joins application activity by request identity. [Projection](../../../dev/living_room/projection.py) reads state without repairing it. Aliases, parent sequence numbers and safe outcomes let you follow a chain without exposing credentials or physical identifiers. Observation failures must leave playback unchanged.

Both household and room use one HTTPS origin. The unprivileged gateway can reach the private application socket, but has no household data volume. The application has only loopback. The [Plex transport](../../../dev/living_room/plex_transport.py) handles discovery, catalogue and artwork locally. External account navigation is disabled. The default household image contains the corresponding source archive, but installs neither the room package nor its dashboard. No production configuration can select these ports.

## Time, restarts and evidence

The [clock](../../../dev/living_room/clock.py) uses integer milliseconds for events, stable timer order and separate seeded random streams. Application deadlines use seconds through the [timing interface](../../../src/beepcorn/timing.py). A clock advance drains runnable work before crossing the next deadline. It tracks mutations from the household tab as well as scheduled tasks. Delayed HA startup can remain parked while you operate the clock. An explicit reconnection waits for the subscription attempt.

Real-time limits still apply to browser session expiry, network handshakes, socket watchdogs, stream heartbeats, process startup and the test runner. Simulate device timeouts with fault rules. Avoid sleeps and calendar timestamps in assertions. A service acknowledgement, observed change and application decision are three separate events.

Restarting Beepcorn replaces the child and its ports. An orderly retained shutdown writes a [versioned snapshot](../../../dev/living_room/persistence.py) of the world separately from household SQLite, using an atomic replacement limited to 2 MiB. Resume checks identity and consistency before applying it. Clock time does not advance while stopped. A remaining write on a sticker does not establish a verified binding. Only **reset** replaces the whole running fixture, revokes room sessions and removes pending work. Download a scenario before resetting.

## Development HTTP contract

All paths here are relative to `/room/api/v1`. The [household API](../../api.md) has its own authentication. The room exposes readiness at `GET /health` and exchanges the private CLI code at `POST /access`. All writes require the exact HTTPS Origin and `X-Beepcorn-Request: 1`. Protected room writes also require `X-Room-CSRF` from the exchange or `GET /session` and the matching Secure, HttpOnly, SameSite Strict cookie. Reset and expiry are checked again after reading the request body.

| Request | Behaviour |
| --- | --- |
| `GET /snapshot` | Current run generation, application epoch, fixture, clock, actor versions, projections and up to 256 recent events |
| `POST /actions` | Supply `generation`, `action_id` (new UUID), `target`, expected `version` and a discriminated `command`. HTTP 202 returns a receipt with sequence and version. The timeline records the result separately. |
| `GET /events` | Pass generation and cursor. SSE resumes from Last-Event-ID. On a gap fetch the snapshot and rebuild the stream. Never infer success from a missing event. |
| `GET /scenarios`, `GET /scenarios/export?revision=…` | Selection revision, preset previews and workbench state, or the selected scenario JSON |
| `POST /scenarios/{operation}` | Validated workbench operations only. Import changes the preview. Exports and replay must match the reviewed revision. Replay requires explicit confirmation. See the [workbench](../../../dev/living_room/workbench.py). |

The event ring holds 4,096 entries. A backlog above 256 signals a gap. Limits include 16 streams, 64 pending controls and 1,024 recent action receipts. Commands have no arbitrary URL, SQL or file dispatcher. Limit room writes to 1 MiB and access requests to 512 bytes. Expect 401 for expired sessions, 403 for invalid origin or CSRF, 409 for conflicts, 413 for excessive bodies, 422 for invalid commands, 429 for saturation and 503 while unavailable. Inspect a fresh snapshot before acting again.

## Extend an adapter

Start with an observed discrepancy and a failing test. Keep real observations out of the repository unless independently authorised and sanitised. Identify the fixture version and the expected units, freshness, error class and capability. Implement the smallest protocol response in the fixture. Exercise it through the production consumer and check physical effects independently.

| Contract | Exercise the same preconditions for a new adapter |
| --- | --- |
| Account and artwork | [Transport cases](../../../tests/living_room/test_plex_transport.py) check origin, identity before credentials, restricted scope, page boundaries, atomic refresh and frozen PDF bytes. |
| Reader and writer | [Subscription](../../../tests/living_room/test_ha_bus.py) and [write](../../../tests/living_room/test_writer.py) cases require positive removal, current occupancy and generation, matching readback and no replay after reconnect. |
| Preparation and playback | [TV](../../../tests/living_room/test_television.py), [player](../../../tests/living_room/test_player.py) and [destination](../../../tests/living_room/test_destination.py) cases check shared deadlines, exact offsets, stale commands, request attribution, profile and capability loss. |
| Visibility | [Projection cases](../../../tests/living_room/test_projection.py) require unknowns to stay unknown and synthetic canaries to stay private. |

For a new action update the typed command, device operation, scenario validation, projection, recorder and UI together. Refresh the client example with `uv run --locked python -m dev.living_room.contract`. Review its diff, run the [checks](checks.md) and add a small failing preset if the regression spans services. Never add a hardware fallback. A future authorised adapter needs its own evidence against the same contracts.

The [inventory](../../../dev/living_room/library.py) defines the invented identities and local poster provenance for clean@1 and family@1. Presence sensors, service acknowledgements, delivery ordering, profile switching, single-item support and progress semantics are explicit modelling assumptions. The model gives one active writer per profile and item, preserves exact partial offsets and marks watched only at natural completion. Check these against the [hardware report](hardware.md) before drawing conclusions about any real client.

## Production wire tests

[NativePeer and NativeTransport](../../../dev/living_room/native.py) extend the loopback HA peer and the fictional Plex library for [production registration tests](../../../tests/living_room/test_native.py). Run `uv run --locked pytest -W error tests/living_room/test_native.py`. The peer takes an ephemeral loopback port. These tests exercise real WebSocket frames, an in-memory GET-only Plex transport, service rejection, a lost acknowledgement, registry replacement and an attribute-only intervention. Two films share a title. The selected integer key distinguishes them.

The positive phone test supplies a synthetic idle profile observation in Python. Its negative control omits that evidence and expects no service call. No setting can turn on the synthetic observation in the distributed application. The scenario host keeps its own deterministic clock and injected ports.
