# Beepcorn 🍿
*Tap. Watch. Enjoy.*

A self-hosted app for making physical film and TV cards and playing them on a TV with one tap. Development has started with a service liveness endpoint. Keep the reference boards local until reviewed for publication.

## Local development

Install [uv](https://docs.astral.sh/uv/) and Python 3.12 or newer, then run

```sh
uv run --locked pytest
```

The tests exercise the app in-process without Plex, Home Assistant or devices.
Run lint and formatting checks with `uv run --locked ruff check` and
`uv run --locked ruff format --check`.

To run the service locally, use `uv run --locked uvicorn beepcorn.app:app`
and visit `http://127.0.0.1:8000/health`. The endpoint returns
`{"status":"ok"}` when the application can serve requests.

## Start here

Give Codex this prompt in a fresh session.

> Read AGENTS.md and PROGRESS.md. Take the next ready milestone from MILESTONES.md. Read the relevant requirements and design notes. Complete just that slice, run its checks and update PROGRESS.md. If hardware is unavailable, write a reproducible check and mark it pending. Never claim hardware results from mocks. Finish with evidence, remaining risks and the exact next prompt.

- [Product decisions](SPEC.md)
- [Technical design and device checks](ARCHITECTURE.md)
- [Visual rules](design/DESIGN.md) and [starter tokens](design/tokens.json)
- [Light](design/light.png) and [dark](design/dark.png) approved directions
- [Build sequence](MILESTONES.md) and [handover](PROGRESS.md)

Release target is a documented, public, versioned GHCR image for linux/amd64 and linux/arm64. See [release checks](LICENSING.md). No live credentials, household names or real library data belong in this repository.

## Licence

Beepcorn software is licensed under the [GNU Affero General Public License, version 3 only](LICENSE) (`AGPL-3.0-only`). It comes without warranty to the extent permitted by law. Contributions to the software use the same terms. See [LICENSING.md](LICENSING.md) for distribution and asset guidance.
