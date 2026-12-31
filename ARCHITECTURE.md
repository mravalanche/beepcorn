# Proposed implementation

One modular Python service, one process owning device subscriptions and timers. FastAPI serves a built React/TypeScript SPA, versioned JSON endpoints and a server-sent activity stream. Vite, Tailwind, shadcn/ui primitives and Storybook for development. SQLAlchemy, Alembic and SQLite on local /data with foreign keys, short transactions and migrations tested against an existing database. Persist selected assets alongside the database. No Redis or external DB. Use Pillow for bounded image processing and ReportLab for PDF. Build frontend in a separate Docker stage. Keep the runtime non-root. Bind to a configurable port. Provide liveness and dependency-aware status separately.

## Boundaries

- Core use cases accept typed commands and return outcomes. Inject clock, random selection, catalogue, playback, power, reader and feedback interfaces. No HA entity names or Plex SDK types in domain logic.
- Direct Plex access covers authentication, library, artwork, profile visibility, progress and session observation. Route every playback command through the HA Plex integration. Isolate any blocking Python PlexAPI calls with timeouts and bounded workers. Keep catalogue access separate from playback identity. Check visibility with the target user before starting. A token for a managed account does not establish which user the TV app displays.
- HA adapter uses the native WebSocket API for registry and state discovery, subscriptions, service calls, bounded reconnect with jitter, resubscription and reconciliation. Map stable identifiers and flag missing entities. No custom YAML. Use HA for power, input, app launch, client discovery, playback, tag events, writing and reader cues. See the [HA control plan](docs/development/ha-control.md). Device-specific launch and readiness belong behind an Android TV adapter. Never use blind sequences of remote keypresses to select a profile.
- Apollo and generic drivers expose explicit read/write/presence/feedback capabilities. Normalise tag IDs rather than hardware UIDs. Use random UUIDs encoded as https://www.home-assistant.io/tag/<uuid>. Verify IDs on real devices before committing to a write path. Do not assume phone UI accepts a supplied ID. Offer a compatible NDEF URL writer if needed. No secrets on tags. If removal is unobservable, verify reader event behaviour before enabling double-tap confirmation. Fail closed on ambiguous repeats.
- Web and reader actions enter the same dispatcher. Acquire a per-destination lock, recheck state, resolve action and persist a request ID. Reader state is idle, pairing or awaiting confirmation. Playback session tracks target, expected user, media, session ID, remaining count, original power state and ownership. Avoid replay after disconnect or restart. Cancel timers if ownership cannot be re-established. Log success only on observing the matching stream.
- Never persist raw API responses, tokens in URLs or sensitive headers in logs. Protect local credentials with a modern password hash, secure session cookies and CSRF checks. Restrict secrets to environment or protected local storage. Bound upload bytes and decoded pixels, validate content, strip metadata and use generated paths. Use fixed trusted media endpoints. Avoid cross-origin credential forwarding.

## Storage outline

Server → library → media keyed by server and Plex key, with stable GUID hints for relinking. Keep series/episode parent and order. Fetch user progress live before playback. Cache only profile-scoped progress if necessary. Card references target, optional overrides and design revision. Design references selected asset, template version, layout and fonts. Tag binding has unique opaque ID and card reference. Print batches record revision and status independently. Reader points optionally to playback profile and destination. Store configuration, local users, activity and sync health separately. On missing media retain links for explicit repair. Version every schema change.

## Hardware checks before claiming support

Record date, versions, setup, redacted observations and pass/fail. Use a dedicated test profile and a short test item. Never use other people's watch history as a test fixture.

1. Compare cold start, awake Plex, another active profile and PIN-protected selection. Observe the actual account on the server and progress after stopping. Reject wrong user. If switching is unavailable, report the constraint and request a decision about preselecting a profile. Never silently downgrade.
2. Test limits 1 and 2 with Plex autoplay enabled and disabled, near natural end and after a manual stop. Monitor server sessions through the post-play interval. An unintended episode starting even briefly is a failure. Establish whether a bounded queue or a documented client setting is necessary.
3. Test off TV, wrong input, delayed network and existing unrelated playback. Confirm loss of state cancels delayed power actions.
4. Capture a held tag, lift and retap, write and readback, wrong tag, generic phone-written tag and disconnect during pairing. Check whether native cues need disabling to avoid duplicate feedback.

