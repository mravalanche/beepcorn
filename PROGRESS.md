# Session handover

## Milestone 01 · 2026-12-26 · complete

- Added the uv-managed Python package (`pyproject.toml`, `uv.lock`, `src/beepcorn/`), a FastAPI liveness endpoint at `GET /health`, and AGPL-3.0-only package metadata. Added in-process HTTP tests in `tests/test_health.py`, local commands in `README.md` and ignores for generated files in `.gitignore`.
- Verified from a fresh source copy with Python 3.12.16 and a cached dependency download. `uv run --locked pytest` passed both cases (GET returns 200 with `{"status":"ok"}`; POST returns 405). `uv run --locked ruff check` and `uv run --locked ruff format --check` passed. `uv build --no-sources` built the source distribution and wheel. The wheel contains the licence file and the expected SPDX expression.
- A localhost Uvicorn smoke test returned HTTP 200 with the expected JSON. The initial threaded test client stalled in the sandbox, so the tests use HTTPX's in-process ASGI transport. The sandbox also required approved execution for dependency downloads and the localhost smoke test.
- Hardware is unavailable. Plex profile and session attribution, Shield wake/input and episode limits, and Apollo tag removal and write/readback all remain unverified. Next ready milestone is 11, which uses a temporary local SQLite database and requires no external services.

## Milestones 11–13 · 2026-12-26 · complete

- **11.** Added the SQLite engine and three packaged Alembic revisions. Startup applies migrations and `python -m beepcorn.db` can apply them explicitly. `BEEPCORN_DATA_DIR` selects the persistent directory. The DB enforces foreign keys, hides SQL parameters, and on POSIX requires an owner-only regular database file and a data directory inaccessible to other users for writing.
- **12.** Added typed Home Assistant URL and token settings. Environment overrides are validated at startup, show their variable names in the settings API and lock affected fields. A PATCH touching any locked field saves no changes. The API returns whether a token is configured. The stored value remains available after removal of an environment override.
- **13.** Added the local one-time bootstrap CLI, explicit password or auth-off setup, Argon2id login, persistent expiring sessions and logout revocation. Protected requests require HTTPS and mutations require the same-origin request header. Password work has a concurrency cap and a per-source retry window. Documented API use, storage permissions and TLS/proxy assumptions in `README.md`.
- **Verification.** From a clean staged source export on Python 3.12.16, `uv run --locked pytest -W error` passed 15 tests, including baseline upgrade with existing rows, fresh migration and process restart, foreign keys, filesystem permissions, configuration locks and redaction, bootstrap races and expiry, auth-off, password throttling, and login continuity and logout across restart. `uv run --locked ruff check`, `uv run --locked ruff format --check`, `uvx --from pyright pyright --pythonpath "$PWD/.venv/bin/python" src tests` and `git diff --cached --check` passed. `uv build --no-sources` built both packages. The installed wheel applied all migrations and issued a bootstrap secret outside the source tree. Its licence file and AGPL-3.0-only metadata were checked.
- **Review and limitations.** Independent defensive review identified missing password throttling and overly permissive data directories. Both now have regression coverage. An early check found a fixture inherited permissive directory permissions and another found a deprecated SQLAlchemy call. Both were corrected. Pyright import discovery and the threaded HTTP tests required approved execution in this sandbox. No devices or live services were used, and container volume checks remain part of 43. Hardware evidence listed in 01 remains pending.

## Milestone 06 · 2026-12-26 · complete with fake-server evidence

- Added `src/beepcorn/home_assistant.py` and the locked `websockets` dependency (BSD-3-Clause metadata verified). The read-only client uses the typed settings, authenticates over the configured WebSocket, and uses one entity subscription per connection for the initial snapshot and subsequent state and removal updates. It signals disconnects, retries transient failures with capped jitter and a finite retry budget, and emits a replacement snapshot after reconnecting.
- The client rejects redirects, suppresses frame logs that could carry tokens and reports redacted failures. The consumer must discard old state after a disconnect or terminal error. The adapter is started explicitly by its caller. Registry mapping, tag events and service actions belong to later slices. The `README.md` describes HTTPS behavior, adapter lifecycle and the fake-server command.
- Independent review flagged unknown state frames and clarified stale-state handling. The client now rejects unrecognised envelopes. The first reconnect test exposed an abnormal close code on iterator shutdown, which was corrected and verified as a normal WebSocket close.
- Verified from a clean staged source export on Python 3.12.16. `uv run --locked pytest -W error` passed all 23 tests, including eight Home Assistant cases. `uv run --locked ruff check`, `uv run --locked ruff format --check`, `uvx --offline --from pyright pyright --pythonpath "$PWD/.venv/bin/python" src tests` and `git diff --cached --check` passed. `uv build --no-sources` produced both packages. Wheel inspection confirmed the adapter and AGPL metadata. Loopback sockets and worker-thread tests required approved execution in this sandbox.
- Committed the project handoff documents and design tokens separately. The private reference boards remain local and are ignored by Git. Live Home Assistant authentication, state discovery and reconnect remain unverified, alongside the Shield and Apollo checks already listed. Next ready milestone is 21.

## Milestone 18 · 2026-12-26 · complete

- Added the protected Cards API, migration `0004`, and the shared playback policy types. Cards retain an immutable film or series reference and title snapshot, optional playback overrides and ordered design history. Single creation and atomic batches start with revision one. Print state is explicit and belongs to a revision, so editing a design does not mark the new revision printed.
- Verified 27 tests from a clean staged export on Python 3.12.16 with `uv run --locked pytest -W error`. The four Cards API scenarios cover lifecycle and restart, input validation and ordered batch selection, rollback on a failed write, and concurrent revision appends. The migration test upgrades a revision `0003` database and checks that saved settings and auth mode survive. Ruff lint and format checks, Pyright, `uv build --no-sources` and the staged diff check passed.
- Independent review identified a template-version boundary. The API now accepts version 1 for each preset, with a regression for an unsupported version. Templates are metadata here. Artwork, rendering, pairing and live catalogue discovery remain later milestones. Next in this group is 21.

## Milestone 21 · 2026-12-26 · complete with local fixtures

- Added migration `0005` and protected reader and playback destination routes. Programming-only readers carry no playback configuration. Playback and dual-role readers require a saved destination and profile reference. The database permits different readers and profiles to share a destination, prevents duplicate HA devices and player destinations, and prevents deleting a destination while a reader uses it.
- Verified 30 tests from a clean staged export with `uv run --locked pytest -W error`. Reader tests cover protected routes, missing or invalid configuration, duplicate devices and players, shared destinations and different profiles across restart, and unassignment before deletion. Ruff lint and format checks, Pyright, `uv build --no-sources` and the staged diff check passed.
- The input records Home Assistant device/entity identifiers and Plex profile references. Live discovery, capability checks and device operations remain pending. Next in this group is 24.

## Milestone 24 · 2026-12-26 · complete with progress fixtures

- Added the pure media selector. Given one profile's progress, film policy and card overrides choose a start or resume offset. Series selection resumes an unfinished episode first, then follows Plex order for unwatched episodes, then applies stop, least-recently-watched or random exhaustion policy. Random selection excludes the last played episode when another option exists. The result selects one episode and reports the session budget including that episode.
- Verified 41 tests from a clean staged export with `uv run --locked pytest -W error`. The ten selector tests cover offsets, ordering, exhausted and empty series, repeat avoidance, invalid progress and chooser results, and budget inheritance. The integration test reloads a saved card after restart and passes its overrides through the selector. Ruff lint and format checks, Pyright, `uv build --no-sources` and the staged diff check passed. The installed wheel loaded all three playback foundation modules and applied migration `0005` to a fresh database outside the checkout.
- Independent read-only review checked selector behavior, reader constraints and card persistence. No live Home Assistant, Plex, Android TV or NFC devices were used. Milestones 18, 21 and 24 each have a local commit. The next hardware-free slice is 25.

## Milestone 40 · 2026-12-26 · complete

- Added pure sheet geometry for A4, A3, US Letter, Legal and custom paper. It converts imperial lengths exactly, chooses the largest uniform grid across allowed orientations and rotations, and yields unscaled placements in millimetres. Both A4 and Letter fit nine 58 × 87 mm inserts at the specified margins and gaps. An impossible fit returns zero placements.
- Clean staged export passed 58 tests using `uv run --locked pytest -W error`, including 17 geometry cases. Ruff, Pyright, the package build and the staged diff check passed. Printer calibration and PDF rendering belong to milestone 41.

## Milestone 25 · 2026-12-26 · complete with simulated scans

- Added the per-destination scan dispatcher and typed playback intents. It suppresses held tags and only submits a switch after the same candidate is lifted and presented again by the same reader, within the window and against the same observed session revision. Simultaneous readers that share a destination serialize observation and submission.
- Clean staged export passed 72 tests using `uv run --locked pytest -W error`, including 14 dispatcher cases. The suite covers timeout boundaries, competing candidates and readers, same-card settings and budget preservation, and failures without replay. Ruff, Pyright, the package build and the staged diff check passed. Real reader presence and playback behavior remain pending.

