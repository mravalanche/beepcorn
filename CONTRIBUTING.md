# Contribute to Beepcorn

Use Python 3.12 or newer, [uv](https://docs.astral.sh/uv/) and Node 22.12 or newer. Run the relevant checks from the repository root.

```sh
uv sync --locked
uv run --locked pytest -W error
uv run --locked ruff check
uv run --locked ruff format --check
uvx --from pyright==1.1.408 pyright --pythonpath .venv/bin/python src tests dev/living_room
uv build --no-sources
uv run --locked python scripts/check-production.py dist/*.whl
```

The tests use temporary SQLite data and integration fixtures. Some Home Assistant tests open a loopback socket. Use synthetic library data, test tokens and fictional household names in tests, stories and examples.

## Test a household journey

The [Virtual Living Room](docs/development/living-room/README.md) runs the app with a fictional catalogue, readers and players. Use it to reproduce a fault, review the scene or try a policy without hardware. Follow the [test guide](docs/development/living-room/checks.md) for isolated browser runs and the [scenario guide](docs/development/living-room/scenarios.md) for replay. CI requires a two-tab journey and repeatable presets alongside the existing checks. Keep real integration tests separate and explicitly authorised.

## Run the backend

```sh
uv run --locked uvicorn beepcorn.app:app
curl --fail --silent --show-error http://127.0.0.1:8000/health
```

This serves the backend and API schema. It uses `./data/beepcorn.db` by default and applies migrations on startup. Set `BEEPCORN_DATA_DIR` to a writable directory to isolate experiments. Run `uv run --locked python -m beepcorn.db` to apply migrations separately.

The browser needs the built frontend and HTTPS to use protected routes. Use the [Compose setup](docs/install.md), or build the frontend, point `BEEPCORN_WEB_DIR` at `frontend/dist`, and start Uvicorn with `--ssl-certfile` and `--ssl-keyfile` for a certificate trusted by your browser. Generate any setup secret against the same data directory. The Vite configuration has no API proxy.

## Work on the frontend

Run these commands from the repository root.

```sh
npm ci --prefix frontend
npm test --prefix frontend
npm run build --prefix frontend
python3 scripts/check-production.py frontend/dist
npm run build:room --prefix frontend
npm run build-storybook --prefix frontend
```

Use `npm run storybook --prefix frontend` for the fixture-based component library. The app follows the system theme until the user chooses an override in the browser. Fonts and licence notices are bundled locally. Follow the [design direction](design/DESIGN.md) and reuse primitives and semantic tokens.

After changing the mascot in `frontend/src/ui/brand-mark.svg`, regenerate the
browser icons with `uv run --locked --with resvg-py==0.6.0 python scripts/generate-icons.py`.
The SVG renderer is only needed for this step. Check the 16 and 32 pixel
versions against light and dark backgrounds and commit the generated files
in `frontend/public` with the artwork.

After building Storybook, run the Chromium checks in the same browser environment as CI.

```sh
docker run --rm --shm-size=256m -v "$PWD/frontend:/work" -w /work \
  mcr.microsoft.com/playwright:v1.58.2-noble npm run test:visual
```

CI checks the backend, frontend, browser behaviour, screenshot comparisons and container build. Run an isolated image smoke check.

```sh
docker build -t beepcorn:ci .
bash scripts/smoke-image.sh beepcorn:ci
```

To check first use in Chromium, install the frontend dependencies and make
sure the Playwright image above is available locally. Run this from the
repository root after building the application image.

```sh
bash scripts/smoke-browser.sh beepcorn:ci
```

The check creates a disposable app container with no external network,
shares its loopback with Chromium and simulates the HTTPS proxy. It claims
the empty installation, signs in and checks that playback defaults survive
a page reload. It does not test your proxy, certificate or real devices.

## Probe Plex access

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

## Rebuild print fonts

The PDF renderer uses static bold Latin subsets derived from the locked
Fontsource packages. To regenerate them, install the frontend dependencies
and run the font preparation script.

```sh
npm ci --prefix frontend
uv run --locked --with 'fonttools[woff]>=4,<5' scripts/prepare-print-fonts.py
```

The script retains the bundled SIL Open Font License notices. The print
brand mark is a transparent 192 px raster of the shared Beepcorn SVG in
`frontend/src/ui/brand-mark.svg`.

## Project references

- [Product decisions](SPEC.md) describe the intended app and future behaviour.
- [Architecture and device checks](ARCHITECTURE.md) cover integration boundaries and live verification.
- [Milestones](MILESTONES.md) and the [progress log](PROGRESS.md) record delivered slices and pending work.
- [Licensing and release checks](LICENSING.md) cover source access, notices and the release dry run.

Keep the private reference boards local. Report simulated and live verification separately. Software contributions use the project's [AGPL-3.0-only licence](LICENSE).

## Branches and releases

Start from the latest integration branch. For example, run `git fetch origin` and `git switch -c feature/card-preview origin/develop`. Open a PR to `develop` with a Conventional Commit title such as `feat: preview a card`. Use `fix:` for corrections and mark breaking changes with `!` or a `BREAKING CHANGE:` footer. Squash feature PRs so their titles appear in release history.

Both protected branches require a PR, resolved conversations and a green **CI required** check. There is no reviewer quota or administrator exception. Keep merge commits available on both branches. Only `main` requires the head to be up to date so a back-merge never requires putting development work into production first.

### Check a change

The delivery tests require Bash, Git and jq on Linux. Run `python3 scripts/check-version.py` with Python 3.12 and `bash scripts/audit.sh` from the repository root. The audit needs network access. Review unfixed Python advisories in the log. Fixable Python findings and high or critical npm findings block CI.

In addition to the application checks above, CI scans the clean Git archive for secrets and scans both Debian images for fixable high and critical vulnerabilities. GitHub also scans pushes for secrets. Buildx produces one OCI archive. CI compares the bundled source with the Git archive, inspects native libraries and labels, and smoke-tests each platform including public source access. The arm64 run uses QEMU. Skipped, cancelled or failed mandatory jobs block the aggregate check.

### Configure automation

Create a fine-grained token limited to this repository with read and write access to **Contents**, **Pull requests** and **Issues** for branch updates, releases, PRs and labels. Store it as the Actions environment secret `RELEASE_PLEASE_TOKEN` in **release-automation**, restricted to the `main` branch. Keep it out of repository-wide secrets. PRs created with this token trigger CI and the sync merge triggers the development push workflow. A missing token stops automation. The built-in workflow token handles source uploads and GHCR writes in separate jobs. No registry password is needed.

After the first successful development push, check [GitHub Packages](https://github.com/mravalanche?tab=packages). Confirm Beepcorn links to this repository, inherits its Actions access and has the intended visibility. Check the package description points to the public `/source` download and matching GitHub release. Keep the package private until distribution is authorised.

### Promote and release

1. Merging into `develop` runs CI again. Only a passing push can publish `ghcr.io/mravalanche/beepcorn:dev-<full commit SHA>`.
2. When production promotion is authorised, manually open a PR from `develop` to `main`. Review the complete diff, passing checks and [licensing checklist](LICENSING.md). Choose **Create a merge commit**.
3. After successful main CI, Release Please opens or updates a release PR. Review the semantic version, changelog, manifest, Python and npm manifests and locks, and Docker default. FastAPI uses installed package metadata. Only merge the release PR when ready to publish. Neither production PR merges automatically.
4. On that merge, passing main CI lets Release Please create the GitHub release and protected `vMAJOR.MINOR.PATCH` tag. The workflow checks the tag against the exact tested main commit and latest release, uploads `beepcorn-source.tar.gz`, `SHA256SUMS` and `image-digests.txt`, then copies the verified OCI archive with digests preserved. Check the full version, major, major.minor and `latest` image tags against the recorded index digest. Download the archive and checksum file together and run `sha256sum -c SHA256SUMS`.
5. Every main update opens or reuses a sync PR to `develop` when needed. It merges with a merge commit only after that PR's own CI succeeds and GitHub reports a clean merge. For a conflict, merge main into a temporary branch based on develop, resolve it there and PR that branch back to develop with a merge commit. Retry **Sync main to develop** on `main` after fixing failures.

For failed uploads or publishing, rerun **failed jobs** within the seven-day artifact retention period. Existing release files and immutable image references must match. Investigate discrepancies without moving a tag or overwriting an asset. A manual **Release dry run** checks a version-matched tag reachable from main without publishing.