## Implemented interfaces

### Home Assistant WebSocket client

The application lifespan starts `ha_runtime.Household` when HA credentials
and at least one mapping exist. Injecting the room's ports keeps the
production driver out of the simulator. A saved configuration change revokes
current ports and causes fresh discovery. The driver checks the effective
configuration against SQLite before sending a service request. Migration
0013 keeps existing mappings and pins registry identities on first complete
discovery. Explicitly saving a destination clears those pins.

`ha_bus.Bus` uses `HomeAssistantClient` for transport and authentication.
It subscribes to registry and service changes before reading the registries,
then takes the entity subscription snapshot and follows state and attribute
diffs. A registry change or disconnect invalidates the generation. Reconnect
uses exponential backoff with jitter capped at 30 seconds. Authentication
rejection waits for reconfiguration. Failed tag subscription disables reader
ports independently of web playback. The single receiver routes service
replies by request ID. No queued command survives a lost socket.

The independent `discover()` probe returns only device and entity references.
The read-only `watch_states()` interface still projects state strings for
observers, including the existing Virtual Living Room. Both use direct
connections without redirects. HTTP sends the token in clear text. HTTPS
checks the certificate. Playback has no runtime MCP dependency.

Run `uv run --locked pytest tests/test_home_assistant.py tests/living_room/test_native.py`
for loopback tests including the actual application lifespan.

### Playback selection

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

Use `beepcorn.scan_dispatcher.ScanDispatcher` to turn normalised reader
presence and removal events into playback intents. It serialises observation
and submission for each destination and ignores repeats while a tag is held.
Switching content requires lifting and retapping the candidate within the
confirmation window while the observed session remains the same. The observer
must advance its revision on material state changes. The submission callback
must make the next observation current before it returns. An intent alone
does not establish that playback started.

### Print sheet measurements

Use `beepcorn.sheet_geometry.layout_sheet(Size(58, 87), "A4")` to calculate
unscaled insert positions. It fits nine of these inserts on A4 and US Letter
with 5 mm margins and 2 mm gaps. A3, Legal and custom sizes are also supported.
Pass `unit="in"` to `Size` for imperial dimensions. Coordinates are measured
in millimetres from the top-left corner. The result reports paper orientation,
insert rotation and a zero count if the insert cannot fit. Measure the insert
separately from the pouch exterior.

## Implementation references