## Milestone 20 · 2026-12-26 · complete

- Added activity migration `0006`, protected filtered history and reconnectable SSE, and persisted retention. Card, design, print, reader, destination and settings edits record allowlisted details within their write transaction. A stream checks access on each batch and resumes from the last event ID. Startup and hourly cleanup use the persisted cutoff.
- Clean staged export passed 78 tests using `uv run --locked pytest -W error`, including six activity cases for production event writers, redaction, filtering, paging, retention and SSE replay. The initial SSE test let the fixture count chunks delivered after its simulated disconnect. The fixture now stops consuming at disconnect. Ruff, Pyright, the package build and the staged diff check passed.

## Milestone 29 · 2026-12-26 · complete

- Added the React/TypeScript/Vite frontend, locked npm dependencies, Tailwind semantic colours, and Storybook with both themes. The theme maps the checked-in design tokens to CSS variables, follows the system when requested and persists an explicit override. Bundled DM Sans and Fredoka include their SIL Open Font License notices.
- A clean staged export passed offline `npm ci`, three `npm test` cases, `npm run build` (including TypeScript) and `npm run build-storybook`. Both font notices reached the build output. Storybook reported a large preview-only bundle. The shared shell and actual screens follow in 30–32 and 39.

## Milestone 43 · 2026-12-27 · complete

- Added a multi-stage Docker image and loopback-bound Compose service with a named `/data` volume. FastAPI serves the frontend, public source archive and licence from configured build artifacts. The build context excludes private reference boards and runtime data.
- Local Docker build and Compose validation passed. An isolated container ran as UID 10001 and served the SPA, licence notices and source archive without authentication. A named volume seeded at revision 0005 upgraded to 0006 and retained its settings on restart. The backend passed 79 tests, Ruff, Pyright and the staged diff check.

## Milestone 30 · 2026-12-27 · complete

- Integrated the shared application shell, navigation, original vector mascot, controls, status labels and page templates. The shell exposes the Source code link on both app and sign-in pages. Added light and dark stories and style-policy checks.
- The clean staged export passed 15 frontend tests, the TypeScript/Vite build and the Storybook build. The initial integration build found a missing required page child and passed after correction.

## Milestone 32 · 2026-12-27 · complete

- Wired the shared shell to setup, password sign-in, explicit auth-off and sign-out using the same-origin HTTPS API. The locked shell preserves theme selection and source access. Credentials remain in form state until submission.
- A clean staged export passed 23 frontend tests, including eight auth tests, plus the TypeScript/Vite and Storybook builds. Auth tests use fixtures and cover setup, explicit disable, invalid status and plaintext refusal, and sign-in and logout.

## Milestone 39 · 2026-12-27 · complete

- Integrated the protected Activity page with filters, paged history, live updates and reconnect state, and editable retention. The page uses the existing activity and reader APIs. Light and dark stories use fixture transport.
- The clean staged export passed 28 frontend tests, including five Activity tests for filters, reconnect behavior, and retention. TypeScript/Vite and Storybook builds passed. Chromium in the Playwright container rendered both themes at 390 and 1440 px without horizontal overflow.

## Milestone 31 · 2026-12-27 · complete

- Added a searchable Storybook reference collection with six original poster fixtures and independent genre, pairing and print filters. It uses the shared poster grid. The generated atlas and prompt are recorded in the design guidance.
- The clean staged export passed 31 frontend tests, TypeScript/Vite and Storybook. Headless Chromium in the Playwright container rendered and captured both themes at 390 and 1440 px. The layout showed two and four columns respectively with no horizontal overflow. Review found a clipped filter label, which was shortened and rechecked. The reference collection remains a fixture while live collection work is pending.

## Milestone 44 · 2026-12-27 · complete

- Added read-only GitHub Actions CI for Python tests and checks, frontend tests and builds, Storybook screenshot comparisons in pinned Chromium, and a non-root container smoke test. CI uploads screenshot differences on failure.
- Ran the checks locally from a staged export. All 79 backend tests, 31 frontend tests and four screenshot comparisons passed. A deliberate grayscale change failed the mobile screenshot test with 13,118 changed pixels. The first image smoke detected installed frontend dependencies in the source archive. Updated the build context exclusions and repeated the smoke with fixture build outputs and runtime files present. The rebuilt image passed. GitHub-hosted execution remains pending because the commits are local.

## Milestone 34 · 2026-12-27 · complete with fixtures

- Integrated Home Assistant and reader settings. The screen respects environment locks, keeps the saved token private, and allows manual or discovered Home Assistant references for programming and playback roles. An explicit check connects to saved settings and returns only device names and identifiers, and entity identifiers.
- Clean staged export passed 81 backend and 36 frontend tests, Ruff, Pyright, Python package, Vite and Storybook builds, and all four Chromium visual checks. The new fake-server cases verify authentication, device and entity discovery, redaction and the request guard. Live Home Assistant and device capabilities remain unverified.

## Milestone 47 · 2026-12-27 · complete as a dry run

- Added a manual read-only release dry-run workflow that resolves an existing semantic tag to an immutable Git archive and builds a local OCI image index for amd64 and arm64. BuildKit uses native builder stages and locked target wheels, so it can assemble both runtimes without emulation.
- The local two-platform build passed manifest, revision, version, licence, corresponding source checksum and native dependency architecture checks. A deliberately wrong version was rejected. The native amd64 image passed the source and runtime smoke check. Ruff, Pyright and workflow syntax checks passed. No arm64 runtime, hosted workflow or publication was exercised.

## Milestone 02 · 2026-12-28 · complete with mocked Plex responses

- Finished the read-only CLI in `src/beepcorn/plex_probe.py` and documented it in `README.md`. It resolves the account profile, Plex Home profiles and the selected server. It checks target visibility only for the token's profile and reports an active-session count. It requires an advertised HTTPS origin and checks server identity before sending the server token. HTTPX moved from development to runtime dependencies. Its installed BSD-3-Clause notice was checked.
- `uv run --offline --locked pytest -W error` passed 106 tests, including 25 probe cases for request methods and token scope, profile mismatch, missing or denied credentials, redirects, malformed responses and redaction. Ruff lint and formatting, Pyright and the diff check passed.
- `uv build --offline --no-sources` produced the source distribution and wheel from a clean source copy. Ad hoc offline pip resolution lacked cached index data. An isolated runtime populated by `uv sync --locked --offline --no-dev --no-install-project` accepted the wheel and reported a missing token without network access. The wheel includes the probe, HTTPX dependency and AGPL metadata.
- Live Plex cloud and server compatibility remain unverified. Use a dedicated profile and redacted observations to confirm real resource discovery, profile IDs, item visibility and session count. The Shield session, profile attribution and watching limits still need separate device checks.

## Milestone 14 · 2026-12-28 · complete with mocked Plex responses

- Added protected Plex discovery and configuration routes. Preview reads profile IDs, Plex Home membership, advertised HTTPS servers and accessible film or series libraries. Saving validates the selection again and uses a settings revision to reject concurrent overwrites. The environment token locks replacements. SQLite migration 0007 stores the client ID, token and validated selection.
- The service and CLI share credential-scoped requests with redirects disabled. The server's identity is checked before the server token is sent. Responses omit tokens and HTTP Core debug traces are suppressed at startup.
- The full backend suite passed 113 tests with `uv run --offline --locked pytest -W error`. Ruff lint and formatting, Pyright and `git diff --check` passed. `uv build --offline --no-sources` built both archives. The source archive excluded caches and the wheel contained the adapter, routes and migration. The sandboxed pytest run stalled and sandboxed Pyright could not resolve imports. Both passed with automatic approval for the local checks.
- Live Plex onboarding and library visibility for owner and restricted accounts remain unverified.

## Milestone 15 · 2026-12-28 · complete with mocked Plex responses

- Added protected routes for PIN creation, polling and cancellation. One in-memory attempt is scoped to the initiating local session and uses a monotonic expiry. An authorized attempt becomes a credential for discovery and library selection. A successful settings save consumes it and persists the token using the existing transaction.
- `uv run --offline --locked pytest -W error` passed 117 tests. The first full run found separate clocks for creation and expiry. Both now use the same clock and the expiry test advances it deterministically. Ruff lint and formatting, Pyright, `git diff --check` and `uv build --offline --no-sources` passed.
- Live browser sign-in and provider status codes remain unverified. The adapter treats explicit HTTP 403 as denial. An unresolved PIN remains pending until expiry.

## Milestone 16 · 2026-12-28 · complete with mocked Plex responses

