# Run the room checks

Use the [local Docker prerequisites](README.md#try-a-tap). Run from a clean checkout with the [contributor tools](../../../CONTRIBUTING.md). The interactive demo can stay open during isolated browser and headless runs. Stop it before running the optional proxy rehearsal. Host Python tests use a private loopback peer on port 18123. Run one host suite at a time.

## Pick a check

| Question | Command |
| --- | --- |
| Can I claim, pair and play an episode with HTTPS and two real tabs? | `./scripts/living-room test --browser --suite smoke` |
| What happens on a phone? | `./scripts/living-room test --browser --suite mobile-webkit` |
| Can I reproduce all shipped scenarios? | `./scripts/living-room run --all --repeat 2` |
| Can I reproduce a custom recording? | `./scripts/living-room run --stdin --repeat 2 < beepcorn-scenario.json` |
| Does teardown refuse a foreign volume? | `bash scripts/check-room-ownership.sh` |
| Does a second TLS hop preserve origin checks and live updates? | `bash scripts/check-room-proxy.sh` |

Run `npm ci --prefix frontend` before browser checks. The launcher mounts the frontend read-only for Playwright. Avoid changing its dependencies while tests run. Headless replay and resilience build dependencies in Docker.

## Before review

1. Run the [Python and frontend checks](../../../CONTRIBUTING.md), including warnings as errors, Ruff, Pyright, both frontend bundles, wheel inspection and Storybook comparisons. Check the [reviewed views](visual-review.md) in both themes.
2. Rebuild the production image from tracked files and run the [image and browser smoke checks](../../../CONTRIBUTING.md#work-on-the-frontend). The production smoke simulates a secure proxy. The room tests use real TLS with a temporary issuer. The production image must still serve the complete corresponding source without enabling simulation.
3. Run these commands and keep each result, including failures.

```sh
./scripts/living-room test --browser --suite full --repeat 3
./scripts/living-room run --all --repeat 2
./scripts/living-room test --suite resilience --seed 27 --repeat 2
```

The full browser run uses a serial worker, fresh contexts and no retries. It covers claim, auth off, print, both uninterrupted journeys, policy and boundary cases, recovery, controls, timeline, replay, mobile and visual inspections. Each pass gets a new project. Cases reset to clean or family before issuing new access codes. The app has only loopback. The browser shares a separate networkless namespace with the TLS gateway. The browser profile and issuer disappear at teardown. Review directories contain only guarded scene captures.

The [extended profile](../../../dev/living_room/soak.py) runs fault and race tests before two simulated days. Each trial includes a 10,000-title library, 1,000 interactions across two rooms and 20 restarts. It reports readiness, refresh time, tasks, sockets, memory, CPU, event backlog and trace counts. It checks the normalised trace against the first run. The initial Linux budget allows 120 s wall time, 90 s CPU, 15 s to readiness, 5 s for a refresh, 288 MiB peak RSS and 64 MiB growth from the ready checkpoint. A separate 900 s watchdog limits a stalled trial. Investigate any growth or divergence before changing a threshold.

## Diagnose a failure

- For a disk quota error, check the space available to your user in `/tmp`. Pytest keeps recent databases and each visual suite prints a directory of review images. For a repeat run set `TMPDIR` to an absolute path to a private directory on a local filesystem with space for both. Docker needs access to this directory for the browser mounts. Remove only your own superseded artefacts.
- For a browser failure, use the printed case name after `--suite`. For the initial clean print case use the full suite. The restricted reporter emits the engine, stage, file, line and duration. Check the matching [browser step](../../../frontend/room/e2e), snapshot and recent event chain. Do not turn on traces, raw requests, screenshots of inputs, videos or HTML reports.
- For a replay failure, keep the seed, failing step, first divergent evidence and order. Run the printed command. Use the original JSON for imports. A preset name alone cannot reproduce an edited file. See [scenario authoring](scenarios.md).
- For stuck actions, check whether time is paused and whether a barrier or deliberate disconnect still applies. Distinguish the simulated device’s state from its last observation. A missing service reply can follow an accepted command.
- For reset or shutdown failures, check the state directory, Docker project labels and [retention rules](../living-room.md#keep-a-family-demo). Preserve a corrupt volume privately while investigating. A new room code cannot repair it.

The [read-only PR job](../../../.github/workflows/ci.yml) checks ownership, runs the two smoke cases and compares every preset twice. It has a 12-minute budget. Only a [restricted JSON summary](../../../scripts/check-room-ci.py) can be attached for five days after a failure. Missing evidence fails the job. The aggregate requires all six results. CI cannot verify physical behaviour.
