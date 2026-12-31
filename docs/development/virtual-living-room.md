# Virtual Living Room

**Implementation plan · 30 December 2026 · verification in progress.** Audit baseline `origin/develop` at `890b3c803bd652632cc6b12a812e0a8ed11dbb47`. The design and baseline audit below record the approved scope. For current behaviour see the [developer guide](living-room/README.md) and [evidence ledger](living-room-evidence.md). Start with [the tracker](#17-persistent-implementation-progress-tracker) when resuming.

[Architecture](#5-proposed-architecture-and-data-flows) · [Contracts](#6-integration-and-simulator-contracts) · [Dashboard](#8-user-interface-and-interaction-requirements) · [Scenarios](#9-scenario-format-and-reproducibility) · [Milestones](#10-detailed-implementation-milestones) · [Checks](#12-verification-and-acceptance-criteria) · [Hardware](#15-hardware-verification-boundaries)

## 1. Objective and intended developer experience

Develop, demonstrate and test a whole fictional Beepcorn household on a laptop. Open the real app in one tab and the **Virtual Living Room · Simulation** in another. Pick up a card, place it on a reader, see the Shield wake and the right profile start an episode, then jump to the credits. Follow the tap through Activity and device observations. Try the same tap with a slow TV, an unavailable profile or a parent using the remote. Save the failing sequence and run it from pytest.

The target quick start from a clean checkout needs Bash, Docker with Compose v2 and build access to locked packages and images. No host Python, Node, household account, hardware, proxy or VPN.

```sh
./scripts/living-room up
```

Build, start, wait for readiness and print two local URLs, certificate instructions, fixture settings and how to obtain one-time access privately. Default to an unclaimed app with a populated external library. For a ready demonstration use `./scripts/living-room up --fixture family` on a fresh instance. Never silently replace an existing household. See [isolation and lifecycle](#7-isolation-and-production-safeguards) for trust and reset.

## 2. Existing implementation and coverage audit

Read [AGENTS](../../AGENTS.md), [handover](../../PROGRESS.md), [milestones](../../MILESTONES.md), [product contract](../../SPEC.md), [architecture](../../ARCHITECTURE.md), [design](../../design/DESIGN.md), [contributing](../../CONTRIBUTING.md) and [licensing](../../LICENSING.md) at the implementation head. Use the [installation](../install.md), [user](../using-beepcorn.md) and [API](../api.md) guides for the real flows. Existing evidence below comes from code and tests. None proves a physical integration.

| Area | Reuse | Gap to close |
| --- | --- | --- |
| 01, 11–13, 20, 43 | [create_app](../../src/beepcorn/app.py) owns migrations, settings, pairing, playback, catalogue and Activity tasks in one lifespan. [auth](../../src/beepcorn/auth.py) enforces HTTPS, origin, mutation header and a secure session. [distribution](../../src/beepcorn/distribution.py) serves fixed SPA routes and public source. | No composed household, time source or event pump. `/health` is liveness. Environment is read at startup. Empty `pairing_ports or {}` loses an initially empty live mapping, unlike `playback_ports`. |
| 02, 14–17, 19, 33, 35–36 | [plex.py](../../src/beepcorn/plex.py), [plex_settings](../../src/beepcorn/plex_settings.py), [CatalogueRefresher](../../src/beepcorn/catalogue.py) and [card_artwork](../../src/beepcorn/card_artwork.py) accept the injected HTTPX transport. [PlexFixture](../../tests/test_plex_settings.py) covers token scope, PINs, discovery, paging, refresh races, failures and posters. | Responses are per test. No common source of library, progress and session truth. The guided link still targets a real site even with mocked HTTP. |
| 06, 09, 21, 34 | [HomeAssistantClient](../../src/beepcorn/home_assistant.py) authenticates, discovers and watches entity snapshots and deltas. [Socket tests](../../tests/test_home_assistant.py) cover redirect refusal, malformed frames and bounded reconnect. [TagEvents](../../src/beepcorn/tag_events.py) and [tests](../../tests/test_tag_events.py) require a positive lift even on changed IDs. [Readers](../../src/beepcorn/readers.py) save roles, profile and destination references. | [Connection check](../../src/beepcorn/home_assistant_settings.py) constructs a client directly. No startup subscription, tag bus or service sender. Entity stream ignores attribute-only changes. Saved identifiers alone confer no capability. |
| 22, 23, 37 | [Pairing](../../src/beepcorn/pairing.py), [protected API](../../src/beepcorn/pairing_api.py) and [Writer tests](../../tests/test_pairing.py) implement exclusive leases, retry, replacement, versioned readback, phone and rollback. [SessionStep](../../frontend/src/pairing/SessionStep.tsx) polls and handles lost sessions. | Methods are empty without ports. [Pairing browser cases](../../frontend/visual/pairing.pw.ts) use Storybook. No persistent virtual sticker or asynchronous reader. |
| 03–05, 07–08, 24–28 | [Selector](../../src/beepcorn/media_selector.py), [dispatcher](../../src/beepcorn/scan_dispatcher.py), [play](../../src/beepcorn/playback.py), [prepare_tv](../../src/beepcorn/android_tv.py), [start_verified](../../src/beepcorn/plex_playback.py), [EpisodeQueue](../../src/beepcorn/episode_queue.py) and [SessionOwner](../../src/beepcorn/playback_session.py) own policy, readiness, evidence, grants and end actions. [Sleeping Shield](../../tests/test_sleeping_shield.py) combines them. | [Screen](../../tests/test_playback.py) hardcodes a card, profile and progress. [Device](../../tests/test_playback_session.py) logs actions. Completion is driven by tests. No continuous, independent observations. |
| 38a–c, 45 | [Pipeline](../../src/beepcorn/playback_api.py) shares locks and Activity across HTTP and scans. [Preferences](../../src/beepcorn/playback_settings.py) invalidate pending actions. [API races](../../tests/test_playback_api.py) cover competing readers, disconnect epochs and mixed confirmations. [Combined journey](../../tests/test_playback_journey.py) searches, designs, prints, restarts, pairs and plays. | That journey injects a writer and player after configuration and calls readback, scan and end directly. [Browser controls](../../frontend/visual/playback.pw.ts) run against stories. No dynamic wiring after settings edits or real two-tab journey. |
| 18, 29–32, 39–42, 44, 46 | [Cards](../../src/beepcorn/cards.py), [PDF](../../src/beepcorn/print_pdf.py), [queue](../../src/beepcorn/print_queue.py), [Activity](../../src/beepcorn/activity.py), [React entry](../../frontend/src/main.tsx), [Vitest](../../frontend/vite.config.ts), [visual suite](../../frontend/playwright.config.ts) and [image smoke](../../scripts/smoke-image.sh) are usable now. [Browser smoke](../../scripts/smoke-browser.mjs) claims a fresh image, signs in and persists a setting. | Smoke rewrites HTTPS with Playwright routing. Visuals serve Storybook. Neither exercises a live household. No fault script, replay or joint timeline. |

Keep small fixtures for fast unit tests. Extract reusable protocol builders or assertions into test support where duplication is real. Never import pytest files into the running room. At audit time the open mobile navigation PR **#3** on `feature/mobile-browser` overlaps shell, primitives, distribution, smoke and responsive tests. Recheck with `gh pr list --state open` and compare against current develop before shared edits. Do not depend on unmerged work or replace its baselines.

## 3. Scope and explicit exclusions

Deliver every slice below, including fixes for reproducible application defects affecting these journeys. [SPEC](../../SPEC.md) governs household choices. Preserve one service and one data mount for ordinary deployments, existing authentication, usable offline designs, independent printing and pairing, playback defaults, confirmation, budgets and ownership. No live drivers, device claims, media streaming, actual tag writes, hardware access, real history, cloud login, external telemetry, release work or unrelated backlog features. No generic HA server or Plex clone. A display of fictional artwork, elapsed time and state is sufficient to exercise playback.

## 4. Architectural decisions and alternatives considered

- **Compose at a development entry point.** Put Python in proposed `dev/living_room/`, tests in `tests/living_room/`, scenarios beside the Python package and the separate Vite entry in `frontend/room/`. Keep dependencies in the existing locked toolchains. Use a dev-only ASGI host with the real `create_app` child and a separate room API. Avoid a production mode flag, another business service, message broker or database server.
- **Simulate at the strongest useful boundary.** Serve Plex-shaped responses through HTTPX, run a loopback HA WebSocket peer, implement typed ports for unproven player, TV and writer operations. Directly faking household HTTP responses skips the application. Building speculative wire protocols for a Shield or Apollo would imply unwarranted fidelity.
- **Own the clock in one event loop.** Share a deterministic scheduler between actors and injected domain timers. Keep identities and authentication secure. Never patch global time, random, sockets or the browser to obtain passing results.
- **Real application, separate controls.** Ship the same household build under the development host, with no simulator imports. Use the same control commands for UI, headless scenarios and Playwright. Keep release code changes to narrow, generally useful injection points, verified fixes and contract tests.
- **Prove the smallest vertical path early.** Get a real claim and catalogue working while other ports develop. Then verify one paired tap before adding advanced controls. Keep subsequent failure, scale and accessibility work mandatory.

## 5. Proposed architecture and data flows

```mermaid
flowchart LR
  A["Tab A · household SPA"] --> G["Loopback HTTPS"]
  B["Tab B · simulation"] --> G
  G -->|Unix socket| H
  subgraph Isolated["Network-disabled development runtime"]
    H["Development ASGI host"]
    H -->|household paths| F["FastAPI create_app"]
    H -->|room paths| C["Control API and event stream"]
    F --> D[("Beepcorn SQLite")]
    F --> P["Pairing and Pipeline"]
    F <-->|HTTPX| X["Fictional Plex"]
    F <-->|loopback WebSocket| Y["HA peer"]
    Y -->|trusted events| P
    P <-->|ports| W["Readers, TV and Shield"]
    W <--> Y
    W <--> X
    C <-->|actions and observations| S["World and scheduler"]
    S --- W
    S --- X
    S --- Y
    D -.->|allowlisted reads| C
    T["Headless runner"] --> C
  end
```

The HTTPS gateway runs outside the network-disabled runtime. The only inbound link to the host is its private socket. Headless tests can call the same services in-process. Nodes inside the runtime represent logical interfaces.

```mermaid
sequenceDiagram
  actor Dev
  participant Room
  participant Reader
  participant HA
  participant App as Pairing and Pipeline
  participant TV as TV and Shield
  participant Plex
  Dev->>Room: Place a paired card
  Room->>Reader: Occupy slot and attempt read
  Reader->>HA: Report tag
  HA->>App: Routed tag_scanned
  App->>App: Parse, gate presence, resolve binding and lock destination
  App->>TV: Observe revision and current session
  alt Another title needs confirmation
    App-->>Reader: Confirmation cue if supported
    Dev->>Room: Lift and re-present before expiry
    Room->>HA: Positive empty observation then fresh report
    HA->>App: Removal then new scan
    App->>App: Recheck candidate and unchanged session under lock
  end
  opt Eligible start
    App->>Plex: Read intended profile progress and select in app
    App->>TV: Prepare and recheck state before commands
    App->>Plex: Check visibility and client profile, request once
    Plex-->>App: Independent server evidence
    App->>App: Verify and record outcome
    alt Matching playing stream
      App-->>Reader: Success if enabled
      Plex-->>App: Prior stream, idle observation and completion reason
      App->>App: Recheck ownership and remaining grant
      App-->>TV: Apply eligible final action after recheck
    else Unverified or ambiguous
      App-->>Reader: Failure if enabled, no repeat command
    end
  end
  Room-->>Dev: Show evidence, decisions and device effects separately
```

### State and ordering

| Owner | Authoritative state and synchronisation |
| --- | --- |
| Beepcorn SQLite | Real migrations, bootstrap, settings, readers, destinations, catalogue, cards, artwork, queue, print flags, bindings and Activity. Use normal authenticated APIs to populate. Read a small allowlisted projection for inspection. No simulator writes to application tables. |
| Beepcorn process | Pairing leases, held-card state, confirmations, locks, ownership, continuation and delayed actions. The host explicitly enters and exits the child lifespan. On restart stop intake, invalidate epochs, close streams, cancel and join tasks, dispose the engine and build a new child. Reject old requests and callbacks. |
| World | Physical card contents and occupancy, capabilities, Plex inventory, history, actual sessions, TV and Shield state, HA registry and delivery, clock, fault rules and observation lag. Distinguish actual device state from the last message received. Only the world mutates these records. The inspector distinguishes device truth, driver observation and application outcome even when all three differ. |
| Control clients | Immutable snapshots, cursors and unsaved UI selections. A command acknowledgement means accepted. Wait for evidence before displaying completion. On stream gaps or generation changes discard stale views and fetch a snapshot. |

Use a single writer for world transitions. Assign monotonically increasing sequence numbers within a run, a new generation on reset and separate connection and application epochs. Order simultaneous inputs explicitly. Never hold the world lock while waiting for Beepcorn, a device or SQLite. Separate ordered ingress from slow playback tasks so disconnects, lifts, state loss and clock advances can run during a blocked command. Bound queues and fail closed on overflow. Carry the admission epoch through queued work. Test loss while waiting for a destination lock and during the command itself.

Resolve saved configurations after startup and committed edits, including deletes. Use a development wrapper around successful mutation responses and a fresh configuration check at use time. Atomically replace immutable registry snapshots keyed by HA device ID for pairing and saved destination UUID string for playback. Validate entity mapping, input, server and profile scope. On change retire stale adapters, invalidate confirmations and ownership, cancel affected leases and reject in-flight stale commands at execution. Preserve dispatcher locks. Unknown mappings stay unavailable. Do not rely on polling or hardcoded DB IDs.

### Time and determinism

Use integer virtual milliseconds from a fixed fixture epoch, stable insertion order for ties and separate seeded streams for selection, device delays and retry jitter. Inject monotonic reads, cancellable sleep and deadline scopes with production defaults. Forward through `create_app`, `Pairing`, `Pipeline`, `ScanDispatcher`, both calls to `play` (including `choose`), `prepare_tv`, `start_verified` and `SessionOwner.finish`. Cover the existing 2 s cue, 5 s observation, 30 s preparation, 15 s start and 50 s orchestration bounds. Drive catalogue ticks, simulated transport deadlines and HA retry pacing explicitly. Include PIN expiry in headless PIN tests. Keep real security expiry, network watchdogs, Activity retention and browser polling on real time. Give real Activity entries a separate virtual observation stamp.

Process each due transition before advancing to the next, including work scheduled during the advance. Complete a step when tracked work has acknowledged delivery and settled or parked on a named future deadline or barrier. Never wait for a parked scan before permitting the next clock command. Use virtual deadlines for simulated failures, a separate finite real watchdog for hung tests, event and step caps for zero-time loops. Pause, single-step, advance to next event or by duration, run at 1× or accelerated rates. Derive position from elapsed playing intervals, schedule ends directly and invalidate old timers on pause, seek, switch or stop. Advancing in chunks and one jump must agree. Keep random UUIDs, tokens and session secrets secure. Compare by stable aliases and causal order.

## 6. Integration and simulator contracts

### Plex

- Start with a versioned fictional household. Use two libraries, two writable readers, a generic phone-verification reader, a playback-only reader, two profiles sharing a destination and another independent destination. Include a restricted profile, sleeping Shield and alternate TV input. Keep entities, labels and IDs in fixtures. Supply both blank and programmed props. Generate original local posters with Pillow or reuse the [documented fictional atlas](../../frontend/public/assets/fixture-posters.webp) after checking provenance. Record generator, seed, rights and notices. Never fetch media.
- Model server → library → film or series → season → episode in Plex order. Use numeric rating keys, stable server identity, GUID hints and separate display titles. Include near duplicates, exact duplicate titles with distinct keys, gaps, multiple seasons, empty and exhausted series, unfinished rewatches, partial episodes and different watch histories. Include missing, replaced and malformed posters, rename with same key, removal and reappearance. Generate 101 and 10,000 title sets lazily. Exercise 100-item pages and invalid totals beyond the 100,000-item cap without building a huge fixture.
- Implement `httpx.AsyncBaseTransport` or `MockTransport` for only the methods, hosts and paths in `plex.py`. Match account JSON, Home XML, resources, identity XML before server credentials, sections, metadata pages and Plex-local poster choices and bytes. Enforce credential separation, reject redirects and unexpected requests. Use the real snapshot transaction, refresh lock and artwork normalisation. Treat missing flags as authoritative only after complete sync. Retain local revisions on changes or outages.
- Keep catalogue account, intended reader profile, active client profile and observed server user independent. Resolve `PlaybackIntent.card.id` against the saved target and selection at execution, then fetch only that profile's ordered `MediaProgress`. Do not return preselected episodes. Store position, duration, watched flag and last watch by server, profile and item. Advance only the actual playing session. Preserve earlier watches on replay, mark natural completion and retain partial progress on stop. Test unrelated concurrent players, stale updates and conflicts. This is a documented history model, with no claim about Plex watch thresholds.
- Implement `PlexPlayer` including `single_item_supported`, visibility, explicit switch, active profile readback, `start(StreamRequest)` and correlated `observe_start`. Check expected state and identity at side effect time. Record each attempt, acceptance, actual start and later independent `StreamEvidence` separately. Never echo the requested identity as evidence. Simulate blocked PIN, denied item, unavailable user, wrong player, stale session, delayed server update, missing response and accepted-but-timed-out command. A lost reply may leave a playing device with no Beepcorn ownership. Require reconciliation before another command. Never automatically resend.
- **Identity gap.** `StreamRequest` lacks card ID and [the test player](../../tests/test_playback.py) supplies a constant. Associate a verified stream with its initiating card via a request-scoped adapter context or an explicit internal card reference carried from `play`. Attach it only to a fresh correlated match, including continuation. Never infer from a title or media key shared by two cards. Clear associations on loss, unrelated playback and restart. Keep episode grants in Beepcorn.

### Home Assistant and readers

Use `websockets.asyncio.server.serve` on private loopback at a fixed fixture endpoint. Reuse [fake-server frame patterns](../../tests/test_home_assistant.py) for authentication, device registry, `get_states`, `subscribe_entities` and `a/c/r` snapshots and deltas. Exercise the real discovery and `watch_states()` client, including close via `aclosing`, auth rejection, malformed messages, delayed updates, disconnect, bounded retries and replacement snapshot. Each subscription has one active consumer per connection. No cached truth between generations.

Add a small dev-only bus connection for `subscribe_events` with `tag_scanned` and correlated `call_service` results. Reuse authentication and frame validation via extracted narrow helpers if needed. Keep the existing single entity subscription intact. Explicitly route by connection, subscription ID and generation. Reject stale frames, invalid IDs, unknown devices and late responses. Distinguish service acknowledgement from observed state. Use explicit state entities for readiness and input, or extend parsing with tests if attributes are essential. Document simulated presence, service names, ordering and cue mappings as approximations. Stamp simulated deliveries privately with their originating epoch and per-reader sequence before delaying them. Keep that metadata outside the real parser. A gap or ambiguous stale lift requires a fresh empty snapshot. Never assume HA supplies a sequence number or reliable removal. On loss of required streams quarantine affected devices, invoke `Pipeline.disconnect` or `destination_lost`, invalidate queues and require a fresh snapshot and positive empty observation. Reconcile before re-enabling. Never replay missed scans or service calls.

| Physical action or evidence | Required path |
| --- | --- |
| Place, hold, repeated read, failed read, lift, deliberate rescan | One card per slot and one location per prop. Keep occupancy independent of read success. A rescan emits a genuine empty transition before re-presentation. A rapid changed ID without positive removal stays blocked. Repeated reports still reach application gating. |
| Valid read | Route the envelope once to `Pipeline.scan` → `parse_tag_event` → `Pairing.present` → `TagEvents` → binding lookup → `ScanDispatcher.tap`. Never also call `dispatch` for that report. Unknown IDs use the real unknown path. A positively blank tag goes to `Pairing.present(device, None)`. A failed read is never a blank. |
| Empty, lost or unsupported | Only trusted positive empty evidence calls `Pairing.removed`. Disconnect blocks a held card, including one present at startup. Readers without reliable lift cannot supply confirmation or unsafe pairing. Show unavailable capabilities. Never re-arm by timeout. |
| Programme | Intersect physical capabilities (read, positive presence/removal, write, readback, phone verification, light, sound, volume) with saved `programming`, `playback` or `both` role. Implement `ReaderPort.methods` and nonblocking `write(session_id, version, url)`. Queue safely from worker threads without re-entering the pairing lock. Reject if unavailable or full. Bind the write to the occupied prop and its generation. |
| Verify | Model actual mutation and later readback separately. Send observed contents to `Pairing.readback` with the original session and version, never the expected answer by default. Simulate unchanged, corrupt, late, duplicate or successful write with lost readback. Phone flow requires lift, locally copying the supplied HA URL to a prop and returning it. Never navigate to the URL. No raw tag submission to household HTTP. |
| Feedback | Send `Feedback(device, cue)` through the simulated service. Distinguish read, confirmation, unknown, failure and verified success. Show requested, delivered, muted, disabled and failed cues. Respect device volume. Cue failure cannot retry playback. |

Keep the existing opaque, random UUID format and exact `TAG_URL_PREFIX`. No hardware UID fallback. Do not embed user or media details in tags. Use Beepcorn's five-minute per-card deadline, exclusive reader and card reservations, version guard, known-tag confirmation and transactional binding. A write can survive a failed verification without changing the saved binding. Keep this discrepancy visible. A provisioning tap cannot start playback, including after cancellation or restart while held.

### Television, Shield and session ownership

Expose one `PlayerPort` per valid destination, implementing `Destination` and `EndPort`. Maintain separate TV power, input and observed input, Shield power, network, app and readiness, Plex client session and server observations. Allow TV-only, player-only and Plex-only failure. Drive `AndroidTV.observe/send` through HA state and services. Simulate standby, slow wake, automatic wake, missing input, failed launch, lost state and independent latency. Preserve one preparation deadline and at most one command per missing step. No guessed readiness.

- `DestinationSnapshot.revision` changes on material playback transitions, intervention and uncertainty. Position ticks and expected preparation transitions do not invalidate a valid request. Reject stale writes, controls and end actions atomically. Return unavailable on conflicting required evidence. A manual remote can pause, seek, resume, stop, change input, select a different profile or begin unrelated playback. It must never inherit card ownership.
- Emit `Pipeline.ended(key, prior, idle, reason)` from actual observations. Only an owned immediately adjacent idle revision after `completed` permits continuation or an end action. Report `stopped` or `unknown` conservatively. Do not hold the dispatcher lock while calling `ended`. Test duplicate and late ends, settings changes, intervention and loss during a delay. An explicit TV wake from standby is necessary for off. Automatic wake gives no permission.
- Simulate a reliable single-item capability and an unsupported client. Refuse the latter before episode playback. Separately inject an external autoplay breach after a purported guarantee. Count even a fleeting extra stream as a failed containment observation, revoke trust and ownership, surface the fault and inhibit further grants. Never stop an unrelated stream to make the test green. Distinguish deliberately injected external violations from commands Beepcorn caused.

Keep shared adapter conformance cases for preconditions, timestamp units, freshness, error classes, capabilities and redaction. Run against the simulator and future authorised adapters using sanitised observations. Version fixtures with provenance and mark each assumption. When evidence disagrees, add a failing contract case first and correct the model or adapter. Never infer production support from a passing model.

## 7. Isolation and production safeguards

### Launch and access

Use a dedicated `dev/living_room/compose.yaml` with an explicit file, unique project name, controlled environment and no implicit production overrides or `.env`. Build a local development target using the existing locked frontend and Python build stages. Keep the default final [Dockerfile](../../Dockerfile) target and [Compose](../../compose.yaml) service unchanged in behaviour. Prefer a separate dev Dockerfile consuming a locally built application image. Do not publish dev images. Run unprivileged, with bounded temporary storage, no Docker socket, host networking, host data or household volumes.

1. Run the ASGI host with `network_mode: none` and a private Unix socket shared only with a fixed-upstream HTTPS gateway. Use loopback inside that namespace for HA. Use a small reviewed, pinned proxy such as Caddy with local TLS, telemetry and admin API disabled, no external certificate requests, no dynamic forward proxy and no access to app data. Publish only `127.0.0.1:8443` by default. Preserve Host and streaming, strip untrusted forwarded headers and trust scheme only from the private socket. Enforce exact allowed Host and origin including port. Test secure cookies through the actual gateway.
2. Default URLs are `https://localhost:8443/` and `https://localhost:8443/room/`. Use a dedicated browser profile. Provide the local public trust certificate, fingerprint, scoped browser trust and removal instructions, or accept an explicitly supplied trusted development certificate. Never silently install a root or disable TLS checks. One command starts the environment. A new browser may need a one-time trust step. CI trusts only the disposable test issuer. Keep keys private and outside the checkout. Verify optional developer-managed proxy or Tailscale Serve instructions with a local proxy equivalent. Require explicit operator opt-in, exact external origin, access controls, same-origin headers and unbuffered SSE. Never configure a live proxy or tailnet automatically.
3. Route only `/room/` and its children to the dev tool. The normal SPA, protected APIs, source, licence and notices retain their paths. Preserve independent Beepcorn bootstrap, password and explicit auth-off flows. Protect room state, actions, imports and streams even before claim with a separate expiring session obtained by one-use local CLI code. Use Secure, HttpOnly, SameSite cookies, fresh anti-CSRF header, same-origin writes, no CORS, no framing and bounded request sizes. Rotate access on reset. Disable proxy and server request logging of sensitive URLs. Keep credentials out of query strings, shell arguments, CI logs and recordings.
4. Reject any ambient integration overrides or proxy credentials in the runtime. Permit only known synthetic HA URL and fixture credentials at the dev wrapper before storing settings, again before discovery and on background connection. Deny other hosts before DNS. Use the injected HTTPX transport everywhere, including posters, PINs and scheduled sync. Keep API documentation and local setup usable without fetching external assets. No real fallback. Reject real-looking credentials without reflecting or retaining them. Serve only local assets and confine browser requests with CSP and origin tests. Block default externally hosted Swagger and ReDoc assets at the dev gateway, including documentation routes on the control app. Keep the local OpenAPI schema available.
5. Use **Use Plex token** with the fixture token for interactive setup. [create_pin](../../src/beepcorn/plex.py) produces a real external link and [PlexWizard](../../frontend/src/settings/PlexWizard.tsx) explicitly trusts that origin. Block guided initiation in the dev host before any link can be returned, show local guidance in the room and test the absence of external navigation. Exercise PIN approval, denial, cancellation and expiry headlessly via the isolated transport without following the link. Keep the production URL allowlist intact.

### Lifecycle contract for the proposed launcher

| Command after `./scripts/living-room` | Effect and verification |
| --- | --- |
| `up`, `up --fixture family`, `up --fixture family --persist` | Clean app, seeded demo or retained demo. Wait with a bounded timeout for gateway, child lifespan, migrations, control API, scheduler and peer readiness. List simulated dependency health separately so deliberate outages and an unconfigured app remain inspectable. Reject incompatible existing state. |
| `status`, `access`, `bootstrap` | Print safe diagnostics and URLs, privately issue room access or invoke the real local setup CLI against the isolated DB. Use non-logged input channels for tests. Family creation uses normal setup, settings, sync, card and verified pairing flows. Provide local demo sign-in privately. Never seed test bypasses. |
| `restart-app` | Replace only the Beepcorn child, keeping world, clock, held props, active streams and SQLite. Old leases, queued commands, confirmation tokens and automatic actions die. Also rehearse a real container process restart against the retained volume. |
| `reset --fixture clean` or `reset --fixture family` | Require an explicit reset action. Close the child, stop producers, invalidate clients, recreate only room-owned data and reseed. Dashboard confirms destructive effects first. Return to known virtual time and empty fault queue. |
| `down`, `destroy` | Remove disposable resources on down. Retain explicitly persistent data until confirmed destroy. Validate project ownership labels and a private marker before deleting anything. Refuse mismatched paths, foreign volumes or ambiguous names. Never use global prune. |

Keep SQLite and world data in separate private directories within a run. Use a versioned, atomically replaced, size-bounded world snapshot for persistence, including prop contents, inventory changes, progress, clock and actual device state. Freeze elapsed time while stopped. Persist no pending callbacks, automatic actions, raw frames or control credentials in exports. Validate version, fixture and run identity on resume. Reconcile incomplete writes against actual bindings without repairing them silently. Fail closed on incomplete reset or corrupt snapshot. Treat application-only restart, process restart, retained down/up and fresh reset as distinct tests.

### Proof of separation

- Assert ordinary `beepcorn.app:app`, OpenAPI, SPA navigation, wheel, installed modules, static build and production Compose have no room controls, selectable simulator drivers or authentication shortcuts, even with dev variables. Require room paths to return 404, empty pairing methods and unavailable playback without ports. Retain [no HTTP verification](../../tests/test_pairing.py). Check import graphs and built bundles, including dynamic assets.
- Exercise disallowed outbound hosts, redirects, proxy variables, poisoned saved configuration, cross-origin and expired control sessions, stale tabs, malformed imports and normal-mode flags with local sentinels. Verify zero unintended connection attempts and only local browser origins. Never probe a household address. Verify the runtime has no external route.
- Preserve [AGPL-3.0-only](../../LICENSE), notices, public source access in both shells and sign-in, and the complete tracked source archive. [Verification](../../scripts/verify-release.py) compares every tracked file to the build context. Explicitly allowlist new source, docs, scenarios and workflows in [.dockerignore](../../.dockerignore) as they land. Source texts in the archive are required. They must never become installed drivers or served dashboard bundles in production. Exclude state, secrets, screenshots of private input, private boards, reports and generated outputs.

## 8. User interface and interaction requirements

Make the scene the primary control surface. At desktop width put a large TV on a low console, with Shield, readers and remote in reach, a shelf of 2:3 cards below and a collapsible inspector alongside. Keep the simulation label, selected room, connection state, active failures and virtual clock visible. Show a concise live sentence such as “Desk reader · Alex · Lounge · waiting for a lift” from actual state. Selecting a prop highlights its reader, destination, profile and observed session with text and shape as well as colour. Unassigned and conflicting links are explicit. A second room remains visible as a compact status preview.

- **TV and remote.** Show standby, power, input, Plex readiness, artwork or fallback, title, episode, elapsed and total time, seek position and playing, paused, buffering, stale or unknown state. A powered-off screen stays dark even if a server session continues. Offer remote controls and separate Shield sleep, wake, connection and readiness controls. Label manual versus Beepcorn commands.
- **Cards and readers.** Select a card, then a labelled reader and Present. It stays until Lift. Provide Report again and Lift and rescan as distinct commands. Offer drag and drop with equivalent buttons, keyboard and touch. Show busy slots, capabilities, roles, load and lift guidance, write progress, verification, phone copy, retry guidance and cue history. Never replace the household's confirmation, retry or cancellation decisions. Distinguish physical card, saved design, print state and verified binding.
- **Inspection.** Select an active Plex client profile independently of the configured reader profile. Compare progress by user, client and server observations, current ownership, budget, pending action and deadline where known. Inspect HA subscriptions, entities, service calls, disconnect, reconnect and delivery controls. Change availability, latency, inventory and fault rules with explicit scope, remaining hits and Clear. Keep scenario selection, record, replay, time pause, advance, speed and confirmed reset or clean start accessible without losing the scene.
- **Timeline.** Support live follow, pause scrolling separately from time, filter by source, action, destination, reader, outcome, request chain and time range. Expand a tap into physical report, gate, request, decision, command, independent observation, cue and outcome. Link continuations via parent aliases. Distinguish a failed request from a device that did start. Unknown evidence stays unknown. Provide text equivalents to visual cues, restrained announcements and a clear gap indicator.
- **Responsive behaviour.** On tablet stack inspection below the scene. On phones keep the active TV and reader action in view, use a labelled card picker and expandable details, preserve selection when changing views. Avoid drag-only, hover-only or colour-only actions. Handle long text, no cards, missing art, interrupted streams, offline controls, loading, partial failures, reduced motion, zoom and narrow dialogs. Use logical tab order, visible focus, Escape and focus restoration, at least 44 px touch targets, 4.5:1 normal text and 3:1 focus contrast.
- **Shared design.** Reuse [ThemeProvider and ThemePicker](../../frontend/src/theme.tsx), [semantic styles](../../frontend/src/styles.css), [UI exports](../../frontend/src/ui/index.ts), local Fredoka and DM Sans, brand SVG and existing icon conventions. Use `AppShell` without household navigation, `PageHeader`, `MediaCard`, `StatusLabel`, `Feedback`, `Dialog`, `ActivityRow` and shared buttons. Build scene elements as reusable components. Preserve mint for ready, amber for attention and red for failures. Both themes share layout. Extend [style policy](../../frontend/src/ui/style-policy.test.ts) and [Storybook discovery](../../frontend/.storybook/main.ts) to include the separate entry. No per-route CSS, remote assets or private boards.

### Proposed development API

Under `/room/api/v1` provide authenticated `GET /snapshot`, `GET /events` (SSE with cursor and bounded replay), `POST /actions` and validated scenario import/export. Keep health minimal. Reuse FastAPI/Pydantic and generate or contract-test TypeScript types. An action includes run generation, unique action ID, target alias, expected target version, operation and typed arguments. Return a receipt and sequence. Reject stale versions with 409, invalid commands with 422, and deduplicate repeats within a bounded window. Never retry a physical effect after ambiguous delivery. No arbitrary URL, SQL, file, service or app method dispatch.

Project only allowlisted state and events. Include virtual timestamp, sequence, source, safe reason, causal parent, application request alias and observed revision. Join real [Activity](../../src/beepcorn/activity.py) by request ID internally. Use a scoped correlation context at ingress and a small optional observer for missing decisions, including early suppression and continuation, without changing outcomes or logging payloads. Do not infer correlation from timestamps. Expose no tokens, raw IDs, personal names, headers, PINs, URLs, user uploads, exception bodies or raw protocol frames in timeline or exports. Cap the event ring and per-client backlog. Reconnect with `Last-Event-ID`, reauthorise and resynchronise on gaps. Observation failure must never affect playback.

## 9. Scenario format and reproducibility

Use reviewed JSON files, a strict Pydantic discriminated union and a versioned JSON Schema derived from it. One interpreter owns ordering, validation, aliases, fault rules and assertions. Use it in demonstrations, pytest, CLI and browser orchestration. Proposed example for a paired film on a sleeping player with delayed wake:

```json
{
  "version": 1,
  "name": "slow-wake",
  "fixture": "family@1",
  "seed": 27,
  "steps": [
    {"at_ms": 0, "op": "fault", "target": "shield", "on": "wake_player", "effect": "delay", "ms": 3000, "hits": 1},
    {"at_ms": 0, "op": "present", "reader": "desk", "card": "film"},
    {"at_ms": 500, "op": "report", "reader": "desk"},
    {"at_ms": 1000, "op": "expect", "metric": "lounge.start_attempts", "equals": 0},
    {"at_ms": 1000, "op": "advance", "ms": 5000},
    {"at_ms": 6000, "op": "expect", "metric": "lounge.verified_profile", "equals": "alex"},
    {"at_ms": 6000, "op": "expect", "metric": "lounge.start_attempts", "equals": 1}
  ]
}
```

- Start from the named fixture revision with a fresh database, resolved aliases and reset RNG streams. `at_ms` is absolute since ready. Advance through due events, break ties by documented sequence, then execute steps in file order. Explicit advance moves the cursor. Reject backwards or overlapping advances. Use a bounded grouped step and named barriers for genuine concurrency, with deterministic release orders. Wait on evidence predicates with virtual deadlines. No arbitrary sleeps.
- Support physical actions, manual remote, profile and catalogue changes, HA lifecycle, pairing evidence, restart, clock, faults, approved household intents and positive and negative assertions. Assert event counts and forbidden actions over intervals as well as final state. Resolve household intents through normal authenticated APIs headlessly or real UI actions in Playwright. Resolve fresh one-use confirmations only for recorded explicit approval. Never store a session or token.
- Scope faults by component, action, phase (before acceptance, after effect, observation), occurrence count and expiry. Define delay, fail, drop, duplicate, reorder, disconnect, stale, corrupt and conflicting evidence with typed parameters. Apply in declared order, show armed, triggered and cleared rules, fail on unused required injections. Test one-shot versus sustained faults and cleanup.
- Reject unknown versions, duplicate keys, extra fields, unsafe strings, invalid targets, cyclic waits, oversized or deeply nested data and unbounded runs before mutation. Start with 1 MiB, 5,000 steps, seven virtual days and explicit internal event caps. Never evaluate expressions, file paths or remote references. Provide version errors and tested migrations for future revisions. Preview impact before starting in a fresh isolated run.
- Record semantic inputs at admission, time deltas normalised to virtual timestamps, seed, fixture version, interleavings and explicit expectations. Capture allowlisted household mutations in the dev wrapper as typed actions with aliases, never raw traffic. Start recording from a reproducible fixture or include its complete safe action prefix. For unsupported inputs, such as arbitrary uploads, flag the recording incomplete and offer a named local fixture. Do not export a misleading replay. Keep observations separate. Replay must recompute them. Compare normalised traces and report the first divergence with seed, step, state delta and reproduction command.
- Prove recording with a real interactive failing run. Export, validate, replay twice headlessly and once in the room, minimise into a regression, fix the cause and keep the test. For future authorised device observations retain only manually reviewed relative timing, capability and transition categories. Replace all identities, titles and histories with fictional equivalents locally. No recording of real credentials or household traffic.

Ship these named presets with expected evidence. All must run from reset without manual setup.

| Preset | Distinguishing check |
| --- | --- |
| `film-night` | Intended viewer, verified film, one success cue and correct progress |
| `changing-cards` | Child alternates candidates, no accidental confirmation |
| `shared-tv` | Two competing readers, one serialised destination |
| `slow-wake` | Held repeats during latency, one start |
| `lost-plex-reply` | Accepted request times out, no retry or false ownership |
| `parent-remote` | Manual takeover cancels continuation |
| `held-reconnect` | HA resubscribes once, no action until positive removal |
| `interrupted-write` | Sticker changes, late readback cannot bind |
| `episode-evening` | Accelerated sessions, bounded grants and correct history |
| `overnight` | Resting card, repeated reports, no second action |
| `interrupted-off` | New playback before deadline, no power-off |
| `wrong-profile` | Refuse mismatch, no owner fallback or false success |
| `two-rooms` | Independent sessions progress despite a fault in one room |

## 10. Detailed implementation milestones

Each checkbox is a 30–60 minute target, its named deliverable and its exit test. Split oversized work into suffixed IDs **before coding**, preserving the parent gate. Dependencies are VLR numbers. The verification codes below refer to [section 12](#12-verification-and-acceptance-criteria). Every code change includes focused positive, negative and boundary tests. Each milestone includes the handover in section 17. No external dependency beyond the locked tools unless indicated by **D** (Docker and cached or downloadable build inputs), **B** (also pinned browsers), or **G** (GitHub). No milestone depends on hardware.

### Foundation

- [x] **VLR-01 · Baseline** (none). Recheck branch, PR overlap, SPEC and current test names. Create the requirement-to-test ledger in `docs/development/` with simulated and hardware columns. Run P and F. Record existing failures separately and ensure every section 12 row has an owner.
- [x] **VLR-02 · Package boundary** (01). Establish `dev/living_room`, test imports, source allowlist and dev-only entry contract. Inspect Python wheel and default `create_app`. P must prove ordinary imports and routes remain clean.
- [x] **VLR-03 · Scheduler** (02). Build world clock, priority queue, named barriers, seed streams and bounded drain in `clock.py`. P compares chunked advances, equal deadlines, cancellation and loop cap.
- [x] **VLR-04 · Application time** (03). Forward clocks from `app.py` to pairing, dispatcher and pipeline. Inject chooser on first and subsequent selections and sleep on finish. P checks exact confirmation, lease and end deadlines and unchanged defaults.
- [x] **VLR-05 · Deadline propagation** (04). Thread deadline scopes through Android TV, Plex playback, play, observation and feedback. P parks each operation, advances to either side of expiry and proves no late success or leaked task.
- [x] **VLR-06 · World and event contract** (03). Add typed actors, commands, versions, immutable projections, redaction and bounded event log. P checks stale generation, duplicate action, saturation, safe aliases and deterministic order.

### External world

- [x] **VLR-07 · Fictional library** (02). Deliver versioned clean and family inventory, generated posters, provenance and size variants. P validates stable IDs, cross-season ordering, duplicate names, art changes, gaps and profile differences.
- [x] **VLR-08 · Plex setup transport** (06, 07). Implement the allowlisted account, PIN, identity and library subset from `PlexFixture`. P drives `plex_settings` discovery and save, denied and expired PINs and wrong origins with zero external sends.
- [x] **VLR-09 · Catalogue and artwork** (08). Add page and image responses, inventory mutations, transport delays and controllable `CatalogueRefresher.maintain` ticks. P verifies manual/scheduled exclusion, atomic offline snapshots, malformed pages and frozen reprints.
- [x] **VLR-10 · Sessions and history** (06, 07). Implement Plex progress, start, controls, seek, stop and natural completion as world events. P proves independent users, unrelated clients, no history reset and exactly one natural end across accelerated pause/resume.
- [x] **VLR-11 · HA peer** (06). Build WebSocket auth, registry, discovery and entity snapshots/diffs. P runs `HomeAssistantClient` against loopback, including malformed frames, missing entities, terminal auth failure and reconnect.
- [x] **VLR-12 · HA bus and services** (11). Add routed tag subscription, service acknowledgements, retry clock, stale-frame rejection and subscription recovery. P checks interleaving, wrong IDs, capped retries and no replay over two reconnects.
- [x] **VLR-13 · Props and readers** (06). Implement occupancy, disabled or unreadable props, capabilities, holds, lift, repeat, substitution and disconnect. P checks multiple readers, changed ID without lift and no inferred blank or removal.
- [x] **VLR-14 · Writer and phone** (13). Deliver thread-safe `ReaderPort`, sticker memory, readback scheduling and phone transfer. P drives `Pairing` through replacement, mismatch, removal, cancellation and obsolete versions without re-entrant writes.
- [x] **VLR-15 · TV and Shield** (12). Model independent actors, HA service effects and `AndroidTV` readiness. P verifies command order, cold and warm states, automatic wake, wrong input and unavailable observations against `prepare_tv`.
- [x] **VLR-16 · Player evidence** (05, 10). Implement `PlexPlayer`, request correlation and scoped card identity. P exercises `start_verified` with two cards for one item, wrong user/player, stale revision and unsupported single-item capability.
- [x] **VLR-17 · Destination adapter** (15, 16). Join `PlayerPort` snapshots, DB target lookup, progress, controls and conditional end action. P runs `play` with real saved cards, changed selections, delayed evidence and manual takeover. No policy code in adapters.

### Running application

- [x] **VLR-18 · Development host** (09, 11). Wrap `create_app`, own child lifespan, inject transport and restrict all settings and guided links per section 7. P claims over ASGI, connects to both peers and rejects poisoned inputs and environment.
- [x] **VLR-19 · Control access** (18). Implement CLI code exchange, room sessions, CSRF, Host, body limits, safe errors and readiness. P covers unauthenticated reads, expired streams, cross-origin actions and readiness before configuration.
- [x] **VLR-20 · Gateway and launch** (19, D). Add the isolated Compose file, dev build, TLS gateway, launcher `up/status/access/bootstrap/down` and certificate guide. D verifies a fresh claim, library discovery, secure cookie, no external route and safe failure on port collision.
- [x] **VLR-21 · Dynamic wiring** (14, 17, 18). Preserve empty port maps, reconcile saved reader and destination mappings and revoke retired adapters. P creates, updates and removes mappings after startup and while commands wait. No restart required.
- [x] **VLR-22 · Trusted ingress** (12, 21). Link subscriptions to scan, removal, disconnect, snapshot loss and feedback. P proves one entry path, provisioning suppression, muted cues, held reconnect, queued-scan invalidation and independent destinations.
- [x] **VLR-23 · Playback lifecycle** (22). Wire session observation to `Pipeline.ended`, intervention and lost ownership. Extend [combined journey](../../tests/test_playback_journey.py) with an independent world-driven test. P passes standby to verified bounded episode and delayed cancellation without direct state edits.
- [x] **VLR-24 · Control API** (19, 22). Implement snapshot, actions, cursor SSE and typed client contract. P checks deduplication, slow clients, gap recovery, target conflicts and advancing while a scan awaits readiness.
- [x] **VLR-25 · Correlated evidence** (23, 24). Connect Activity and optional observation hooks, parent requests and inspector projections. P checks two simultaneous chains, dropped evidence, redaction canaries and no false success on timeout.
- [x] **VLR-26 · Seed and reset** (09, 23, 24). Seed the family via real APIs and pairing, implement clean reset and application-only restart. P verifies fresh aliases, teardown, held props, surviving DB state and expired work across generations.
- [x] **VLR-27 · Persistence and cleanup** (20, 26, D). Add snapshot recovery, `--persist`, `restart-app`, `reset` and guarded `destroy`. D verifies retained down/up, process restart, incomplete writes, corrupt snapshots and protection of a foreign sentinel volume.
- [x] **VLR-28 · Separation gate** (20, 24, D). Extend distribution, build and image smoke tests for section 7. D compares production and dev entry points, unauthorised paths, network isolation, source parity and default driver absence. Repeat after UI builds.

### Interactive room

- [x] **VLR-29 · Separate frontend** (06). Add `frontend/room/` Vite entry, TypeScript scope, shared theme, style checks and stories. F builds both outputs independently, with simulation banner, Source code link and no room imports in the app.
- [x] **VLR-30 · Living room scene** (29). Build TV, console, Shield, remote, room switcher and compact second-room preview. F reviews stories in both themes for standby, disagreement, offline and long-title playback.
- [x] **VLR-31 · Card shelf and readers** (29). Build prop selection, reader slots, drag and button alternatives, lift, report, rescan, phone and write controls. F covers keyboard and touch equivalents, busy and unsupported slots and distinct feedback states.
- [x] **VLR-32 · Live controls** (24, 27, 30, 31, 41, B). Connect scene, HA, Plex, profiles, history, time, reset and error recovery. B performs a live tap, pause, advance, disconnect and clean reset with coherent cross-tab state.
- [x] **VLR-33 · Inspector and timeline** (25, 32, B). Add chain filters, source comparison, live follow and bounded rendering. B follows simultaneous taps through evidence, disconnect and stream resumption, with safe unknown and failure details.
- [x] **VLR-34 · Scenario workbench** (33, 40, B). Add preset selection, active injection indicators, record, review, import, export, step, replay and divergence view. B reproduces a saved failure, rejects unsafe import and clears a fault without stale UI.
- [x] **VLR-35 · Visual and access review** (34, 46, B). Capture the section 12 viewport matrix, inspect each composition and remediate. F and B repeat keyboard, touch, contrast, zoom and screenshot checks. Retain reviewed baselines and a findings log.

### Scenario engine and faults

- [x] **VLR-36 · Scenario schema** (06). Implement v1 JSON models, schema, alias validation, bounds and fixtures. P validates the section 9 example and rejects malformed, oversized, unknown and backwards input without side effects.
- [x] **VLR-37 · Fault rules** (12, 14, 17, 36). Attach phase-specific effects and counters to transports, services and actors. P distinguishes rejected, delayed and accepted-with-lost-response operations and tests expiry and cleanup.
- [x] **VLR-38 · Headless interpreter** (26, 37). Implement `run`, step, barriers, household intents, assertions, trace diff and in-process replay CLI. Expose it through the launcher when 20 is available. R runs `slow-wake` and `lost-plex-reply` twice, checks identical normalised evidence and detects a deliberate assertion failure.
- [x] **VLR-39 · Record and replay** (25, 38). Add semantic recording, safe export, import preview and incomplete recording warnings. R round-trips setup aliases, pairing, time, intervention and one failing run. P checks no raw identifiers or untrusted input escape.
- [x] **VLR-40 · Preset library** (39). Check in all 13 scenarios from section 9 and parameterise tests from the same files. R runs each twice and checks hit counts, negative assertions and fixture compatibility.

### Household journeys and resilience

- [x] **VLR-41 · Live browser harness** (20, 29, B). Serve the standalone shell under `/room/` without requiring device controls. Add `frontend/room/playwright.config.ts` and real TLS fixtures with separate browser contexts per run, two tabs and sanitised failure handling. B proves clean password setup, settings save and local-only navigation without request interception.
- [x] **VLR-42 · First installation to PDF** (09, 32, 41, B). Implement J1–J2 below via real Settings, Library, Cards, designer and Print. B inspects PDF bytes and revision status and verifies catalogue account scope.
- [x] **VLR-43 · End-to-end acceptance** (33, 42, B). Deliver the uninterrupted 15-step journey below plus film and series variants. B and P compare real Activity, bindings, cues, command order, bounded completion and persisted state after restart.
- [x] **VLR-44 · Playback policies** (38, 43, B). Implement J3–J4 with the shared scenarios, settings and Play on… controls. P, R and B verify exact offsets, grants, fallback, inheritance and explicit confirmation.
- [x] **VLR-45 · Reader and room boundaries** (38, 43, B). Implement J5–J6 including negative scans, phone retry, competing and independent players. P and B prove no unintended commands or cross-user effects.
- [x] **VLR-46 · Mobile and offline** (43, B). Implement J7–J8 on narrow Chromium and WebKit. B verifies pairing, playback, offline reprint, refresh, restart and accessible control alternatives across tabs.
- [x] **VLR-47 · Fault matrix** (38, 43). Parameterise R1–R3 below in pytest around the real pipeline. P and R verify command counts, attribution, binding integrity, reconnection and failure visibility.
- [x] **VLR-48 · Concurrency and recovery** (40, 45, 47). Implement R4–R6 with barriers, seeded permutations and repeated restarts. P and R preserve the first failing order and demonstrate no stale actions or unbounded grants.
- [x] **VLR-49 · Scale and soak** (48, D). Add the bounded extended profile, resource counters and large library cases. Run L twice. Compare memory, queued work, streams, runtime and replay stability against section 12.
- [x] **VLR-50 · Regression closure** (44–49, B). Triage every discrepancy as fixture, adapter or app. For each genuine defect isolate a failing case, fix the owning layer in a separate commit and rerun its unit, journey and adjacent negative checks. P, F, B and R must pass with no unexplained violations. Fix critical failures when first found.

### Delivery

- [x] **VLR-51 · Bounded CI** (28, 40, 43, 47, B). Add the section 13 smoke gate, failure artefacts and delivery-policy tests. Verify D, B and CI syntax, fail a local negative control and show the aggregate rejects failures and skips.
- [x] **VLR-52 · Developer guides** (35, 40, 49, B). Complete the guides, screenshots, hardware report, troubleshooting and evidence ledger in section 13. Check links, commands and filenames. Confirm every assertion has a test or a specific pending hardware entry.
- [ ] **VLR-53 · Independent review and rehearsal** (50–52, B). Perform the full review in section 13. Remediate, rebuild from a clean export, run P, F, D, B, R and L and repeat the quick start. Record limitations and reviewed evidence.
- [ ] **VLR-54 · Implementation PR** (53, G). Update the draft PR opened after the first implementation milestone, verify the branch, mark it ready for review, inspect required checks, correct failures and record the final head and result. No merge or promotion.

## 11. Dependency ordering and parallelisation opportunities

Follow the numbered dependencies, including forward references. Prefer 01–06 first. Then advance Plex (07–10), HA (11–12), readers (13–14), UI (29–31) or schema (36) as capacity permits. Converge on the host (18–20), destination (15–17), wiring (21–25) and real household (26–28). Run the browser harness (41) before wiring live controls (32). Together they unlock 42–46. Faults and replay (37–40) unlock 34, 44–45 and 47–49. Finish 35, 50–54 after their dependencies. The clean browser path and safety regressions gate delivery equally.

The lead owns shared contracts, `app.py`, pipeline integration, manifests, CI, handover, commits and verification. Use at most three concurrent specialists when useful. Assign one backend owner to fictional Plex and its tests, a second to HA and reader modules and their tests, and a UI owner to `frontend/room/` and its stories. Agree event models first. Serialise shared-file edits. QA and security review read-only, with the lead running checks and resolving findings. Reassign idle capacity to review or scenarios only with clear file ownership.

If Docker is blocked, continue pure models, ASGI, scenarios and component tests. If loopback sockets are blocked, exercise frame parsing and retain the socket check as pending. If browser images are unavailable, run P, F and headless cases. A conflict with mobile work leaves model and scenario work independent. Record blocked checks explicitly and return to them. Do not wait for devices.

## 12. Verification and acceptance criteria

### Continuous acceptance journey

Use a single clean run, the actual built household SPA, authenticated API, migrations, database and application services. No route fulfilment, seeded application rows or substituted business decisions. Keep a browser and a headless counterpart. Record the following checkpoints in order.

1. Launch clean. Verify unclaimed state and an empty local collection.
2. Claim using the local bootstrap flow, set a password, sign in and save defaults.
3. Connect fictional Plex and HA through Settings and check discovery.
4. Select the advertised server and libraries, save and refresh.
5. Browse films and series, search and page the fictional catalogue.
6. Create and customise cards with saved artwork and new revisions.
7. Download a real PDF, check layout and prove export alone leaves print state unchanged.
8. Save a programming reader first, start pairing and place a blank prop. Observe actual write, readback and verified binding. Lift it.
9. Configure the destination and playback readers with the intended profiles. Try promoting the writer to both roles.
10. Present the paired prop. Observe one fresh scan, then a held repeat.
11. Observe Shield and TV wake, input selection, launch and readiness in order.
12. Verify one matching playing session for the intended profile and item.
13. Observe progress, read and success cues, Activity and independent user history.
14. Advance through natural completion and the post-play period. Assert the configured episode limit and eligible end action.
15. Restart Beepcorn. Check settings, catalogue, revisions, queue, print flags, pairing, history and Activity. No restored lease, switch, ownership, command or timer. Require lift before a held card can act.

### Evidence matrix

Maintain this as the minimum coverage contract. In the implementation ledger add concrete test node IDs and scenario paths, last verified revision, command, result and remaining gap. For each J row run a headless integration test and representative Playwright paths, checking both visible state and server or world evidence. Parameterise the wider permutations headlessly. Include a browser case for each distinct user-facing recovery path. On R rows inspect the complete command and session trace, including transient starts, and the absence of forbidden side effects through the last relevant deadline.

| ID | Exercise | Required evidence |
| --- | --- | --- |
| J1 | First use, password, explicit auth-off, failed login, both fixture connections and invalid credentials | Locks, HTTPS and mutation guards hold, proper masking, no outbound traffic, discovery and saved selection persist |
| J2 | Individual film and series, batch, poster, upload, revision, queue, export, mark printed, pair before and after print | Correct local image and revision, measured PDF with nine-up A4 and Letter, no implicit print or pairing success |
| J3 | Film start/resume, series unfinished first, next unwatched in Plex order, exhausted default random without immediate repeat, least recent, stop, empty and missing episodes | Exact item and millisecond offset, no history clearing, no start on stop or absence, global and per-card overrides and return to inheritance |
| J4 | Pause/resume, ignore, restart, deliberate next, limits one and two including resumed items, leave/home/off, different content and Play on… | Preserved budget on controls, new bounded budget on next, one grant per item, confirmation scoped to candidate, reader, profile, destination and session, separate one-use web token |
| J5 | Repeated reports, deliberate lift, unknown ID, disabled physical card, blank and unpaired card, removed binding, writer and phone, replace, retry, cancel, expiry and batch | No play on provisioning or invalid input, unchanged binding until matching verification, exactly one advancement, truthful feedback and earlier verified links persist |
| J6 | Two readers on one TV, two rooms, multiple profiles, manual session, parent remote and unrelated server streams | Serialised shared effects, independent rooms progress, no cross-reader confirmation, no unintended interruption or profile crossover |
| J7 | Offline Plex, cached search and reprint, incomplete sync, rename, removal, changed art, return online | Old cache on failure, missing only after full sync, cards and frozen bytes unchanged, missing item cannot start |
| J8 | Mobile setup, picking and pairing, lift, confirming switch, Activity reconnect and browser reload across app restart | Real navigation, touch and keyboard usable, durable data survives and transient actions die |
| R1 | Plex offline, timeout before and after acceptance, delayed or wrong evidence, restricted or wrong user, vanished item during launch | No silent fallback, retry, speculative success or wrong-profile write. For deliberately contradictory evidence distinguish reported user from actual history. No ownership until verified |
| R2 | HA disconnect during hold or pairing, old snapshot, late, repeated or reordered tag and removal, unavailable entity, failed or corrupt write, late readback, feedback outage | One new subscription per stream, no stale scan, confirmation, binding or replay. A physical write may remain unmatched. No replay on cue failure |
| R3 | Shield slow or failed wake, wrong input, TV never ready, lost network, mixed availability, conflicting observations | Each missing command sent at most once, one deadline, unknown fails closed, unaffected room still works, no off after automatic wake |
| R4 | Simultaneous scans, rapid substitution, cross-reader and web races, disconnect during acknowledgement, settings or binding edit while queued | Test both release orders with explicit barriers. No duplicate commands, stale work, false confirmation or interruption from a resting card |
| R5 | Lost ownership, manual stop, surprise autoplay, duplicate completion, new playback or remote input during delayed action | No extra grant, no stale home/off, detect even brief injected overflow, revoke compromised capability and preserve unrelated playback |
| R6 | Restart mid-play, during confirmation, pairing, continuation or delayed off, repeated restarts, overnight and accelerated evening | Persist only durable state, zero restored authority, no replay, bounded tasks, subscriptions, queues and memory |

Test just before, exactly at and just after confirmation expiry (default 5 s, valid 1–300), lease expiry (300 s per verified step), preparation and command deadlines and end delay (0–86,400 s). Reject non-positive episode limits. Exercise tie ordering with cancelled work. Generate small seeded sequences of presents, repeats, removals, disconnects, remote actions and ends. Check invariant predicates after each transition against the independent command log. Use pytest parametrisation first. Add a reviewed test-only property library only if shrinking materially helps. Preserve minimal failures as named scenarios.

### Command key

Run from the repository root. Existing commands follow [CONTRIBUTING](../../CONTRIBUTING.md). Use affected paths while iterating and the full groups at integration gates. Add new Python sources to Pyright (append `dev/living_room` once present). Ensure pytest's normal collection stays bounded by putting soak and large runs behind deliberate launcher selection.

**P — Python and delivery.** Start with targeted `uv run --locked pytest -W error tests/test_playback_journey.py tests/test_pairing.py tests/test_playback_api.py`, then include `tests/living_room/` and affected existing modules.

```sh
uv sync --locked
uv run --locked python scripts/check-version.py
uv run --locked pytest -W error
uv run --locked ruff check
uv run --locked ruff format --check
uvx --from pyright==1.1.408 pyright --pythonpath .venv/bin/python src tests dev/living_room
uv build --no-sources
uv run --locked python scripts/check-production.py dist/*.whl
git diff --check
git diff --cached --check
```

**F — frontend.** Include room tests in Vitest, a separate room type check and build once available, and both themes in Storybook.

```sh
npm ci --prefix frontend
npm test --prefix frontend
npm run build --prefix frontend
npm run build-storybook --prefix frontend
```

**Existing visual checks (B).** Run after F, independently of the live room harness.

```sh
docker run --rm --shm-size=256m -v "$PWD/frontend:/work" -w /work \
  mcr.microsoft.com/playwright:v1.58.2-noble npm run test:visual
```

**D — container checks.** Use a clean source export and isolated resources. Run [browser smoke](../../scripts/smoke-browser.sh) after F. Keep simulated TLS smoke separate from actual HTTPS evidence.

```sh
docker compose config --quiet
docker build -t beepcorn:ci .
bash scripts/smoke-image.sh beepcorn:ci
bash scripts/smoke-browser.sh beepcorn:ci
```

**Room checks.** B includes the real two-tab suite, R the headless scenario runner and L the extended profile. `test` and `run` allocate disposable projects, never reuse the interactive household and clean up even on failure.

```sh
npm run build:room --prefix frontend
./scripts/living-room up
./scripts/living-room status
./scripts/living-room restart-app
./scripts/living-room reset --fixture clean
./scripts/living-room down
./scripts/living-room run slow-wake --seed 27
./scripts/living-room run --all --repeat 2
./scripts/living-room test --browser --suite smoke
./scripts/living-room test --browser --suite full --repeat 3
./scripts/living-room test --suite resilience --seed 27 --repeat 2
```

- **B.** Use the CI-pinned Playwright image, one isolated app and browser pair per worker or one serial worker, a fresh context per test, actual HTTPS and two pages. No `page.route` substitutions. Wait for roles, response predicates and event cursors. Capture reviewed 390 × 844 and 1440 × 1000 light and dark baselines with frozen world time, deterministic imagery and loaded fonts. Also inspect 320 px narrow, 768 px tablet, landscape, 200% zoom and touch WebKit in both themes. Review idle, held, writing, playing, failure, inspector, reset and modal states. Check overflow, clipping, focus order and return, contrast, keyboard, touch, reduced motion and screen reader announcements. Remediate and recapture before accepting diffs.
- **R.** Before 40, run only the scenarios created in the slice using the in-process interpreter. After 40 include every preset. Replay from clean state twice and compare normalised evidence. Require stable outcomes and causal order per chain. For genuinely independent concurrent chains compare effects per destination. Fail on leaked subscriptions, tasks or required rules left unused.
- **L.** Include the full fault matrix, 10,000-title refresh, 24 virtual hours, at least 1,000 interactions across two rooms and 20 restarts, using bounded batches and a 15-minute real limit per run initially. Record platform, cold start, time to ready, refresh duration, event backlog, peak RSS and CPU, open tasks and sockets before and after. Require no unbounded growth, deadlocks or leaked work. Establish a measured budget on the reference runner and investigate regressions before changing thresholds.

## 13. CI and delivery strategy

1. Keep [CI](../../.github/workflows/ci.yml) read-only on PRs. Run focused deterministic Python contracts under backend and build the room under frontend. Add one bounded read-only room job on Ubuntu with a 15-minute initial limit, pinned actions and browser digest, no secrets, no publishing and unconditional cleanup. Include isolation, clean claim to paired episode, held reconnect, ambiguous start, delayed cancellation and one replay. Set a measured smaller smoke budget after rehearsal. Keep the full repeated browser matrix and L local or explicitly triggered.
2. Update `required.needs`, the existing five-result count in `CI required` and [test_gate](../../tests/test_delivery.py) together for six jobs. Test missing, failed, skipped and cancelled room results. Retain promotion-source checks, release environment and token boundary, version consistency, audit, protected sync and [verified multi-platform build](../../.github/workflows/release-dry-run.yml). No release workflow changes to run a simulator. Run `actionlint`, `shellcheck scripts/living-room` for the Bash launcher, `bash scripts/audit.sh` with registry access and delivery tests. Verify source equality for amd64 and arm64 in existing CI.
3. On failure save only allowlisted JSON events, fixture revision, seed, failing step, safe state deltas, version, browser and reproduction command. Include scrubbed Playwright screenshots and reviewed trace excerpts where safe. Disable raw traces, videos, HTML and input logs in credential or tag steps. Never upload DBs, session storage, raw requests or private artefacts. Plant synthetic canaries and verify exclusion before upload. Use short retention (at most seven days). Keep simulator reports separate from existing visual uploads.
4. During implementation add a short introduction and link in [README](../../README.md) and point [contributors](../../CONTRIBUTING.md) to a dedicated `docs/development/living-room/` guide. Cover prerequisites, first two tabs, claim, trust, optional proxy, interactive controls with representative reviewed screenshots and alt text, architecture, adapter extension and conformance, scenario authoring and replay, injection reference, tests, diagnostics, recovery, reset, cleanup, coverage matrix and hardware readiness. Update API or architecture docs for changed real contracts. Validate links, anchors and all commands against a clean checkout, including trust removal and teardown.
5. Review for duplicated decisions, production leakage, unnecessary dependencies, egress, authentication, privacy, access and responsive layout, test quality, determinism, documentation accuracy, source and licence compliance, resource use and first-clone usability. Assign read-only independent QA and security review. Resolve substantiated findings, add regressions and repeat affected checks. Rehearse fresh start through teardown twice, including a retained restart. Require three consecutive clean principal browser passes without hidden retries.
6. Commit coherent slices with Conventional Commits, e.g. `test: reproduce a held scan across reconnect`, `fix: invalidate stale destination observations`, `feat: show virtual reader feedback`. Push regularly to `origin/feat/virtual-living-room`. Fetch and inspect divergence first. Never rewrite history or overwrite other work. After the first implementation milestone use `gh pr create --draft --base develop --head feat/virtual-living-room` with a Conventional Commit title, scope, evidence, screenshots, limitations and hardware disclaimer. Watch `gh pr checks --required --watch`, inspect failing logs, correct and rerun until the latest head passes. If blocked, record the exact check. No direct stable pushes, merging, tags, publication, branch protection changes or CI bypasses.

## 14. Risks, assumptions and unresolved questions

| Risk or ambiguity | Working decision and check |
| --- | --- |
| A model validates its own answers | Keep commands, physical effects, app decisions and delayed observations separate. Cross-check with independent assertions, malformed frames and future reviewed examples. A successful HTTP response alone proves nothing about playback. |
| No disabled field on [CardView](../../src/beepcorn/cards.py) | Treat a disabled virtual NFC card as a deactivated prop with no readable payload. Also test a previously paired tag whose binding is no longer present and a saved unpaired card. Unpaired designs can still use Play on… under current rules. A persistent household disable switch would be a separate product decision. |
| Browser trust or optional proxy varies by host | Rehearse local TLS on supported developer systems and document platform-specific trust. Prove private socket permissions, streaming and scheme handling early. Report untested proxy variants. |
| Real timing or inconsistent snapshots undermine replay | Enumerate remaining real watchdogs. Keep virtual effects inside them, simulate protocol timeouts explicitly and test races with barriers. Show confidence loss. Never invent a matching session. |
| Long feature branch and changing mobile UI | Recheck develop and PRs before touching shared files. Keep the separate entry, use updated primitives when available and rerun overlapping cases. Record base changes without rewriting commits. |
| Scope expands into product work | Keep unrelated SPEC gaps such as catalogue genre filtering separate. Fix only demonstrated blockers and safety defects here. If real profile switching, safe removal or autoplay containment cannot be proven, retain disabled capability and seek a product decision at the hardware gate. |

No unresolved decision blocks simulated work once implementation is authorised.

## 15. Hardware verification boundaries

All entries remain **unverified on hardware**. Preserve the [device checks](../../ARCHITECTURE.md#hardware-checks-before-claiming-support) and [integration status](../using-beepcorn.md#integration-status). Maintain a separate report with date, environment, exact versions, setup, authorised operator, redacted evidence, result, limitation and next check. Only later explicit permission allows real services, test accounts, disposable tags or viewing history. Never use another person's history.

| Existing IDs | Separate evidence still required |
| --- | --- |
| 02–04, 14–17, 19, 33 | Live token and guided authorisation, server identity, Home and restricted visibility, catalogue paging, refresh and artwork compatibility. On an awake and cold Shield test another active profile and PIN restriction, actual selected user, session correlation, correct progress after stop and unchanged other histories. No silent fallback. |
| 05, 08, 24–28, 38, 45 | With a dedicated test profile and short items, test limits 1 and 2, autoplay on and off, resumed items, natural end, near-end and manual stop through the full post-play interval. Even a brief extra start fails. Establish the necessary queue guarantee or documented client constraint. |
| 06–08, 21, 34 | Live HA auth, registry, entity capabilities, reconnect, subscription, service and timing observations. Verify off, already on, wrong input, slow network, wake source, launch, app readiness, unrelated playback, idle revisions and cancellation after state loss or intervention. |
| 09–10, 22–23, 37 | Capture Apollo held, repeated, lifted, changed and reconnected tags. Confirm actual presence sensor, UUID URL write/readback, failed and wrong-tag writes, generic phone compatibility, interruption, native cues, duplicate sound, mute and volume control. |
| 40–42, 45–46 | Actual-size calibration rulers, measured insert, printer alignment and pouch seal clearance. Rehearse clean household setup, print, cut, pair, real standby tap, profile, repeat suppression, confirmation, shared readers, limits, power policy and usability. |

Record client versions separately for Shield, Android TV and Google TV. A simulator pass cannot close physical 45 or 46, enable a driver or authorise release 48. Keep release dry-run and publishing evidence separate.

## 16. Final completion checklist

These are implementation gates. Leave unchecked until supported by evidence.

- [x] A fresh checkout launches with one documented command. Clean and family modes, readiness, persistent restart, reset and teardown are rehearsed.
- [x] Both tabs work against the real app. Every virtual device, profile, card, time control and injected failure is interactive and observable.
- [x] The complete journey, J1–J8 and R1–R6 pass with positive and negative evidence, deterministic replay, recording and regression examples.
- [x] Production has no simulator runtime, routes, test authentication or enabled hardware capability. Isolation, privacy, source and licensing checks pass.
- [x] Both themes and desktop, tablet and mobile interactions have been visually reviewed, corrected and rechecked.
- [ ] Existing checks, new suites, repeated passes, resource checks and independent reviews are complete. Remaining hardware evidence is explicitly pending in accurate guides.
- [ ] All intended changes are committed and pushed. A clear implementation PR targets develop and required CI passes at the recorded head. No merge or publication.

## 17. Persistent implementation progress tracker

**In progress** · 52 of 54 complete. Next **VLR-53**. See the [evidence ledger](living-room-evidence.md), [milestones](#10-detailed-implementation-milestones) and [handover](../../PROGRESS.md).

VLR-03 follow-up corrected millisecond rounding at the seconds interface. See `test_milliseconds_survive_seconds_round_trip`.
VLR-09 integration separated playback-only timer counts from the scheduled catalogue test.

| Track | IDs | State | Next or blocker |
| --- | --- | --- | --- |
| Foundation | 01–06 | 6 complete | Done |
| External world | 07–17 | 07, 08, 09, 10, 11, 12, 13, 14, 15, 16, 17 complete | Done |
| Running app | 18–28 | 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28 complete | Done |
| Interactive room | 29–35 | 29, 30, 31, 32, 33, 34, 35 complete | Done |
| Scenarios | 36–40 | 36, 37, 38, 39, 40 complete | Done |
| Journeys and resilience | 41–50 | 41, 42, 43, 44, 45, 46, 47, 48, 49, 50 complete | Done |
| Delivery | 51–54 | 51, 52 complete | 53, 54 |

After each meaningful slice, tick only verified items, update the count, next ready IDs and blockers, and append a dated handover. Include scope, files, decisions, actual commands and results, failures and fixes, review findings, residual risks, exact outstanding hardware checks and one self-contained continuation prompt. Link evidence to the tested revision or commit subject. Keep partially finished work unticked and list safe next steps. If the implementation goal authorises consecutive milestones, continue through the dependency graph, including independent work when blocked. Otherwise follow the one-slice agreement.

**Continuation prompt for the implementation goal**

> Read PROGRESS.md first, then AGENTS.md and docs/development/virtual-living-room.md including the tracker and linked contracts. Verify that the active goal authorises implementation and consecutive milestones. Inspect the working tree, origin/develop, feat/virtual-living-room and open PRs. Preserve unrelated work. Resume the first ready unchecked VLR slice, splitting it if needed. Run and record its checks, update both progress records, commit and push focused changes to the feature branch. Continue within the authorised goal. Keep simulation isolated and hardware evidence pending. Keep the implementation PR to develop in draft until VLR-54. Never merge, publish or contact household services.