- SQLite migration 0008 adds the catalogue. Manual sync fetches a bounded snapshot with the selected account and server credentials. It commits all selected libraries together, rejects stale configuration and retains missing items for repair. The protected search route filters and pages local results without Plex access.
- `uv run --offline --locked pytest -W error` passed 119 tests, including search and restart persistence, repeated refreshes, missing titles and incomplete pagination. Ruff lint and formatting, Pyright, `git diff --check` and `uv build --offline --no-sources` passed. Pyright initially found an invariant fixture annotation, which now accepts a read-only mapping.
- Live Plex pagination and visibility remain unverified. Confirm them with a dedicated account and selected libraries before relying on the missing flags in a live catalogue.

## Milestone 17 · 2026-12-28 · complete with scheduled refresh fixtures

- Manual and scheduled catalogue refreshes use one lock and the same snapshot transaction. The scheduler defaults to one hour, waits for the configured interval after each attempt and can be disabled with `BEEPCORN_CATALOGUE_SYNC_INTERVAL_SECONDS=0`. It retries on later ticks after a failed attempt without blocking cached searches.
- `uv run --offline --locked pytest -W error` passed 120 tests. The scheduled test controls each tick and verifies refusal of an overlapping manual refresh, preservation of offline search and a later successful tick. Ruff lint and formatting, Pyright, `git diff --check` and `uv build --offline --no-sources` passed.
- Live Plex refresh duration, pagination and restricted-library visibility remain pending.

## Milestone 33 · 2026-12-28 · complete with Plex fixtures

- Added the Plex setup wizard to Settings. Use guided sign-in, a masked pasted token or the configured token to discover servers and choose libraries. Guided sign-in supports checking authorization, retrying and cancellation. The wizard displays environment locks, keeps temporary credentials in memory and sends the selected server and libraries through the protected settings API.
- Added light and dark Storybook fixtures and Chromium coverage for keyboard navigation, token masking and layout at 390 and 1440 px. The host Chromium lacked `libatk-1.0.so.0`. All eight browser checks passed in the cached Playwright CI container with networking disabled.
- `npm test` passed 43 tests, including seven wizard cases for both sign-in paths, retries, cancellation, expiry, token masking and locks. The TypeScript and Vite build, Storybook build, 120 backend tests with warnings as errors, Ruff lint and the diff check passed.
- Live browser authorization, account visibility and library discovery remain unverified. Verify those steps on a dedicated Plex account and test library.

## Documentation overhaul · 2026-12-28 · complete

- Reworked the README around the runnable Compose quick start and current app capabilities. Added installation, use and HTTP API guides under `docs/`, plus a contributor guide. Moved implementation and release notes to their existing reference pages. The README screenshot comes from the Plex wizard's Storybook fixture.
- The initial source smoke check found the private design boards in the image archive and the non-root service could not serve a locally owner-only copy of `LICENSE`. Tightened the Docker context allowlist, set a readable mode on the public licence inside the image and extended the smoke check to require the new guides and screenshot.
- The documentation skill's link checker, local heading-anchor checks, `bash -n scripts/smoke-image.sh` and the diff check passed. A disposable amd64 Compose walkthrough passed the build, health, source and licence checks, direct TLS, bootstrap, password login, protected Plex settings, OpenAPI, stopped-volume backup and login after restoring to a separate volume. The screenshot was captured offline in the cached Playwright container. The reverse proxy variant, live integrations and arm64 runtime were not exercised.

## Milestone 35 · 2026-12-28 · complete with catalogue fixtures

- Connected Cards and Library to the local APIs. Cards filters saved titles by title, kind and current design print state before pagination. Library searches the cached Plex catalogue, shows unavailable entries on request and creates up to 100 cards across pages in one guarded write. A failed Plex refresh leaves the cache browsable. Successful manual refresh reloads the first page and clears the draft selection.
- Reused the collection UI and Settings transport. Card title snapshots now accept the catalogue's 1,024-character limit. Added light and dark Storybook fixtures, API and UI regressions, and Chromium coverage at 390 and 1440 px. Documented both screens and the API filters.
- `uv run --offline --locked pytest -W error` passed 122 tests. Ruff, Pyright, the offline Python build, 49 frontend tests, TypeScript/Vite and Storybook builds, the link checker and the diff check passed. All 12 browser checks passed in the cached Playwright CI container with networking disabled. The initial sandboxed targeted backend run stalled and the approved full run passed.
- Artwork and pairing controls remain later milestones. Current data supports title, type, print-state and availability filters. Live Plex visibility and refresh still need a dedicated account and test library.

## Milestone 19a · 2026-12-28 · uploaded artwork verified

- Added bounded PNG, JPEG and WebP uploads and local PNG reads by card design revision. The upload copies the current layout into a new unprinted revision and strips source metadata. Layout revisions carry artwork forward. Migration 0009 keeps image bytes in SQLite so the existing volume backup includes them.
- Added Pillow 12.3.0 through the locked dependencies and checked its bundled MIT-CMU notice and the locked Linux amd64 and arm64 wheels. `uv run --offline --locked pytest -W error` passed 124 tests, including request protection, invalid and oversized images, and immutable snapshots across restarts. Ruff, Pyright, the offline Python build, the link checker and the diff check passed.

## Milestone 19b · 2026-12-28 · artwork milestone complete with Plex fixtures

- Added protected Plex poster listing, preview and selection for saved cards. The adapter checks the saved account and server and offers eligible Plex-local image paths as opaque IDs. Previews are temporary. Saving adds an unprinted local design revision and rejects a settings change during the fetch.
- `uv run --offline --locked pytest -W error` passed 130 tests, including cross-origin path rejection, changed upstream choices, and local artwork reads across an outage and restart. Ruff, Pyright, the offline Python build, a local amd64 Docker build and the existing image smoke check passed.
- Live Plex poster response compatibility and visibility remain pending. External-only poster URLs are outside the trusted server scope. Physical rendering and printing remain later milestones.

## Milestone 36a · 2026-12-28 · layout editor verified

- Added the card designer route and an accessible preview of the three version 1 presets. The form saves crop and title font as an unprinted revision and preserves the previous layout and artwork. Older layouts without a saved font use Fredoka.
- 130 backend tests and 52 frontend tests passed. Ruff, Pyright, TypeScript/Vite, local link and diff checks passed. The route test checks the numeric card path and rejects an unmatched path.

## Milestone 36b · 2026-12-28 · designer complete with fixtures

- Connected Plex and file artwork previews, cancellation and saving to the editor. Artwork saves use the current stored layout and preserve unsaved layout preferences in the form. Card and revision views now report whether a stored image is available, and Cards shows that image when present.
- The local backend suite passed 130 tests, and the frontend suite passed 56. Ruff, Pyright, TypeScript/Vite, Storybook and the diff check passed. All 16 Chromium checks passed in the offline Playwright container, including artwork choice and save in both themes at 390 and 1440 px.
- Live Plex artwork choices still need verification on a dedicated account and library. The next hardware-free slice is versioned PDF rendering (41).

## Milestone 41 · 2026-12-29 · digital PDF export complete

- Finished the in-progress renderer and protected PDF and calibration routes in `pdf_render.py`, `print_pdf.py` and `app.py`. Packaged two OFL fonts and the brand mark, documented regeneration in CONTRIBUTING.md and endpoints in docs/api.md. Updated pyproject.toml and uv.lock for ReportLab (BSD), charset-normalizer (MIT) and test-only pypdf (BSD-3-Clause).
- Tests in test_cards.py and test_pdf_render.py measure PDF operators for size, placement, rotation, marks, crop, pagination and calibration. A prior revision reprints byte-for-byte after new artwork and restart. Unsupported Latin-subset glyphs use a question mark. Physical printer alignment remains unverified.
- Ran `uv run --offline --locked pytest -W error -q` (137 passed), Ruff check and format --check, `uvx --offline --from pyright==1.1.408 pyright --pythonpath .venv/bin/python src tests` and `uv build --offline --no-sources`. The pinned Pyright needed an initial download. Fixed import order, exception type and two typing failures. Checked the wheel for fonts, notices and brand mark.

## Milestone 42 · 2026-12-29 · print workspace complete with local fixtures

