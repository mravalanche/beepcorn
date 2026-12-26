# Session handover

## Milestone 01 · 2026-12-26 · complete

- Added the uv-managed Python package (`pyproject.toml`, `uv.lock`, `src/beepcorn/`), a FastAPI liveness endpoint at `GET /health`, and AGPL-3.0-only package metadata. Added in-process HTTP tests in `tests/test_health.py`, local commands in `README.md` and ignores for generated files in `.gitignore`.
- Verified from a fresh source copy with Python 3.12.16 and a cached dependency download. `uv run --locked pytest` passed both cases (GET returns 200 with `{"status":"ok"}`; POST returns 405). `uv run --locked ruff check` and `uv run --locked ruff format --check` passed. `uv build --no-sources` built the source distribution and wheel. The wheel contains the licence file and the expected SPDX expression.
- A localhost Uvicorn smoke test returned HTTP 200 with the expected JSON. The initial threaded test client stalled in the sandbox, so the tests use HTTPX's in-process ASGI transport. The sandbox also required approved execution for dependency downloads and the localhost smoke test.
- Hardware is unavailable. Plex profile and session attribution, Shield wake/input and episode limits, and Apollo tag removal and write/readback all remain unverified. Next ready milestone is 11, which uses a temporary local SQLite database and requires no external services.

## Next prompt

Read AGENTS.md, PROGRESS.md, MILESTONES.md and the storage guidance in ARCHITECTURE.md. Implement milestone 11 only. Add the SQLite and Alembic foundation and verify a fresh migration, restart persistence and local data-directory behavior with temporary test data. Run pytest, Ruff and the package build, then update PROGRESS.md with the evidence and next ready milestone. No hardware or live services are available.

## Append per session

- ID, date, status and scope actually covered
- Files changed and decisions
- Verification commands, outcomes and outstanding hardware evidence
- Blockers and next ready ID
- One self-contained continuation prompt
