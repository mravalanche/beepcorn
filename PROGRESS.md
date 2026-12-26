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

## Next prompt

Read AGENTS.md, PROGRESS.md, MILESTONES.md and the Home Assistant adapter guidance in ARCHITECTURE.md. Implement milestone 06 only against a deterministic local fake WebSocket server. Verify auth failure, state discovery, bounded reconnect and exactly one subscription after reconnect. Reuse the existing settings boundary where needed and keep real Home Assistant and device checks pending. Run pytest, Ruff, the relevant type checks and the package build, then update PROGRESS.md with evidence and the next ready milestone.

## Append per session

- ID, date, status and scope actually covered
- Files changed and decisions
- Verification commands, outcomes and outstanding hardware evidence
- Blockers and next ready ID
- One self-contained continuation prompt