- Added migration 0010 and the protected shared queue, sheet preview and atomic print status routes in `print_queue.py`, `print_pdf.py`, `app.py` and `cards.py`. The queue stores ordered revision references, including duplicates, and preferences. Card deletion cascades to its entries. `pdf_render.py` now reads the brand mark by content for stable PDF resources.
- Connected `frontend/src/print/`, `main.tsx`, `api.ts` and shared UI components. Explicit saves persist across browsers. Downloads use current edits and do not mark revisions printed. Preview shares PDF placement and cut geometry. Check the PDF for final colours and title wrapping. Updated README, docs/api.md, docs/using-beepcorn.md and scripts/smoke-image.sh.
- Independent review prompted historical revision selection, rejecting clipped non-empty queue saves and path-independent brand rendering. Added coverage in tests/test_cards.py, PrintPage.test.tsx and frontend/visual/print.pw.ts. A preview name error after validation refactoring was caught and fixed. The original Playwright output directory was unwritable, so the container used a read-only checkout and temporary reports.
- Repeated the Python checks above (139 passed, Ruff, Pyright and both builds passed). `npm test --prefix frontend` passed 62 tests. `npm run build --prefix frontend` and `npm run build-storybook --prefix frontend` passed with a large Storybook chunk warning. Offline Playwright `npm run test:visual -- --reporter=list --output=/tmp/results` passed all 20 Chromium cases at 390 and 1440 px in both themes. `docker build -q -t beepcorn:print-check .` and `bash scripts/smoke-image.sh beepcorn:print-check` passed locally, including a branded PDF with both fonts.
- Pending hardware checks are a 100% calibration print with both rulers measured and a real insert checked for size and seal clearance. Pairing before and after printing needs a reader and the later pairing workflow. No live Plex, Home Assistant or device calls were made.

## Pairing implementation slices

1. 09 — normalise fixture tag reports and guard against ambiguous repeats, reconnects and held scans.
2. 22 — enforce exclusive reader and card leases, timeout, cancellation and playback suppression. Persist verified bindings only.
3. 23 — exercise writer and phone paths with test adapters, including mismatch, replacement confirmation and ordered advancement.
4. 37 — connect an accessible wizard to the protected API, test both themes and screen widths with fixtures, and document hardware limits.

## Milestone 09 · 2026-12-29 · event fixtures complete

- Added `src/beepcorn/tag_events.py` and `tests/test_tag_events.py`. Parse direct and wrapped Home Assistant events using device and tag IDs. Require a positive removal observation after presentation or disconnect, even if the ID changes. No hardware UID fallback or timer-based guesses.
- `.venv/bin/pytest -q -W error tests/test_tag_events.py` passed 27 cases and targeted Ruff checks passed. The isolated type check could not discover pytest in the sandbox. Full backend checks follow with 22. Live Apollo held, lift and retap capture remains pending.

## Milestones 22 and 23 · 2026-12-29 · pairing service verified with injected readers

- Added migration 0011, tag bindings and independent `paired` filtering in cards.py. Added pairing.py, pairing_api.py, app.py wiring and tests/test_pairing.py. A single-process service reserves a reader and one to 100 distinct cards. Chose a five-minute deadline per card. Only verified bindings survive restart. Sessions and write commands are never replayed.
- Generated a fresh UUID URL for each attempt. A writer reports a result for one session version. Phone verification requires removal and a matching return scan. Known bindings require explicit confirmation and change in the same transaction as the new binding and activity record. More than one tag can refer to a card, but each tag has one owner.
- Review prompted extra checks for expiry during preflight, deleted owners, duplicate or cross-reader replacement of reserved cards, programming-only playback suppression and transaction rollback. Browser requests cannot inject scans or writes. No live port is registered. Milestone 10 and live parts of 09 and 23 still need hardware.
- Ran `uv run --offline --locked pytest -W error -q` (181 passed), `uv run --offline --locked ruff check`, `uv run --offline --locked ruff format --check`, `uvx --offline --from pyright==1.1.408 pyright --pythonpath .venv/bin/python src tests` and `uv build --offline --no-sources`. All passed, including event fixture typing. Updated docs/api.md. Next is 37.

## Milestone 37 · 2026-12-29 · pairing wizard verified with fixtures

- Added `frontend/src/pairing/`, Cards actions and independent filters in collection/, and the /pair route in main.tsx, ui/layout.tsx and distribution.py. The wizard uses StepFlow, displays saved artwork, tracks ordered choices and supports replacement, cancellation, retries, lost sessions and phone guidance. Only Storybook and tests simulate capabilities. Physical pairing remains disabled in the shipped app.
- Updated README.md, docs/using-beepcorn.md, tests/test_distribution.py, scripts/smoke-image.sh and frontend/visual/pairing.pw.ts. `npm test --prefix frontend` passed 70 tests. `npm run build --prefix frontend` and `npm run build-storybook --prefix frontend` passed with the existing large Storybook chunk warning. The offline Playwright container ran `npm run test:visual -- --reporter=list --output=/tmp/results` with 24 passing Chromium cases including keyboard selection, confirmation and phone completion at 390 and 1440 px in both themes.
- `docker build -q -t beepcorn:pairing-check .` and `bash scripts/smoke-image.sh beepcorn:pairing-check` passed locally. The image serves /pair. No real device, Home Assistant instance, Plex account or viewing history was used.
- Hardware follow-up for 09 and 10 needs captured held, lifted, repeated and reconnected observations, plus a disposable tag to check generated ID round trips, phone writing and feedback capabilities. A failed physical write could leave a tag different from its saved binding. No hardware claims follow from simulated success.

## Milestone 07 · simulated TV preparation · 2026-12-29

- Added src/beepcorn/android_tv.py, tests/test_android_tv.py and the adapter contract in ARCHITECTURE.md. One deadline covers wake, input, launch and readiness. Automatic wake cannot authorise power-off. Live HA mapping and Shield timing remain unverified.
- Backend checks for this and following entries are `uv run --locked pytest -q -W error`, `uv run --locked ruff check`, `uv run --locked ruff format --check`, `uvx --offline --from pyright==1.1.408 pyright --pythonpath "$PWD/.venv/bin/python" src tests` and `uv build --no-sources`. All passed (192 tests). Initial sandboxed uv cache access and Pyright import discovery failed and passed with approved execution.
- Work in order through 03 (direct stream verification), 04 (profile selection), 05 (bounded queue), 26 (orchestration), 27 (ownership), 08 (combined probe), 28 (shared pipeline) and 38 (settings and controls).

## Milestone 03 · simulated · 2026-12-29

- Updated src/beepcorn/plex_playback.py, tests/test_plex_playback.py and ARCHITECTURE.md. Verified an awake player against fresh server evidence. Live correlation and account attribution remain open. Moved a fixture default after Ruff flagged it.
- `.venv/bin/pytest -q -W error tests/test_plex_playback.py` passed (10 cases) and `.venv/bin/ruff check` passed.

## Milestone 04 · simulated · 2026-12-29

- Updated src/beepcorn/plex_playback.py, tests/test_plex_playback.py and ARCHITECTURE.md. Checked visibility, blocked switches and selected user before start. No real profile or history touched. Live attribution and PIN handling are pending.
- `.venv/bin/pytest -q -W error tests/test_plex_playback.py` passed (15 cases) and `.venv/bin/ruff check` passed.

## Milestone 05 · simulated · 2026-12-29

- Updated src/beepcorn/episode_queue.py, tests/test_episode_queue.py and ARCHITECTURE.md. Also updated plex_playback.py and its tests (19 passed alongside the queue cases). Use one-item grants only with a verified autoplay constraint. Limits one and two close on manual stop, uncertainty or exhaustion. No live post-play evidence.
- `.venv/bin/pytest -q -W error tests/test_episode_queue.py` passed (13 cases) and `.venv/bin/ruff check` passed.

## Milestone 26 · simulated · 2026-12-29

- Updated src/beepcorn/playback.py, tests/test_playback.py and ARCHITECTURE.md. Connected media selection to power, profile and stream checks. Changed android_tv.py to recheck before each command. Corrected import ordering and a fixture tuple annotation. Pyright and uv build --no-sources passed. Real destination ports remain pending.
- `.venv/bin/pytest -q -W error tests/test_playback.py` passed (9 cases) and `.venv/bin/ruff check` passed.

## Milestone 27 · simulated · 2026-12-29

- Updated src/beepcorn/playback_session.py, tests/test_playback_session.py and ARCHITECTURE.md. Added continuation after a given key in playback.py. Real idle transitions and cancellation on the Shield remain open. Backend suite passed (242 tests), as did format, Pyright and build after correcting fixture literal types.
- `.venv/bin/pytest -q -W error tests/test_playback_session.py` passed (9 cases) and `.venv/bin/ruff check` passed.

## Milestone 08 · combined simulation · 2026-12-29

- Added tests/test_sleeping_shield.py and documented the command in ARCHITECTURE.md. `.venv/bin/pytest -q -W error tests/test_sleeping_shield.py` passed both cases and `.venv/bin/ruff check` passed. One simulated tap from standby plays one episode and powers down. Wrong-user evidence prevents ownership. All physical checks remain pending.

## Milestone 28 · simulated shared playback · 2026-12-29

- Added playback_api.py and tests/test_playback_api.py. Updated app.py, scan_dispatcher.py, playback.py, plex_playback.py, playback_session.py, related tests and ARCHITECTURE.md. Routed pairing-gated presentations and protected browser requests through one destination lock with separate confirmations, Activity and optional feedback.
- Independent QA found stale revision, configuration and continuation races. Rechecked ownership, bindings and cancellation, passed expected state into profile selection, logged continuations and handled early exhaustion. Corrected lint findings. Backend checks from 07 passed (257 tests). Actual device subscriptions, cues, session correlation and timing remain pending.
- Split 38 into 38a (persisted defaults and live policy application), 38b (settings, per-card preferences and Play on… controls) and 38c (browser and combined journey verification).

