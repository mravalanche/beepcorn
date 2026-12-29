# Contribute to Beepcorn

Use Python 3.12 or newer, [uv](https://docs.astral.sh/uv/) and Node 22.12 or newer. Run the relevant checks from the repository root.

```sh
uv sync --locked
uv run --locked pytest -W error
uv run --locked ruff check
uv run --locked ruff format --check
uvx --from pyright==1.1.408 pyright --pythonpath .venv/bin/python src tests
uv build --no-sources
```

The tests use temporary SQLite data and integration fixtures. Some Home Assistant tests open a loopback socket. Use synthetic library data, test tokens and fictional household names in tests, stories and examples.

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
npm run build-storybook --prefix frontend
```

Use `npm run storybook --prefix frontend` for the fixture-based component library. The app follows the system theme until the user chooses an override in the browser. Fonts and licence notices are bundled locally. Follow the [design direction](design/DESIGN.md) and reuse primitives and semantic tokens.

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
