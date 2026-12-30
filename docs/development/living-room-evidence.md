# Virtual Living Room evidence

The [acceptance contract](virtual-living-room.md#12-verification-and-acceptance-criteria) defines each row. Owners are VLR milestone numbers. The baseline column gives relevant pytest node IDs relative to `tests/`. At `56d4c1f` on 30 December 2026, [P and F](virtual-living-room.md#command-key) passed with 281 Python and 75 frontend tests. These isolated examples leave the integrated evidence in the next column open. Record the revision, command, results, new nodes and preset paths here as they land.

| Check | Owner | Baseline simulation | Integrated simulation still required | Hardware pending |
| --- | --- | --- | --- | --- |
| Continuous 1–15 | 43 | `test_playback_journey.py::test_library_to_verified_episode_after_restart` | Uninterrupted headless and browser runs including restart | Physical 45–46 |
| J1 | 41–42 | `test_auth.py::test_explicit_auth_off_requires_one_successful_same_origin_setup` | Claim, login, settings, isolation and discovery through TLS | Live Plex and HA |
| J2 | 42–43 | `test_pdf_render.py::test_actual_size_grid_and_marks` | Design, local assets, print and pairing in both orders | Printer, pouch and tags |
| J3 | 44 | `test_media_selector.py::test_series_uses_plex_order_after_skipping_completed_episodes` | Selection, inheritance, offsets and histories | Plex progress |
| J4 | 44 | `test_playback_api.py::test_web_and_scan_cannot_confirm_each_other` | Rescans, grants, switch and end policies | Client autoplay and wake |
| J5 | 45 | `test_pairing.py::test_phone_mismatch_requires_lift_and_retry` | Tag lifecycle, failures, expiry, batch and cues | Apollo and phone |
| J6 | 45 | `test_playback_api.py::test_two_readers_and_reconnect_cannot_supply_second_tap` | Shared and independent rooms and viewers | Multi-reader interference |
| J7 | 46 | `test_plex_settings.py::test_interrupted_catalogue_sync_preserves_previous_snapshot` | Inventory changes, outage and offline reprint | Server compatibility |
| J8 | 46 | `test_auth.py::test_password_login_persists_across_restart_and_logout_revokes_session` | Narrow Chromium and WebKit journeys | Physical usability |
| R1 | 47 | `test_sleeping_shield.py::test_single_tap_from_standby` | Start and identity fault matrix | Shield and Plex sessions |
| R2 | 47 | `test_home_assistant.py::test_reconnect_replaces_snapshot_and_restores_one_subscription` | HA and writer fault matrix | HA ordering and NFC |
| R3 | 47 | `test_android_tv.py::test_shared_deadline_no_retry_or_late_launch` | Independent TV, Shield and network faults | Power and readiness |
| R4 | 48 | `test_playback_api.py::test_disconnected_during_acknowledgement_drops_queued_scan` | Both barrier orders and seeded races | Reader timing |
| R5 | 48 | `test_playback_session.py::test_revoke_during_delay` | Manual intervention and transient breaches | Autoplay and TV off |
| R6 | 48–49 | `test_pairing.py::test_ordered_writer_batch_ignores_late_results_and_survives_restart` | In-flight restart, retention and resource bounds | Held reconnect |
| Timing and invariants | 03–05, 48 | `test_pairing.py::test_exclusive_leases_and_expiry` | Exact boundaries, deterministic sequences and forbidden effects | Timing assumptions |
| P, F, D | 28, 51–53 | P and F above | Production separation, builds, image and delivery checks | None |
| B | 35, 41–46, 53 | Storybook build only | TLS, responsive and access review, three clean runs | None |
| R | 38–40, 47–48 | None | Recording and double replay of all presets | None |
| L | 49, 53 | None | Two measured extended runs | None |

See [the separate device checks](virtual-living-room.md#15-hardware-verification-boundaries) for the exact outstanding observations. No simulation closes these checks.

## Timing and inventory

On 30 December, the P pytest run for `feat: propagate cancellable deadlines through playback` passed 325 tests, including the following modules under `tests/living_room/`.

- `test_clock.py::test_chunks_and_ties` and `test_clock.py::test_timeout_and_external_cancellation` check scheduling order and cancellation.
- `test_timing.py::test_pairing_lease_boundary`, `test_confirmation_boundary` and `test_selector_on_both_grants_and_exact_end_delay` cover lease and confirmation edges, both episode choices and the maximum end delay.
- `test_deadlines.py::test_parked_operation` and `test_cue_timeout_does_not_retry` straddle the 2, 5, 15, 30 and 50 second limits. These use isolated adapter fixtures. The R1–R6 checks remain open.
- The same run included `test_library.py::test_profile_histories_and_plex_order`, `test_missing_episode_keeps_season_and_returns_with_progress` and `test_pages_cover_101_and_large_library_without_materialising_previous_pages` for VLR-07. Real catalogue sync at scale remains part of L.

## Running the household

At `c6cb0f0`, 247 room cases passed with warnings as errors and full Pyright, followed by 80 focused cases including the additional destination query test. This covers ASGI claims, synthetic discovery, access expiry, mapping edits during a delayed command, reader retirement, fault hit ordering and delayed responses. Browser trust, retained state and production container checks remain separate gates.