## Milestone 38a · saved defaults · 2026-12-29

- Added playback_settings.py, migration 0012 and tests/test_playback_settings.py. Updated app.py, playback_api.py, scan_dispatcher.py and ARCHITECTURE.md. A settings save clears confirmations and cancels automatic actions without replacing locks. Applied global defaults, independent rescans, feedback preference and card overrides. The confirmation range is 1–300 seconds and end delay is 0–86400 seconds.
- `uv run --locked pytest -q -W error tests/test_playback_settings.py tests/test_db.py` passed 15 cases including restart and invalid values. `.venv/bin/ruff check` passed after import cleanup. Device behaviour remains simulated.

## Milestone 38b · playback controls · 2026-12-29

- Added frontend/src/playback/ and updated collection/CardsPage.tsx, design/CardDesignPage.tsx, settings/index.tsx, settings test and settings and collection stories. Updated README.md and docs/using-beepcorn.md. The reader picker displays the destination and Plex profile. Confirmation requires a separate click and resets on reader changes. Physical playback stays disabled by default.
- `npm test --prefix frontend` passed 75 tests. `npm run build --prefix frontend` and `npm run build-storybook --prefix frontend` passed with the existing large Storybook chunk warning.

## Milestone 38c · complete simulated journey · 2026-12-29

- Added frontend/visual/playback.pw.ts, tests/test_playback_journey.py and the playback contract in docs/api.md. The journey runs from mock catalogue search to design, PDF export, restart, pairing, lift and verified episode completion. No physical print, device or viewing history was involved.
- All four new Chromium runs initially lost focus on Escape. Updated frontend/src/ui/primitives.tsx to close the dialog before unmount and adjusted the DOM fixture in frontend/src/playback/playback.test.tsx. Rebuilt Storybook and ran `npm run test:visual -- --reporter=list --output=/tmp/results` in the offline Playwright container. All 28 Chromium cases passed. Frontend tests (75), TypeScript/Vite, Storybook (existing chunk warning) and backend checks from 07 (268 tests) passed.

## Milestone 45 · shared-player simulation only · 2026-12-29

- Updated playback_api.py, scan_dispatcher.py, tests/test_playback_api.py and ARCHITECTURE.md. Reader disconnects, failed observation and destination loss invalidate pending confirmations. Reject queued scans after a disconnect, drop ownership and require lift after reconnect. Two readers cannot supply each other's second tap.
- `uv run --locked pytest -q -W error tests/test_playback_api.py -x` passed all 14 cases, and `.venv/bin/ruff check` passed. Physical tap acceptance still requires the Shield, TV, Plex test profile and reader.

## Milestone 46 · isolated first use and device guide · 2026-12-29

- Added scripts/smoke-browser.sh and scripts/smoke-browser.mjs. Extended scripts/smoke-image.sh and .dockerignore, documented first-use checks in CONTRIBUTING.md and added a fixture screenshot (docs/playback-confirmation.png), device matrix and troubleshooting guidance to docs/using-beepcorn.md.
- `docker compose config --quiet`, `docker build -q -t beepcorn:playback-check .`, `bash scripts/smoke-image.sh beepcorn:playback-check` and `bash scripts/smoke-browser.sh beepcorn:playback-check` passed. The isolated image served the SPA, licence and public archive including the new sources. Chromium claimed an empty installation, signed in and saved settings across a reload using simulated HTTPS. No external service, real TLS proxy or household volume was used.
- Backend checks from 07 passed (271 tests). Frontend checks in 38c passed (75 unit tests, 28 Chromium cases). The documentation skill's check-links.py passed for README.md, docs/*.md, ARCHITECTURE.md, CONTRIBUTING.md and PROGRESS.md. No external link audit, hosted CI, new multi-platform dry run or publication.
- All currently ready hardware-free slices have been exercised. 02–10 still need live evidence. The production app has no registered playback or pairing driver. Real HA subscriptions, Plex command and session correlation, Apollo capabilities, history attribution, autoplay containment, physical 45 and 46, printer calibration, household usability and release 48 remain open. Keep the untracked roadmap PROGRESS-2026-12-29.md as the original snapshot at 4104538.

## GitHub delivery · 2026-12-30 · PR #1

