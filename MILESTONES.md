# Delivery plan

Follow the [HA control plan](docs/development/ha-control.md) for the private beta scope. See the [hardware report](docs/development/living-room/hardware.md) for outstanding acceptance checks. The first playback check needs an awake Shield and a matching active test session.

Each row describes a milestone. A session can cover multiple milestones, and a milestone can span multiple sessions. Each row requires its own tests and a progress entry. Numbers are identifiers. Dependencies indicate what must exist first. Simulated contracts unblock development while live checks remain pending. Release requires passing device checks.

| ID | Needs | Scope and exit check |
|---|---|---|
| 01 | – | Declare AGPL-3.0-only in package metadata. Minimal Python package, FastAPI health endpoint, pytest and lint. Clean checkout runs one documented command and returns healthy without devices. |
| 02 | 01 | Read-only Plex probe using env token. Resolve server, profiles, target visibility and observed sessions. Test missing token and redaction. |
| 03 | 02,06 | HA Plex playback probe on awake Shield. Record matching session, user and item from a controlled test or mark live portion pending. |
| 04 | 03 | Test HA user targeting from another profile. Prove correct history attribution and refusal on user mismatch. Record limitations. |
| 05 | 03 | Probe queue limits 1 and 2 on Shield. Record post-play and manual-stop matrix. Reject overflow. |
| 06 | 01 | HA socket client. Fake server tests for auth failure, state discovery, reconnect and one subscription after reconnect. |
| 07 | 06 | Android TV power/input/launch probe. Verify order, readiness timeout and already-on behaviour. |
| 08 | 04,05,07 | One test command from sleeping Shield to verified single episode. Record real result and unresolved device decisions. |
| 09 | 06 | Normalise HA tag events and test an iPhone scanner independently of Apollo. Capture held vs repeated taps on Apollo. Fixture tests prove no double action. |
| 10 | 09 | Apollo write and readback probe. Verify chosen ID survives including on a phone-written tag. Record supported feedback controls. |
| 11 | 01 | SQLite foundation and Alembic. Fresh migration, restart persistence and local volume tests. |
| 12 | 11 | Typed settings, secret redaction and env locks. API rejects edits to locked fields. |
| 13 | 12 | One-time bootstrap, local login, explicit auth-off, logout and request protection. Test unclaimed, expired and disabled modes. |
| 14 | 02,13 | Plex token onboarding and profile/library discovery API. Test invalid, revoked and restricted tokens. |
| 15 | 14 | Guided Plex sign-in API. Test completion, denial, expiry and cancellation. |
| 16 | 14 | Catalogue sync and search API. Confirm repeat sync idempotence, missing flags and interrupted sync safety. |
| 17 | 16 | Scheduled sync, manual refresh, no overlap. Confirm cached queries work offline. |
| 18 | 11 | Card and design revision models, CRUD and batch selection API. Test film and series targets, overrides and independent print state. |
| 19 | 18,16 | Artwork selection and upload. Keep chosen image only, reject invalid files and prove offline reprint after Plex art changes. |
| 20 | 11 | Activity log, filtering and retention. Test redaction, purge boundary and reconnectable live stream. |
| 21 | 06,12 | Reader roles, destination and profile persistence. Validate incomplete configurations and shared players. |
| 22 | 09,18,21 | Pairing state machine, exclusive lease and tag uniqueness. Verify cancellation, timeout and playback suppression. |
| 23 | 10,22 | Apollo writer and phone workflow. Test wrong tag, replacement, disconnect and batch advancing once. |
| 24 | 18 | Pure media selector. Fixture tests for film offsets, TV resume, unwatched ordering, exhaustion, one episode and overrides. |
| 25 | 21,24 | Scan dispatcher with fake clock. Test same-card actions, different-card confirmation, expiry and simultaneous readers. |
| 26 | 03,07,25 | Playback orchestrator behind proven adapters. Exercise cold start, wrong profile, timeout and session validation. |
| 27 | 05,26 | Budgeted episode sessions and owned end actions. Test manual stop, delayed off cancellation and intervention. |
| 28 | 20,23,26 | Wire scans, web play and feedback to one HA command pipeline. Remove obsolete control paths. Verify success and failure cues, no duplicate playback. |
| 29 | 01 | React TS, Storybook, token mapping and theme switch. Test system preference, manual override and persistence. |
| 30 | 29 | Shared controls, labelled states, navigation and page templates. Include a visible Source code link in the shared shell, including sign-in. Stories in both themes. Lint against styling drift. |
| 31 | 30 | Reference collection with fixture posters, shared tile and search. Review desktop/mobile and dark/light screenshots before extending. |
| 32 | 13,30 | Bootstrap and auth screens. Test setup once, explicit disable, sign-in and logout. |
| 33 | 15,32 | Plex wizard for both auth paths, server and libraries. Test retry and token masking. |
| 34 | 21,32 | HA wizard and reader settings. Verify programming-only and dual-role flows, connection checks and env locks. |
| 35 | 17,18,31 | Live collection and library browser. Test filters, offline view, batch creation and empty state. |
| 36 | 19,35 | Card design form and three versioned template presets. Test preview, artwork selection and preference persistence. |
| 37 | 23,35 | Pairing wizard with reader choice, phone instructions and artwork. Test cancel, mismatch, retry and next card. |
| 38 | 28,35 | Playback settings and card overrides. Exercise Play on… confirmation, per-reader profile and end controls. |
| 39 | 20,30 | Activity screen with live updates and retention controls. Verify filtering, reconnection and mobile layout. |
| 40 | 01 | Pure sheet geometry. Test A4 and Letter nine-up example, inch conversion, rotation, custom media and impossible sizes. |
| 41 | 19,40 | Versioned PDF renderer and calibration. Compare measured output, cut marks, pagination and repeat print from frozen assets. |
| 42 | 36,41 | Print queue, saved settings and sheet preview. Match PDF coordinates, mark printed separately and test either order. |
| 43 | 29,11 | Single non-root multi-stage Docker image, Compose and /data. Bundle LICENSE and matching source archive per LICENSING.md. Test static routes, restart and upgrade migration. |
| 44 | 31,43 | GitHub Actions CI for backend, frontend, lint, stories, visual diffs and image smoke. Prove regressions fail. |
| 45 | 08,28,37,38 | Physical tap acceptance on Shield. Verify from standby, profile, episode limits, repeat scans, switch confirmation and power policy. |
| 46 | 33–39,42,43 | Clean-install walkthrough, print and pair a real card. Document setup, device matrix, troubleshooting and screenshots. |
| 47 | 44 | Prepare semantic tag release workflow for GHCR. Check source, revision and licence labels against the source archive. Dry-run builds both architectures, verifies manifest and keeps untrusted PRs read-only. |
| 48 | 45–47 | With publication approval, publish matching source and versioned GHCR image. Verify public pull, both platforms, clean install, unauthenticated source download, licence notices and release notes. |

If hardware is unavailable after 02, proceed with 06 or 11. UI work can begin at 29 after 01. Keep unsupported behaviours explicit, never quietly drop an acceptance criterion.