- [Plex account API wrapper](https://python-plexapi.readthedocs.io/en/latest/modules/myplex.html) and [Plex post-play behaviour](https://support.plex.tv/articles/202605013-play-queue-post-play-screen/)
- [Home Assistant WebSocket API](https://developers.home-assistant.io/docs/api/websocket/) and [Companion tag format](https://companion.home-assistant.io/docs/integrations/universal-links/)
- [Apollo NFC-1 operations](https://wiki.apolloautomation.com/products/nfc1/examples/read-and-write-tags/) and [feedback](https://wiki.apolloautomation.com/products/nfc1/examples/led-and-buzzer/)

### Android TV preparation

`android_tv.prepare_tv` polls a destination-bound adapter under one deadline.
It waits for player power, TV power, the configured input, Plex and client
readiness in order. Each missing step gets at most one command. A positive
result records an explicit TV wake from standby. Automatic wake gives no
permission to power off. Adapters must report unknown state as an error.
The HA screen adapter maps the Android TV player, TV power and source,
optional remote and client scan button. Production blocks preparation from
idle without independent identity evidence. Standby tests inject that signal.

### Playback evidence

`plex_playback.start_verified` issues a single request. The destination
adapter must reject a stale expected snapshot and correlate a subsequent Plex
server observation to that request. A newer revision, playing session, matching
player, user and item are required. If the request and observation both
identify a card, the IDs must match. Timeout or mismatch leaves the actual TV
state uncertain. Reconcile before any new action. The production HA player reads account,
server, exact metadata and session evidence through `plex_observation`.
It targets the HA Plex client with the integer rating key, explicit username,
offset in seconds and continuous play disabled. The direct Plex client makes
no playback, queue, profile or history writes. A new server session and HA
transition must agree. A server username alone cannot prove idle identity.

Check visibility under the intended account before changing the TV profile.
Verify the active client profile. Any required switch must use a proven
HA action and be verified again. Unknown identity or a blocked switch ends the attempt. The
adapter must recheck identity when submitting the command. Test actual
watch history separately with a dedicated account and permission.

Episode playback requires a player that can guarantee a single item with
no client autoplay. The budget in the selection includes that item. Only
Beepcorn may issue the next grant after a natural end. The simulated matrix
for limits one and two rejects extra starts including after manual stops.
Keep the capability disabled until the live post-play matrix above passes.

`playback.play` resolves profile-scoped progress inside the dispatcher lock
and checks the expected playback snapshot before each TV command. The
snapshot revision describes competing playback or intervention, excluding
the adapter's own expected power transitions. Pause, resume and restart
require a fresh observation of the same session and budget.

`playback_session.SessionOwner` tracks verified sessions in memory. A
natural end must follow the owned stream immediately with an idle revision.
Manual stops and uncertain ends revoke ownership. The adapter must advance
the revision on intervention and recheck it when applying an end action.
Call `cancel()` on loss of state or a new start. Never restore timers after
a restart. A delayed off is eligible only after an explicit TV wake.

Run `uv run --locked pytest tests/test_sleeping_shield.py` for the combined
standby-to-episode simulation. It includes a wrong-user run. Before live use,
establish reliable readiness, profile switching, request correlation, autoplay
containment and idle revision signals with the device matrix above.

### Shared playback pipeline

Inject destination ports keyed by saved destination UUID string and an optional
feedback callback into `create_app`. With no port, playback is unavailable.
Route trusted tag events to `app.state.playback.scan` and explicit removals
to the pairing service. Route reader disconnects to `playback.disconnect`
and playback state loss to `playback.destination_lost` to revoke pending switches
and ownership. Send verified session transitions
to `playback.ended`. Drivers must invalidate observations on lost state,
respect disabled cues and device volume, and never retry ambiguous commands.
Production supplies these ports from the authenticated bus. The reader
adapter distinguishes scan-only reports from positive presence and removal.
The standard HA integration cannot establish idle identity, an autoplay
bound or natural completion. The driver refuses those starts and revokes
ownership on disappearance. Automatic end actions stay in simulation.

Protected `POST /api/v1/play` takes `reader_id` and `card_id`. A `confirm`
outcome includes a one-use `confirmation` UUID. Send it with the same IDs
only after explicit approval. Physical taps and browser actions cannot confirm
each other. An explicit `action` of `stop` requires the same owned card and
reader, rechecks the session under the destination lock and verifies idle. Activity correlates requests and outcomes without recording tag IDs.

Protected `GET` and `PUT /api/v1/settings/playback` read and replace the
global defaults. Migration 0012 stores a validated preferences document.
Saving replaces outstanding switch confirmations and revokes automatic
continuation and end actions. The destination locks remain in place.

### Simulation boundary

The [development host](docs/development/living-room/architecture.md) constructs the same application with explicit ports, an HTTPX transport, a loopback HA peer, clock, selector and observation callbacks. Production keeps its own defaults. No environment variable enables the room. Its dashboard, gateway and driver registration live outside the installed package.

The dispatcher captures the offered confirmation before queuing a tap. It also checks for replaced playback preferences across the destination lock. A driver delaying a scan command must check the intent's optional `binding_current` callback at the point of effect, along with reader mapping and observed state. It must drop the command if the binding changed. The callback stays in the process and never becomes a protocol field.