- Inspected Photoframe and Primary Signal workflows, release history and live rulesets. Created `develop` at `f98687c`, retained the original branch and used the earliest service commit `ed4d98d` for `main`. Verified default branch, explicit no-bypass branch and tag rules, Actions read defaults, mandatory SHA pinning and main-only `release-automation` environment via `gh api`. No promotion, tag, release or registry write.
- Updated CI, release dry run, sync workflow, Release Please config and manifest, Dockerfile, source allowlist, runtime version, delivery scripts and tests, AGENTS and CONTRIBUTING. Bumped Pillow and pypdf in pyproject and uv.lock after auditing. Pillow CVE-2026-137940 had no fix in the audit. Check again before release.
- Local `uv run --locked pytest -W error` passed 281 tests. Ruff lint and format, Pyright 1.1.408, `uv build --no-sources`, `bash scripts/audit.sh`, actionlint, ShellCheck and documentation link checks passed. Trialled Release Please extra-file updates in memory. Built and verified an offline two-platform OCI archive and smoke-tested amd64. Tests simulate sync and registry operations.
- Live initial develop and PR runs exposed an existing 41-character setup-python pin under mandatory pinning. Corrected it to the upstream v5.6.0 SHA. The first PR run passed both platform smoke checks including emulated arm64, audit, frontend and visual jobs. The failed backend blocked the aggregate and publishing as intended. See [PR #1](https://github.com/mravalanche/beepcorn/pull/1) for final checks. No hardware evidence changed.
- The maintainer must add the main-only environment secret before promotion and check package access after the first dev publish. Live sync, release and GHCR publication remain untested.

## README and development image review · 2026-12-30

- PR #1 merged at `848b028`. Updated README.md with the existing mascot, a theme-aware outline of the bundled Fredoka 700 wordmark in docs/wordmark.svg and public source instructions. Added the wordmark to .dockerignore's allowlist. Kept the Compose quick start, screenshot and guides.
- [Develop CI](https://github.com/mravalanche/beepcorn/actions/runs/52744270966) passed. The [public package](https://github.com/mravalanche/beepcorn/pkgs/container/beepcorn) links to this repository. The CLI token lacked read:packages. Verified the public page and used anonymous `skopeo copy --all --preserve-digests` for `dev-848b0283e87e7f62f31ca74ac2a55ceb78794cb8`. The index digest was `sha256:41a20478372c0221266d0df3995adca517d7926b5804391349e1ccd6caafa283`. `python3 scripts/verify-release.py` matched both architectures to a clean Git export and CI source SHA-256 `2986040c47463275c3666b7443a6d387a0553ea28728938cf9f796af917fcb48`. `bash scripts/smoke-image.sh` passed on the retrieved amd64 image. Arm64 runtime evidence comes from CI under QEMU.
- The published image had source instructions in its platform labels but no index description. scripts/build-image.sh now sets and checks the GHCR index description for subsequent builds. No package, release or production changes made. Verify public visibility is intentional. The main-only release-automation environment still needs RELEASE_PLEASE_TOKEN.
- The host lacked libatk. Used the project's Playwright container to check a 320 px header in both themes. The documentation link checker, `docker compose config --quiet`, `shellcheck scripts/build-image.sh`, `git diff --check` and all ten delivery tests passed. Live release and sync remain untested. Device evidence is unchanged.

## README handover

Read AGENTS.md, PROGRESS.md and CONTRIBUTING.md. Check the README branding PR and develop CI read-only. After merge, verify the new commit-specific GHCR index description and public source instructions. Do not change package visibility, merge, promote, create secrets or publish. Keep hardware evidence separate.

## Append per session

- ID, date, status and scope actually covered
- Files changed and decisions
- Verification commands, outcomes and outstanding hardware evidence
- Blockers and next ready ID
- One self-contained continuation prompt

## Mobile browser and icons · 2026-12-30 · checkpoint

- Branch feature/mobile-browser from origin/develop 890b3c8. Shared shell, dialog, filters, theme and responsive CSS in frontend/src, Storybook fixtures, Playwright coverage and reviewed 390px baselines in frontend/visual. Desktop baselines unchanged. Browser icons generated from brand-mark.svg, public manifest, HTML and narrow FastAPI favicon route, distribution tests, Docker smoke checks and CONTRIBUTING.md.
- Passed npm test --prefix frontend (76), npm run build and build-storybook --prefix frontend, Docker Playwright npm run test:visual (41 Chromium), uv run --locked pytest -W error (282), Ruff check and format --check, Pyright 1.1.408, Docker build and scripts/smoke-image.sh and scripts/smoke-browser.sh. Ran the documented icon generator. Fixture screenshots in /tmp/mobile-proof and /tmp/icons.png. No live devices or Safari verification.
- Stopped at user request. WebKit run started (/tmp/mob-webkit.log). Check narrow print queue scroll measurements after resize, menu vertical spacing in WebKit, one-character title link targets and authenticated 992px fit. Existing Tailscale preview still serves the earlier build.
- Continuation prompt: Resume feature/mobile-browser, review the WebKit results and remaining mobile checks above, update the user guide and rerun affected checks before submitting to develop.

## Mobile browser and icons · 2026-12-30 · local verification complete

- Resumed 03b8422. Fixed WebKit native selects extending a 320px print queue to 384px and dialogs stretching to the viewport in frontend/src/ui/ui.css. Ensured a 44px minimum link width. Updated docs/using-beepcorn.md, frontend/visual/responsive.pw.ts and scripts/smoke-browser.mjs. Independent review flagged short titles and signed-in header fit. Both now have regression checks.
- The first WebKit pass failed on print overflow. A subsequent menu height assertion caught the stretched dialog. After both fixes the Playwright Docker runs passed 42 Chromium checks (npm run test:visual) and 38 WebKit checks (--browser=webkit --grep-invert 'reference collection', excluding Chromium screenshot baselines). Reviewed fixture images including both themes, 320–1440px, landscape, the print sheet and the menu. Desktop baselines unchanged.
- Repeated npm test --prefix frontend (76 passed), npm run build and build-storybook --prefix frontend, uv build --no-sources, docker build -t beepcorn:mobile-check ., bash scripts/smoke-image.sh beepcorn:mobile-check and bash scripts/smoke-browser.sh beepcorn:mobile-check. All passed. Python verification above still applies. No device Safari, physical keyboard inset, actual home screen installation or hardware checks. No production deployment.
- Continuation prompt: Check CI required and review feedback on feature/mobile-browser against develop. If a physical iPhone is available, check Safari keyboard and safe area behaviour and the saved home screen icon. Keep simulation evidence separate.

## Virtual Living Room · 2026-12-30 · planning only

- Created `feat/virtual-living-room` at `origin/develop` `890b3c8`. Added the [implementation plan](docs/development/virtual-living-room.md) and allowed that exact path in `.dockerignore` for the tracked-source comparison. The untracked roadmap and open mobile PR #3 are separate. No application changes or implementation PR.
- Planned a development-only host around the real application, with isolated protocol fixtures, device ports, a virtual clock, two browser tabs and replayable scenarios. Independent review caught prerequisite gaps and a delayed removal hazard. The checklist starts at 0 of 54. VLR-01 awaits a separate implementation goal.
- `.venv/bin/python scripts/check-version.py` returned 0.1.0. The sandboxed distribution test stalled after the delivery tests. Repeated `.venv/bin/python -m pytest -q -W error tests/test_delivery.py tests/test_distribution.py` outside the sandbox and all 11 passed. The documentation skill's `check-links.py`, local anchor, dependency graph, scenario JSON and shell syntax checks passed. Removed a trailing blank line found by `git diff --cached --check`. Built the Docker source stage from a staged Git export and compared it with `scripts/verify-release.py`'s `_verify_source`. The first local comparison omitted the expected licence field and passed after correcting that input.
- No full application suite, hosted CI, release build or real services. All existing hardware checks remain open, including live Plex attribution and limits, HA subscriptions, Shield and TV ownership, NFC presence and write verification, printer calibration and physical 45–46.

## Virtual Living Room · 30 December 2026 · implementation

See the [ledger](docs/development/living-room-evidence.md) for checks and [§15](docs/development/virtual-living-room.md#15-hardware-verification-boundaries) for all outstanding hardware checks. All VLR results are simulated. Preserve the unrelated untracked PROGRESS-2026-12-29.md.

- **VLR-01** Baseline at `56d4c1f`. Added the evidence ledger and source allowlist. Fetch confirmed develop at `890b3c8`, mobile #3 open with shell, distribution and smoke overlap. P and F in §12 passed including 30 targeted, 281 full and 75 frontend tests, Pyright, Ruff, packages and both web builds. Used approved execution for uv cache, loopback and npm after a sandbox cache error. Storybook warned about bundle size.
- **VLR-02** Under `feat: isolate the development room package`, added explicit paths and seed, pytest imports, default route and driver tests and source allowlist. Full P passed (284 tests, Pyright including dev/living_room, all 64 wheel entries checked). No simulator is installed. Image gate remains 28.
- **VLR-03** Added clock.py and test_clock.py. Five scheduler tests passed with pytest -W error, targeted Ruff and Pyright passed. Checked chunking, FIFO ties, cancellation, nested timeout, barriers, loop bounds, random streams and speed. Draft [#4](https://github.com/mravalanche/beepcorn/pull/4) opened at `83fb60b`, hosted checks pending. Work must park explicitly while waiting for world events.
- **VLR-04** Added Timing and injected domain clocks into app, Pipeline, Pairing, dispatcher and PIN attempts. Passed choice through both grants and sleep through finish. Preserved empty pairing maps here for 21. 50 targeted timing, pairing, Plex settings and playback API tests passed with -W error, including 5 s, 300 s and 24 h boundaries. Ruff flagged a default constructor, corrected with an immutable singleton. Pyright clean before final PIN test.
- **VLR-05** Threaded timeout scopes through playback, TV, Plex, observations, end actions and feedback. Added test_deadlines.py. P passed with 325 tests including the parallel library slice, Ruff after fixing import spacing, Pyright and 65 wheel entries. See ledger for boundaries. No live drivers.
- **VLR-07** Reviewed and integrated library.py and test_library.py with atlas provenance, profile histories, missing episodes and lazy paging. Nine tests passed within P above. Approved Pyright resolved the sandbox import discovery errors. VLR-08 waits for 06.
- **VLR-06** Added world.py and test_world.py with strict commands, versioned actors, bounded receipts, immutable events, recoverable gaps and causal context across clock callbacks. Nine clock/world tests, Ruff and scoped Pyright passed after correcting callback return type and a nested guard. CI pending at `b1f4a1e`. Ready in parallel 08, 10, 11, 13, 29, 36.
- **VLR-08** Integrated PlexTransport and test_plex_transport.py after review. Eight onboarding and PIN tests passed in a 42-case targeted run with pytest -W error plus Ruff and full Pyright. Scopes require a matching client, account, discovery and server identity in the same task. No guided URL followed.
- **VLR-11** Reviewed ha_peer.py, injected jitter and sleep in home_assistant.py and exercised discovery, malformed frames, auth failure, delayed and reordered changes, loss and resubscription. All five peer and ten existing HA tests passed on loopback in the 42-case run. Pyright and Ruff clean. Ready for 12.
- **VLR-10** Added sessions.py and test_sessions.py. Four session tests passed within the 42-case run plus Pyright and Ruff. One active writer per server, profile and item. Only natural completion marks a watch. Pause, seek, restart and intervention invalidate prior end timers. Hardware semantics unverified.
- **VLR-29** Reviewed room entry, masked exchange, theme, shell and stories. Updated Vite script, Tailwind scope, Storybook, style policy and ignores. F with build:room passed 78 tests and three builds. Room markers occur only in dist-room. Storybook size advisory persists. Live access and visual matrix remain pending.

- **VLR-03 correction** Reproduced 2007 and 4001 ms scheduling one millisecond late. Fixed exact integer round trips in clock.py without shortening fractional waits. All ten clock tests passed with -W error.
- **VLR-09** Reviewed catalogue paging, image and deadline transport in plex_transport.py. Injected scheduled sleep in app.py and catalogue.py. 47 targeted tests passed including frozen PDF, offline snapshots, scheduled conflict, restricted account and 100001 cap. Scoped Pyright and Ruff passed. Host should own a clock-tracked maintenance task for deterministic draining.
- **VLR-13** Added readers.py and test_slots.py. Five slot cases passed in the 47-test run and scoped Pyright and Ruff passed. Physical placement persists across failed reads and disconnect. Substitution has no intervening empty event. Programming capability also needs saved role at wiring.
- **VLR-12** Reviewed ha_bus.py and ha_peer.py subscriptions and delivery stamps. All 12 peer and bus tests passed with -W error on loopback plus scoped Pyright and Ruff. Acknowledgement differs from physical delivery. Reordered events force a fresh snapshot. Next integration checks in 15 and 22.
- **VLR-14** Added writer.py and test_writer.py for thread-safe deferred writes and phone copy. 26 pairing and adapter tests passed with -W error, Pyright and Ruff clean. Version and slot generation gate effects and readback. An unverified physical write can persist without changing the binding.

- **VLR-09 integration** The full suite showed 22 playback timer failures after connecting scheduled catalogue sleep. Disabled automatic catalogue refresh only in deadline and timing fixtures that assert no other timers exist. The separate scheduled refresh race remains active. Full P passed 427 tests including pending TV and player work, Pyright, Ruff and both packages.
- **VLR-15** Reviewed television.py and tests. Standby, warm, wrong input, automatic wake, intervention, delayed observation and independent failure passed through the real HA client and prepare_tv. Corrected a literal-key typing issue. Full P above.
- **VLR-16** Carried optional internal card ID through play and StreamRequest. Reviewed player.py and its 33 cases covering distinct card matches, late and contradictory evidence, lost reply, manual takeover and external autoplay breach. Full P above. Ambiguous effects require reconciliation.
- **VLR-30** Reviewed scene components and stories. 12 scene and style checks, build:room and Storybook passed. Pinned Chromium captured both themes at 390 and 1440 for playing, standby, disagreement, offline and long title. Fixed a read-only capture mount, changed red playback status to mint, recaptured 20 with no width overflow. Live integration and baselines await 32 and 35.
- **VLR-17** Added destination.py and test_destination.py. First run exposed missing request context on a later pause. Scoped it to the control, reran all 51 destination, player and TV cases plus Pyright and Ruff successfully. Card, catalogue selection, reader and intervention are rechecked at delayed effects.
- **VLR-31** Reviewed readers/ shelf, slots, drag alternatives and cues. Corrected phone clipping and premature lift guidance. Pinned Chromium recaptured 16 states, passed keyboard at 1440 and touch at 390 in both themes. 29 scoped Vitest and build:room passed. These are Storybook interactions only.
- **VLR-36** Reviewed scenario.py and generated v1 schema, added source allowlist. All 53 parser cases passed with -W error including the plan example, alias parity, invalid ordering and input bounds. Ruff and Pyright clean. Execution and fault effects follow in 37–40.
- **VLR-18** Added host.py, injectable HA client and catalogue schedule ownership. 21 ASGI and HA cases passed including setup, both fictional services, hourly refresh, blocked guided navigation, poisoned settings, proxy rejection and a no-egress sentinel. Pyright passed after using the Starlette message type. Room access guard follows in 19.
- **VLR-19** Added access.py and admin.py, separate one-use room code and session, private Unix CLI socket, exact origin, size limits, CSP and expiring stream wrapper. Host and access tests passed in the 83-case focused run with Pyright. Fixed a closure lint issue and reran expiry. TLS cookie delivery remains 20.
- **VLR-21** Integrated registry.py and test_registry.py, added reader scope to the pipeline and fail-closed handling of disappearing ports. All eight mapping cases passed in 247 room tests with -W error and full Pyright. Tested held leases, mid-command edits, invalid scope, ownership and app restart.
- **VLR-37** Reviewed bounded fault rules, schema validation and adapter hooks. Added scoped snapshot and progress failures. 80 targeted fault, scenario and destination tests passed after the 247-case run. Pyright clean. End and autoplay consumers follow in 23.

- **VLR-20 in progress** Split into private runtime and gateway, launcher ownership and TLS smoke. In parallel 22 covers trusted ingress and FIFO contention, 23 adds lifecycle observations.
- **VLR-22** Reviewed ingress.py and added a clock-aware FIFO lock and feedback hook. 61 adjacent then 23 ingress and lifecycle cases passed with -W error, including rejection of a delayed tag arriving between physical and reported lift, disabled feedback and independent destinations. Pyright clean.
- **VLR-23** Reviewed lifecycle.py and Player disowning. All 13 end and intervention cases in the run above passed, including two bounded episodes, last-millisecond intervention, stale completion, unsupported autoplay and an unconfigured remote.
- **VLR-20** Added the private runtime, Compose and gateway builds, launcher, HTTPS smoke and trust guide. ShellCheck passed. An internal bridge hid port 8443, so the gateway uses a dedicated bridge and status verifies the loopback binding. Rebuilt and passed host TLS health, no runtime route, fresh claim and Plex library discovery. Verified second bind refusal after correcting shell expansion. Added missing discovery response guard after Pyright.
- **VLR-41** Reviewed the two-tab Playwright harness, test-only NSS store and restricted reporter. Pinned Chromium passed password claim, denied login, accepted login, settings reload, both Secure cookies and origin checks twice, including scripts/living-room test --browser --suite smoke. ShellCheck passed after isolating test variables. No browser request interception.
- **VLR-24a** Integrated devices.py commands, Pairing.current and virtual subscription waits. Passed 34 focused cases across devices, HA, ingress and draft family seeding with Pyright. Receipt, stream and snapshot APIs still in progress.
- **VLR-26a** Reviewed household.py API executor and integrated automatic family setup. 58 host, lifecycle, access, pairing and family cases passed with -W error and Pyright. Verified password-protected setup, scoped refresh, posters, two-card write and readback, one-use web approval and phone. Reset and restart controls follow after 24.
- **VLR-42a** Two clean pinned Chromium stacks passed scripts/living-room test --browser --suite smoke including password and auth-off, both integrations, library scope, poster and upload, nine-up A4 and Letter downloads and explicit print status. Fixed selected library ordering and scoped status counts to articles. Pair before and after print remains open.
- **VLR-24** Implemented control.py and typed client, projection and schema. 68 focused cases including cursor gaps, deduplication, stale generations and advancing while a scan waits passed. Four Vitest client cases and room tsc passed with generated contract. Corrected adapter typing and test initialisation, scoped Pyright clean except separate draft persistence.
- **VLR-26** Integrated application-only restart and owned clean/family reset in host.py. Verified held cards, preserved physical playback without authority, fresh aliases, rotated room access, reset clock and a foreign sentinel file in the control tests above. Persistence and process recovery follow in 27.
- **VLR-25** Added optional pipeline observations, evidence.py and Activity joins by row and request. 75 focused tests passed with -W error and Pyright including simultaneous reader chains, late failure with a playing device, broken observers and parent continuation. Timeline consumes only structured outcomes and aliases.
- **VLR-38** Reviewed interpreter, metrics, trace diff, runner, tests and 13 JSON inputs. scripts/living-room run --all --repeat 2 passed in a networkless disposable image. Repeated step and run tests after correlation passed in the 75-case suite including assertion failures. Preset recording gate remains 39–40.
- **VLR-27** Added bounded private snapshot recovery, reset, start options, admin CLI and ownership checks. All four persistence tests and Pyright passed. Docker retained the physical film at 11111 ms across app, container and down/up with no ownership or fresh tap. Fixed a cursor assertion and reset option shift. Verified resets, truncation rejection, guarded destroy and foreign volume refusal. ShellCheck passed.
- **VLR-32** Reviewed Dashboard, useRoom and controls. After correcting a TypeScript ref and connecting HA before expecting observed playback, the pinned Chromium controls journey passed present, report, lift, manual start, pause, advance, resume, disconnect and reset. 38 room and style checks passed.
- **VLR-33** Reviewed timeline and causal filters alongside the live scene. Chromium passed simultaneous two-tab taps, failure inspection, follow pause, scoped reader filters and resynchronisation after child restart with held prop. Dashboard visual matrix in progress.
- **VLR-42** Verified print before film pairing and after series pairing on clean TLS stacks, complementing the password and auth-off installation, title scope and PDF checks above.
- **VLR-43** Both journey-film and journey-series passed through natural end, delayed power off, application restart and held report in pinned Chromium. Corrected the film selector to use the exact title. Three headless journey cases also passed with independent stream, binding, Activity and offset checks.
- **VLR-47** Reviewed 41 R1–R3 cases in test_matrix.py, all passed with -W error. Includes transient starts, profile identity, ambiguous delivery and write failures, cue loss, two-room independence and deadline edges. R4–6 exposed separate regressions.
- **VLR-48a** Fixed the web request task boundary in app.py and rejected queued scans whose preferences changed, preventing a one-episode tap acquiring three. Reproduced both faults in test_races.py. Corrected the restart assertion to compare exact advancing positions across checkpoints. All 45 R4–R6 cases passed in a 98-test regression run, full Pyright clean. Awaiting L and J5–J6.
- **VLR-48b** Reproduced parked write and readback surviving restart plus stale Home and Off after changed preferences. Retire and join writers on teardown and revoke the destination on policy changes. All 124 targeted tests passed, including four new regressions, registry, matrix, writer and resource checks.
- **VLR-39** Reviewed recording, guarded import, export and replay with fresh access on reset. Passed semantic alias round trip, fragmented bodies, unsupported upload, replay of lost response twice and in room, three workbench API tests and a real Chromium recorded failure. Confirm rejects numeric 1 and incomplete recordings discard prior selection.
- **VLR-40** Networkless run --all --repeat 2 passed all 13 presets with correlation, fault counts and causal comparison. Replayed lost-plex-reply twice over --stdin. Duplicate-key input was rejected without leaking the canary. Launcher changes accompany the dashboard.
- **VLR-49a** Added extended networkless test target and reviewed soak counters. L passed 86 matrix and race cases and two 24 h trials. Measured 22.3 and 23.9 seconds, 191 MiB process peak, 10751 events and unchanged task/socket counts. Added budgets, to repeat with expanded regressions.
- **VLR-34** Integrated the scenario workbench, live fault state and private one-use reset handoff. Fixed missing poster atlas in dev Docker. Browser workbench passed recording, clear, export, rejection, import, reset, step and failed expectation. Four Vitest workbench checks and ShellCheck passed.
- **VLR-46** Changed the development referrer policy to same-origin after WebKit rejected setup. Exact origin checks remain in force. Narrow Chromium and WebKit passed setup, pairing, offline cache and byte-identical reprint, removal, interrupted refresh, confirmation, restart and reload. Headless offline and access tests passed. Visual captures passed on both engines, review continues.
- **VLR-47a** Expanded R1 to two episodes and delayed off after identity failures. Added exact 50 second orchestration and 5 second end-command boundaries. All 56 matrix and 36 J3–6 headless cases passed with warnings as errors.
- **VLR-28a** Added negative wheel, bundle, installed module, production route and default Compose checks. Verified public access restrictions, same-origin writes, Secure cookies and immediate event delivery through a second TLS loopback proxy. Production rebuild and archive comparison follow.
- **VLR-44** Passed expanded family Chromium policies journey including exact offsets, web confirmation, return to inheritance, missing and returned episodes and post-play commands. Fixed the history baseline to capture before removal. 36 headless policy and boundary cases passed.
- **VLR-45** Passed boundaries and recovery in Chromium including phone mismatch, duplicate and lost readback, expiry, cancellation and unrelated playback. Waited for the household verification version before cancelling. Cleared stale lift instructions with reader test coverage.
- **VLR-48** The full R4–6 race suite passed with both release orders, independent device traces, acknowledgement and settings changes, new parked writer and settings-at-effect regressions, seeded orders and overnight checks. P and R passed for the shared presets.
- **VLR-28** At a500730 rebuilt an untagged production image from git archive. Compose, all file bytes, default routes, image and browser smoke passed. Independent review found slow session expiry and Docker context risks. Rechecked session after upload, pinned a local Linux socket, forced the browser gateway to network none, enforced proxy authority. Two slow-request regressions and both Docker ownership and proxy tests passed. Keep production default unchanged.
- **VLR-51** Added sixth read-only job, bounded launcher cleanup, strict result keys and allowlisted failure JSON. CI smoke passed two networkless TLS cases in 83.6 s and 13 double replays in 36.1 s. Set 12 minutes for cold hosts. 12 delivery tests including failure, skip, cancellation, missing result and canary controls passed. actionlint 1.7.12, ShellCheck and audit passed. Pillow CVE-2026-137940 has no available fix in the audit report. Hosted jobs still queued.
- **VLR-49** Repeated L after interruption. All 105 R1–6 cases and both extended trials passed including measured limits, 21 refreshes, 10751 events each, 20.6 and 22.2 s elapsed, peak 189 MiB, 1 task and 2 sockets before and after. See ledger for final repeat.
- **VLR-50a** Independent review found two presentations admitted before a switch prompt could confirm each other. Both delayed cue and delayed snapshot reproduced interruption. Captured the offered confirmation before acknowledgement and lock acquisition. 104 dispatcher, pipeline, race, access and boundary regressions passed including a subsequent deliberate switch.
- **VLR-50c** Bound reset consent to the reviewed scenario revision across tabs, suppress contradictory completion on divergence and distinguish edited imports from shipped presets in reproduction commands. Workbench passed in networkless Chromium including the exact failing step. Focused frontend tests and TypeScript passed.
- **VLR-35a** Reviewed the visual matrix and retained the primary baselines and two WebKit dialogs. Fixed stretching in the shared dialog and stale sticker names. Both standalone browser suites passed with new focus, lift announcement, target size and dialog checks. Fresh F and repeated B follow.
- **VLR-50b** Reproduced six failures with a changed binding before a delayed effect, blocked restart and divergent HTTP timing. Recheck the binding, track live mutations and allow pending HA only at startup. First P exposed three early returns on explicit reconnection, now fixed. Added cancellation coverage. All 54 affected cases and Pyright passed. Repeat P and L in a clean checkout.
- **VLR-35** At 843339b both frontend builds, 117 Vitest cases, all 28 existing screenshot checks and the first full browser pass including both visual matrices passed from fresh clones. Hosted backend, frontend, visual, audit and multi-platform image passed. Room job stopped on older ShellCheck SC2317 for indirect traps and SC2015 for validation. Documented trap dispatch and made option checks explicit. Strengthened launcher status, setup guidance and smoke isolation. Corrected soak reproduction command. ShellCheck and four focused safety tests passed.
- **VLR-50d** Reproduced recording rejection after sign-in and false replay divergence across host epochs. Excluded browser access changes from the baseline, normalised restart order and checked the reviewed revision on export as well as reset. The targeted run passed 142 cases with zero Pyright findings, room build and focused frontend tests.
- **VLR-50e** Both delayed visibility and delayed profile selection changed user after rebinding. Reproduced the same problem after losing the selected episode. Recheck the precise item, prepared player and active intent at effect. All 55 related regression cases passed.
- **VLR-52a** Drafted first use, room controls, troubleshooting, optional proxy, architecture, scenarios, checks, visual review and hardware report. Verified 221 relative links and anchors. Updated household safety guidance. The mobile PR landed at 78bb825. Integrate before final rehearsals and recheck commands and captures.
- **VLR-50f** Made buffering a real remote and scenario transition with frozen position, no authority and conservative resumption. Show revoked queue support and parked barriers, with a cancellation path after reload. Controls first exposed stale TV state after a lost scan. Verified the expected HA gap, fresh subscription after time advances and no replay. Controls and workbench passed in Chromium. 142 targeted backend cases and 20 focused frontend tests passed.
- **VLR-50g** Merged origin/develop 78bb825 into the feature after mobile PR 3 landed. Kept its shared viewport-aware dialog instead of the earlier local fix, preserved both source archive checks and adapted the browser journey to the compact menu and filter controls. Repeat both browser engines, source comparison and existing mobile checks before sign-off.
- **VLR-50h** First merged F had one Vitest timeout under concurrent browser load. Split independent dashboard actions and scoped queries to the inspector, retaining assertions and limits. All eight focused tests passed. Both earlier mobile engines passed before integration. Rechecking the integrated UI.
- **VLR-50i** Hosted CI required passed for b24253a, including both image platforms and the room job. Both mobile engines passed. Independent inspection of 128 captures caught a written prop still labelled blank before verification. A focused networkless projection test reproduced it and passed after the fix. Keep the number until a verified title is available, including after cancellation. Two local browser processes were interrupted under load. Removed their private stacks and will repeat all passes on the corrected revision.
- **VLR-52b** Mapped all J and R rows and device gaps, checked 242 local links and anchors and updated the compact navigation notes. All three documented examples replayed twice and the changed count failed at step 8. The contract regenerated without differences. Clean, family and persistent lifecycle commands passed from a new clone with authority cleared across all three restart paths. Next repeat with the corrected labels and capture the final visual references.
- **VLR-50j** A full /tmp quota interrupted screenshots and writes to test databases. Moved scratch data to a private project directory. This exposed an AF_UNIX address length assumption in the test. Reproduced it separately in a networkless container. A relative filename inside the same private pytest directory passed the long-path test and Ruff. The runtime already uses a short absolute path. Restart all affected checks.
- **VLR-52** Completed the developer, architecture, troubleshooting, hardware and scenario guides. Verified 44 test references and 242 relative links and anchors. Reviewed all 128 views, corrected the written sticker label, independently rechecked changed sheets and retained 34 guarded images. Firefox rejected both URLs before temporary trust, accepted each, then rejected both after profile deletion. Graphical import and physical hardware remain untested.
- **VLR-50** 31 December. Regression closure passed from fresh clones. P 811 tests, F 122 tests, 42 Chromium and 38 WebKit Storybook checks, both builds, a complete 14-case B pass including recovery and both mobile engines, R 13 presets twice. Details and the unfixed audit advisory are in the ledger. Repeat B twice more, complete L and repeat startup, teardown, proxy and production checks for 53.

## Next prompt

Read PROGRESS.md, AGENTS.md and docs/development/virtual-living-room.md. Resume feat/virtual-living-room at VLR-53 and continue the approved goal. Check open PRs and origin/develop, preserve local changes, update both trackers, commit and push to this feature branch. Keep the implementation PR to develop in draft until verified. Never merge, publish or contact household services.
