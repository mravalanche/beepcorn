# Virtual Living Room evidence

All results use fictional data. [Hardware readiness](living-room/hardware.md) records the pending observations and product milestones. Use the [test guide](living-room/checks.md) to reproduce results. The [plan](virtual-living-room.md#12-verification-and-acceptance-criteria) defines the acceptance criteria and command groups.

## Coverage

Python node IDs are relative to [tests/living_room](../../tests/living_room). Browser filenames are relative to [frontend/room/e2e](../../frontend/room/e2e). The browser and headless cases use the same household services. The browser exercises navigation and visible recovery. The parameterised cases inspect intermediate effects, negative paths and exact boundaries. Preset links point to the files used by the CLI and workbench.

| Row and owner | Representative evidence | Expected observation | Hardware still needed |
| --- | --- | --- | --- |
| Continuous 1–15 · 43 | `test_journey.py::test_uninterrupted_clean_household`, `journey.pw.ts` film and series | One installation from claim to actual PDF, write, readback, held repeat, ordered wake, matching session, history, cues, end action and restart. Durable cards, print state and Activity survive. No restored authority. | Household rehearsal |
| J1 · 41–42 | `test_journey.py::test_auth_off_and_invalid_integration_credentials`, `test_host.py::test_host_claim_discovery_and_scheduled_refresh`, `household.pw.ts`, `auth-off.pw.ts` | Two distinct locks, secure claim, denied writes, masked tokens, scoped discovery, local requests only | Live sign-in, HA discovery |
| J2 · 42–43 | `test_journey.py::test_uninterrupted_clean_household`, `test_plex_transport.py::test_frozen_poster_and_offline_pdf`, `cards.ts`, `pairing.ts` | Individual and batch designs, poster, upload, actual revisions, nine-up A4 and Letter bytes, explicit print status and both pairing orders | Printer, pouch and physical tags |
| J3 · 44 | `test_policies.py::test_j3_film_default_override_and_inherit_exact_stop_point`, `test_policies.py::test_j3_seeded_exhaustion_skips_last_and_retains_watch_history`, `policies.pw.ts`, [film night](../../dev/living_room/presets/film-night.json) | Exact offsets, unfinished and missing episodes, Plex order, seeded exhaustion, inheritance and preserved history | Plex progress and restrictions |
| J4 · 44 | `test_policies.py::test_j4_rescan_controls_do_not_create_a_new_grant`, `test_boundaries.py::test_j4_web_approval_is_scoped_and_one_use`, `policies.pw.ts`, [episode evening](../../dev/living_room/presets/episode-evening.json) | Same-item controls preserve grants. Deliberate next has a new budget. Switch approvals cannot cross sources. | Player queues, autoplay and wake |
| J5 · 45 | `test_boundaries.py::test_j5_phone_mismatch_retry_then_replace`, `test_boundaries.py::test_j5_duplicate_writer_and_partial_batch`, `boundaries.pw.ts`, `recovery.pw.ts`, [interrupted write](../../dev/living_room/presets/interrupted-write.json) | No play from invalid, provisioning or resting tags. Only verified readback advances. Earlier verified links persist. | Apollo, stickers and phone |
| J6 · 45 | `test_boundaries.py::test_j6_preserve_unrelated_server_stream_and_progress`, `boundaries.pw.ts`, `timeline.pw.ts`, [shared TV](../../dev/living_room/presets/shared-tv.json), [two rooms](../../dev/living_room/presets/two-rooms.json) | Shared effects serialised, independent rooms live, no cross-reader approval or history change | Real multi-client interference |
| J7 · 46 | `test_offline.py::test_offline_reprint_partial_refresh_and_return`, `mobile.pw.ts` | Byte-identical offline reprint and cached search, atomic failed refresh, unavailable title cannot start | Server compatibility |
| J8 · 46 | `test_ingress.py::test_held_reconnect_needs_positive_empty`, `test_journey.py::test_uninterrupted_clean_household`, `mobile.pw.ts` in Chromium and WebKit | Narrow setup, pairing, switch, reconnect, restart, Activity reload and lift | Physical phone usability |
| R1 · 47 | `test_matrix.py::test_r1_start_evidence`, `test_matrix.py::test_r1_no_fallback_or_late_write`, [lost reply](../../dev/living_room/presets/lost-plex-reply.json), [wrong profile](../../dev/living_room/presets/wrong-profile.json) | No retry, alternate user or speculative ownership when an accepted command lacks correct evidence | Actual profile and session attribution |
| R2 · 47 | `test_matrix.py::test_r2_interrupted_replacement_keeps_saved_binding`, `test_ha_bus.py::test_two_reconnects_replace_both_streams_and_never_replay`, [held reconnect](../../dev/living_room/presets/held-reconnect.json) | Reject missing, reordered or stale frames. Incomplete writes do not bind. Missing cues cannot replay playback. | HA ordering and physical readback |
| R3 · 47 | `test_matrix.py::test_r3_one_preparation_deadline_and_independent_study`, `test_matrix.py::test_r3_only_explicit_tv_wake_qualifies_for_off`, [slow wake](../../dev/living_room/presets/slow-wake.json) | At most one command per missing state, shared deadline, fail closed on conflicting readiness | Input and wake source |
| R4 · 48 | `test_races.py::test_r4_two_requests_one_player`, `test_races.py::test_r4_presentations_before_prompt_cannot_confirm_each_other`, `test_stale_work.py::test_rebinding_revokes_admitted_command`, [changing cards](../../dev/living_room/presets/changing-cards.json) | Both release orders, no inherited confirmation or stale binding, settings and reader changes fence delayed effects | Timing on real readers |
| R5 · 48 | `test_lifecycle.py::test_unplanned_autoplay_is_a_breach_even_if_stopped_immediately`, `test_races.py::test_r5_intervention_after_end_command_admission`, [parent remote](../../dev/living_room/presets/parent-remote.json), [interrupted off](../../dev/living_room/presets/interrupted-off.json) | Even transient extra playback revokes capability. Duplicate ends cannot grant more episodes. No late home or off. | Autoplay and power safety |
| R6 · 48–49 | `test_races.py::test_r6_repeated_restart_never_recovers_authority`, `test_persistence.py::test_no_restored_approval_authority_or_repair_of_interrupted_write`, [overnight](../../dev/living_room/presets/overnight.json) | No restored lease, approval or automatic command. Bounded tasks, queues and sockets. | Reconnect after physical interruption |

## Regression checks

- **Time.** `test_timing.py::test_confirmation_boundary`, `test_timing.py::test_pairing_lease_boundary`, `test_deadlines.py::test_parked_operation` and `test_races.py::test_r5_end_deadline_with_a_cancelled_tie` straddle deadlines. `test_web_timing.py::test_live_play_settles_before_advancing_past_its_deadline` compares a single jump with two advances.
- **Device state.** `test_stale_work.py::test_ha_delay_does_not_block_restart_or_shutdown` covers connect, subscribe and snapshot. `test_stale_work.py::test_lost_episode_before_profile_change_leaves_client_alone` checks the viewer at the point of effect. `test_buffering.py::test_live_buffer_revokes_ownership_and_blocks_scans` and `controls.pw.ts` check frozen progress and conservative recovery.
- **Replay.** `test_recording.py::test_clean_claim_aliases_pairing_time_and_remote_round_trip`, `test_workbench.py::test_restart_comparison_ignores_host_epochs`, `test_workbench.py::test_another_tab_cannot_replace_the_reviewed_reset` and `workbench.pw.ts` check semantic round trips, stale selection, failed expectations and safe reproduction.
- **Isolation.** `test_access.py::test_slow_upload_rechecks_session`, `test_host.py::test_no_external_origin_credentials_or_poisoned_discovery`, `test_boundary.py::test_normal_app_has_no_room` and `test_projection.py::test_projection_does_not_echo_household_or_untrusted_evidence` check ingress and output. [Delivery tests](../../tests/test_delivery.py) reject missing or unsuccessful gate results and sensitive failure artefacts.
- **Visuals.** The [review log](living-room/visual-review.md) records engines, viewports, themes, reviewed images, findings and untested accessibility conditions.

## Run history

- **Baseline** · On 30 December 2026 at `56d4c1f`, P and F passed with 281 Python and 75 frontend tests. This baseline predates the room.
- **Review** · Fresh checkouts of `843339b` passed P (796), F (117), 28 Storybook browser checks, R (13 presets twice), L (117 cases and two extended trials) and the first full browser pass. The hosted image job verified both architectures. Hosted ShellCheck flagged indirectly called traps and option validation. The launcher fix is in `115d185`. Further review reproduced stale viewer selection, recording and replay issues, a hidden barrier and inaccurate capability reporting. See `8515951`, `d24206a` and `49ae6d0`.
- **Integration** · `30c373e` includes mobile navigation from `78bb825`. The original mobile baselines and compact dialog changes were retained. The final verification below supersedes earlier runs.
- **First rehearsal** · At `b24253a`, [CI required passed](https://github.com/mravalanche/beepcorn/actions/runs/52864133622), as did 811 local Python tests, the wheel and the two mobile journeys. From a clean clone, `up`, `status`, the [TLS smoke](../../dev/living_room/smoke.py), app restart, clean reset and `down` passed. Disposable family mode also passed. With `--persist`, the held film and 11,111 ms offset survived app restart, a Docker restart of the room process and retained down/up. Each time, the controller lost authority and a repeated report caused no start. Both reset modes and confirmed destruction removed the test household and public certificate.
- **Guide examples** · At the same revision, replayed the two complete JSON examples through `run --stdin --repeat 2` and `slow-wake` twice with seed 27. They produced 54, 45 and 53 events respectively. Changing the final count in `wake-check` to two failed at step 8 with one actual attempt. The race example matches the start of `shared-tv`. Regenerating the client contract left no diff.
- **Visual follow-up** · Inspection of the integrated mobile menu layout and both sets of sheets exposed an incorrect blank sticker description between write and verification. `test_projection.py::test_phone_write_lift_and_lost_readback` reproduced this. The correction in `e89c314` covers phone and programming-reader writes, including lost verification.

## Verification environment

Linux x86_64, Docker Engine 29.1.3, Compose 2.40.3, uv 0.13.7, Python 3.12, Node 22.22.1 and Playwright 1.58.2. The CLI and [command groups](virtual-living-room.md#command-key) use the locked dependencies. Reviewers checked isolation, production scope, scenario replay, deferred effects, timing, navigation, failure recovery and documentation against the plan. A local test port collision and interrupted parallel browser processes were excluded from pass counts. The clean suites run with one host Python process and serial browser cases.

### Corrected implementation · e89c314

- [CI required](https://github.com/mravalanche/beepcorn/actions/runs/52865167832) passed the six-job gate, including the networkless room check and amd64 and arm64 source verification. Release and publication jobs were skipped.
- In a networkless Playwright container Firefox 146.0.1 rejected the issuer for both URLs before import. It loaded both pages after importing the public CA into its disposable NSS profile and rejected both again after deleting the profile. No system trust was changed. The graphical certificate dialogue was not exercised.

### Final checks · 31 December 2026

All application, room and browser code is unchanged since `e89c314`. A host temporary storage quota interrupted an earlier run. Moving test artefacts to a private directory on a larger filesystem exposed the Unix socket address limit in one test. Reproduced it in a networkless container and verified the fix in `0a979b9`. It uses a short relative socket name in the same private test directory.

| Group | Checkout and result |
| --- | --- |
| P | Fresh `0a979b9`. 811 tests passed with warnings as errors in 307 s. Version, Ruff checks and formatting, Pyright including the room, sdist, wheel and production boundary checks passed. Actionlint 1.7.12, ShellCheck and the repository audit policy passed. pip-audit reported Pillow CVE-2026-137940 with no listed fix. npm audit reported no vulnerabilities. |
| F | Fresh `0a979b9`. Locked install, 122 Vitest cases, both builds, production bundle scan and Storybook build passed. Chromium passed 42 Storybook checks. WebKit passed 38 with `--browser=webkit --grep-invert 'reference collection'`, excluding the four Chromium pixel references. |
| R | Fresh `0a979b9`. All 13 presets passed `run --all --repeat 2` with seed 27. Each pair matched its normalised evidence. |
| L | Fresh `0a979b9`, seed 27. 120 fault, race and timing cases passed. Two 24-hour trials matched, each with 10,000 titles, 21 refreshes, 1,000 interactions across two rooms, 20 restarts and 10,751 events. |
| Launch and cleanup | Second checkout `0a979b9`. Repeated clean and disposable family startup, household setup, both sign-ins, retained family playback, app and container restart, down/up, both resets and confirmed destruction. Preserved the same position and held state with no replay or authority. `check-room-ownership.sh` rejected a foreign volume. `check-room-proxy.sh` passed two TLS hops, invalid origins, session protection and immediate event streaming. No external proxy was configured. |
| D | Clean Git export of `651c9e2`. Validated production Compose and built an untagged local image. The verifier matched every source file and byte. Image and browser smokes passed as a non-root app, including health, SPA, PDF, licence, public archive, mobile menu and sign-in. The production browser smoke simulates HTTPS. The room journeys use actual TLS. [Hosted CI](https://github.com/mravalanche/beepcorn/actions/runs/52867887868) passed all six jobs and the required aggregate. |
| B | Fresh `e89c314`, the final room and household code. `test --browser --suite full --repeat 3` passed 42 of 42 cases across three consecutive projects, one worker and no retries. Each pass included both uninterrupted journeys, auth off, recovery, recording, mobile Chromium and touch WebKit, and both visual matrices. The independent visual review covered 128 layouts and retained 34 examples. |

### Extended run measurements

Both runs used the same Linux x86_64 Python 3.12.16 process. It retained the first bounded trace for the comparison. Each run started and finished with one task and two sockets. Active checkpoints held 14 tasks and seven sockets. Both peaked at two streams and a backlog of 117.

| Run | Cold start | Ready | Refresh | Elapsed | CPU time | Peak RSS | Growth from ready |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 12 ms | 0.93 s | 0.30 s | 22.25 s | 22.37 s | 151.1 MiB | 30.5 MiB |
| 2 | 9 ms | 0.92 s | 0.27 s | 22.94 s | 23.01 s | 189.2 MiB | 19.4 MiB |

Both stayed within the [measured budgets](living-room/checks.md#before-review). The results describe these bounded trials on this runner. Real client resource usage, network timings and playback guarantees remain [unverified](living-room/hardware.md).
