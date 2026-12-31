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

## Virtual Living Room · 30–31 December 2026

[Implementation tracker](docs/development/virtual-living-room.md#17-persistent-implementation-progress-tracker) · [Launch and controls](docs/development/living-room/README.md) · [Results and commands](docs/development/living-room-evidence.md) · [PR 4](https://github.com/mravalanche/beepcorn/pull/4)

- **VLR-01–49.** Added the isolated host, virtual devices and scenarios in `dev/living_room`, the launcher, separate dashboard and two-tab journeys in `frontend/room`, and Python coverage in `tests/living_room`. Beepcorn owns pairing and playback decisions. Shared timing and lifecycle interfaces use normal production defaults. The networkless runtime and private gateway require separate access. Production includes the corresponding source without enabling the simulator.
- **VLR-50–52.** Merged mobile PR 3 via `origin/develop` at `78bb825`. Independent reviews led to fixes for premature switch confirmation, stale queued work, profile changes, delayed startup, recording and replay, cancellation and sticker status. Added the sixth CI gate and the reviewed guides. The ledger records reproducible failures, fixes and clean results. The audit reports Pillow CVE-2026-137940 with no listed fix.
- **VLR-53 rehearsal.** Fresh checkouts passed P, F, R and L, two startup and retention rehearsals, disposable Firefox trust removal, the local proxy, foreign ownership refusal and production image checks. All 42 cases passed in three consecutive full browser runs with no retries. See the ledger for tested revisions, limits and resource measurements.
- **Boundaries.** All integration results are simulated. Keep live drivers disabled. The [hardware report](docs/development/living-room/hardware.md) lists pending Plex, client queue and autoplay, HA, TV, Shield, NFC, printing and household checks. No household access, release, publication or merge. Preserve the unrelated untracked `PROGRESS-2026-12-29.md`.
- **VLR-54.** Updated PR 4 with scope, verification, screenshots and limits and marked it ready for review against `develop`. [CI required passed](https://github.com/mravalanche/beepcorn/actions/runs/52869784134) on `3b1732b`. The [PR checks](https://github.com/mravalanche/beepcorn/pull/4/checks) track the final documentation commit.

## PR 4 integration review · 31 December 2026

- Reviewed the production changes, simulator isolation, CI and frontend. Compared the trees of the three previously squash-merged PRs with their branch tips. All matched. The local roadmap snapshot and generated dashboard remain outside the change.
- Fixed stream admission in `dev/living_room/control.py` and conflicting card evidence in `src/beepcorn/plex_playback.py`. Updated `ARCHITECTURE.md` and documented the manual refresh for additional control tabs in `docs/development/living-room/scenarios.md`.
- The new regression cases initially admitted a seventeenth stream and accepted evidence for a different card. After the fixes, `.venv/bin/pytest -q -W error tests/living_room/test_control.py` passed six cases with loopback access and `.venv/bin/pytest -q -W error tests/test_plex_playback.py tests/test_playback.py` passed 29. Ruff lint and format checks passed. See the [PR checks](https://github.com/mravalanche/beepcorn/pull/4/checks) for full verification. All device evidence remains simulated.

## Agent working agreement · 2026-12-31 · complete

- Removed the session time target and milestone cap from AGENTS.md and aligned MILESTONES.md. Tests and progress entries still apply to each slice.
- Reviewed the tracked Markdown files for conflicting session limits. No application or device changes. The next hardware check remains pending.

## HA control decision · 2026-12-31 · planning only

Updated SPEC.md, ARCHITECTURE.md, MILESTONES.md and the hardware checklist. The [HA control plan](docs/development/ha-control.md) replaces earlier direct playback proposals. Reviewed the existing application ports and playback checks. No runtime changes or live tests. Profile selection, autoplay containment and phone removal evidence remain open.

## Source archive fix · 2026-12-31

PR #6 failed image verification because the Docker context omitted the new plan. Added only `docs/development/ha-control.md` to `.dockerignore` as an explicit inclusion. Checked the path against the failing archive comparison. The release verifier remains unchanged. See [PR checks](https://github.com/mravalanche/beepcorn/pull/6/checks) for the rerun.

## Next prompt

Read AGENTS.md and docs/development/ha-control.md. Deliver the HA control plan from current develop, including cleanup and verification. Preserve the local roadmap snapshot. Keep live effects within explicit authorisation and continue independent work when hardware is missing.

## HA discovery and roles · 31 December 2026

PR #6 merged with CI required green. Started from ec69140 and left the untracked roadmap snapshot alone. Read-only MCP found Core 2026.12.3 and the expected service domains, but both Plex players were unavailable. No app data directory or credential overrides were present. No commands or history changes. Migration 0013 and readers.py retain existing roles and add nullable Remote, Plex and discovery mappings and an opt-in Apollo verification flag. Duplicate controllers and misrouted Plex targets are rejected. `uv run --locked pytest -q -W error tests/test_db.py tests/test_readers.py` passed 10 tests including upgrade and restart.

Continue with the shared HA socket, protected readiness report and live ports. Keep identity, autoplay and reader evidence gates closed where observations are missing.

## Production HA and Virtual Living Room · 31 December 2026

- Application wiring in app.py, ha_runtime.py and ha_bus.py shares one authenticated event stream. Registry identities are pinned in 0013. The settings API rejects URL changes that would redirect a retained token. Security review led to registry subscriptions before listing, profile diagnostics, early idle rejection and replacement-device checks.
- ha_player.py, ha_screen.py and plex_observation.py implement the destination and read-only Plex evidence. The shared playback API adds owned stop. The user requires machine verification. Stock HA cannot prove the idle profile, autoplay containment or natural completion, so those gates stay closed. No production switch or PIN workaround.
- ha_readers.py, pairing.py and scan_dispatcher.py route scan-only and presence-aware reports. Apollo uses explicit verification, cancellable writes, readback, stable UID and guarded feedback. Early tag events fail closed. A phone cannot prove a lift.
- dev/living_room/native.py and tests/living_room/test_native.py exercise production ports with the existing peer and library. A positive idle identity exists only in a fixture. An initial overlapping test run conflicted on port 18123. The native peer now requests an ephemeral port through the existing server lifecycle. Direct socket setup had bypassed its serving flag and timed out, which the shared lifecycle fixed. A reader test's non-yielding wait was corrected.
- The first full `uv run --locked pytest -q -W error` passed 869 cases during implementation. After final guards, 72 targeted migration, settings, native, player and reader cases passed. Pyright and Ruff passed during development. Final checks follow below.

Continue by checking the final build and CI against the hardware report. Never treat the simulated idle profile as a household capability.

## Settings, controls and operator guidance · 31 December 2026

- Updated the frontend settings, Plex setup, pairing and playback flows with separate role fields, non-mutating readiness, identity limits and a card-specific stop. Existing templates and tokens remain in use. A selector matching multiple readiness messages was scoped to its own warning. Refreshed the confirmation screenshot and added a destination screenshot from Storybook fixtures, including its Docker source context entry.
- README, ARCHITECTURE, MILESTONES, API, device guide and room hardware report now distinguish live capabilities from simulation. Reviewed the control paths. No direct Plex player driver, ADB, MQTT or ESPHome transport or fallback flag existed to remove. android_tv.py and plex_playback.py remain the shared policy checks. plex_probe.py is a read-only CLI with existing tests. The room's independent virtual clock and adapters remain development-only. Removed obsolete no-driver guidance.
- `npm test --prefix frontend` passed 129 tests. The production, room and Storybook builds passed. `python3 scripts/check-production.py frontend/dist`, the rob-docs link checker, version check and diff checks passed. Playwright in the pinned Docker image passed all 42 tests at 390 and 1440 px, including keyboard, readiness, stop and theme checks. Inspected both new screenshots. No physical tests.

Continue from the [live checklist](docs/development/living-room/hardware.md#next-authorised-run). Keep machine identity mandatory. Request approval before any device command or change to history.

## Room recording and delivery checks · 31 December 2026

The production suite passed 877 tests with warnings as errors, Ruff lint and format checks, Pyright, wheel and sdist build and production wheel inspection. The local Docker build and networkless smoke passed. In review I found the scenario recorder could turn the new stop request into play. Updated the room destination, scenario, schema, household, recorder and scenario guide to support `stop_card` and refuse export of failed stops. The first replay check correctly refused an unfinished server transition. Draining the virtual clock before ending the recording fixed the fixture. The 76 recording, lifecycle and schema tests passed with warnings as errors. No device commands or history changes.

Continue with the hardware checklist after [PR #7](https://github.com/mravalanche/beepcorn/pull/7) passes CI and merges to develop. Record only redacted observations and retain the hardware gates.

## Virtual Living Room WebKit follow-up · 31 December 2026

[PR #7](https://github.com/mravalanche/beepcorn/pull/7) merged as 9b2d768 after 879 backend tests and all required checks passed. [Develop CI](https://github.com/mravalanche/beepcorn/actions/runs/52957747343) also passed. The standard workflow published only the development image. All 13 presets replayed twice. The seed 27 resilience check passed 120 tests and two synthetic days of 10,000 titles, 1,000 interactions and 20 restarts each.

The extended browser command `./scripts/living-room test --browser --suite full --repeat 3` passed 27 cases then stopped on the second WebKit visual journey at queue navigation. The phone test reached the desktop link branch in frontend/room/e2e/onboarding.ts because the immediate visibility check could run before either navigation control mounted. The helper now waits for a visible main navigation or menu and cards.ts asserts arrival at /print. No timeouts, retries or household code changed. `npm run build:room --prefix frontend`, `git diff --check` and three isolated `./scripts/living-room test --browser --suite visual-webkit --repeat 3` cases passed. The complete repeat run is being checked separately.

Continue from the [hardware report](docs/development/living-room/hardware.md). Keep live effects within scoped approval and retain the requirement for machine-verifiable profile identity.
