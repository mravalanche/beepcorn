# Beepcorn working agreement

Read PROGRESS.md first. Pick one ready milestone only unless the user asks for more. Use SPEC.md for user decisions, ARCHITECTURE.md for proposed boundaries and design/DESIGN.md for every UI task. Keep hardware results separate from simulations. Do not publish, push, change real devices or affect viewing history without appropriate user authorisation.

Aim for 30–60 minutes of focused work. If the next slice looks larger, split it in PROGRESS.md into independently verifiable parts before coding. Leave time for tests and a handover. Do not spend a session waiting for unavailable hardware. Record the exact missing check and advance independent work in the next session.

Reuse templates and primitives. No per-route styling hacks, hardcoded household settings or secrets. Write behavioural tests with deterministic fixtures. Run relevant tests, lint, types and build checks. Record commands actually run and failures. Do not mark simulated integrations hardware-verified. Update PROGRESS.md after each slice with changed files, decisions, risks and one paste-ready continuation prompt. Respect existing uncommitted changes.

Use AGPL-3.0-only for Beepcorn software. Follow LICENSING.md for source access, dependency review and releases. Preserve existing notices and keep source links usable in self-hosted deployments.

## GitHub delivery

Start every feature or fix from current `origin/develop`. Use a short-lived branch and a Conventional Commit PR to `develop`, normally squash-merged. Never push directly to `develop` or `main`, override checks, rewrite history or bypass unresolved conversations. Require `CI required` to pass.

Only open a promotion PR from `develop` to `main` on explicit instruction. Use merge commits for promotions, reviewed Release Please PRs and `main` back-merges. Never enable automatic merging on a promotion or release PR. Leave failed or conflicting synchronisation PRs for manual review. Never move or delete release tags. Do not publish, create a tag or approve a production release without explicit authorisation.

Follow [the release guide](CONTRIBUTING.md#branches-and-releases). Preserve the version checks, pinned Actions, read-only PR jobs, main-only token boundary and verified multi-platform OCI archive. Never rebuild after verification or give development images stable tags. Keep the corresponding source, checksums and digests available.
