# Home Assistant control delivery plan

Decision of 31 December 2026. This is the remaining implementation work for the private beta. Use [the product contract](../../SPEC.md), [architecture](../../ARCHITECTURE.md) and [milestone IDs](../../MILESTONES.md). Existing simulations are regression coverage. Track real results separately in the [hardware report](living-room/hardware.md).

## Control boundary

| Owner | Responsibilities |
| --- | --- |
| Beepcorn | Card bindings, selection, confirmation, concurrency, episode budgets, ownership, activity and decisions about when to act |
| Home Assistant (HA) | Every household command through the native HA WebSocket API. TV power and source, Shield wake and Plex launch, Plex client discovery and transport, tag events, reader writes, cancellation and cues |
| Direct Plex connection | Retain sign-in and profile-scoped access, catalogue, artwork, eligibility, progress, session and history reads. Never send playback, queue, client profile or history mutations directly |

Keep cached browsing, design and printing available offline. No direct ADB, Plex Companion, MQTT or ESPHome command fallback. No per-card HA automations, custom YAML or runtime MCP dependency. MCP is an operator tool for development. An HA account or MCP connection does not provision the app's own credentials.

## 1. Establish capabilities and test boundaries (02, 06, 14–17, 21, 33–34)

- Review current develop, CI, the local working tree and the existing Virtual Living Room. Trace web and scan requests through production and simulation before changing ports. Preserve local roadmap files.
- With authorised read-only HA MCP access, inventory integration versions, entities, available actions, supported features and relevant state attributes. Record which observations are unavailable through MCP. Do not print secrets, household IDs, tags, titles or viewing history. Keep the alarm keypad and alarm automations out of scope.
- Exercise Beepcorn's own saved HA connection and Plex onboarding separately when credentials are available. Verify token-backed HA Plex integration, matching Plex server, restricted libraries, paging, artwork, refresh and offline cache. Distinguish a successful discovery from a controllable client.
- Before live effects, obtain scoped approval for the devices, test window, disposable tags, test profiles, synthetic media and history impact. Group tests into a short operator checklist. If access or equipment is missing, complete independent work with fixtures and list exactly what remains. Never invent a live pass.

## 2. Prove the riskiest path first (03–05, 24, 26–27)

Use **Play on…** with an awake Shield, Plex already open and a single test film. No NFC prerequisite. Probe the installed HA version before committing to payloads.

1. Resolve one exact item under the intended account. Prefer stable Plex keys where supported. Test duplicate titles, remakes, multiple libraries and unavailable items. Reject ambiguous results. Send one HA `media_player.play_media` request to the Shield's **Plex client entity**. Do not target the Android TV Remote entity for content.
2. Check the expected destination, user and competing playback before effects. Exercise `username` using authorised test profiles. Verify active client identity, server session and progress after stopping separately. A server-side user context does not prove a client profile switch. Test wrong, unknown, PIN-restricted and already-selected profiles. No owner fallback, PIN automation or blind key sequences. If switching cannot be proven, document the constraint for a product decision and block unsafe starts.
3. Treat HA acknowledgement as submission only. Correlate fresh session evidence to the request, player, account, item and current binding. Reject stale, ambiguous and conflicting observations. On timeout reconcile before another command. Never replay an uncertain start on reconnect.
4. Verify start from zero, resume offset, pause, resume, stop, restart and deliberate next through HA. Keep the existing selector for ordered TV progress, exhaustion and per-card overrides. Test actual progress attribution, including when HA and Plex disagree.
5. Request one explicit episode at a time with continuous play disabled. Grant the next only after verified natural completion of the owned stream with budget remaining. Resumes count. Manual stop, intervention, loss of state or ambiguous end cancel continuation. Do not use a timer or a reactive stop as the limit. Test limits 1 and 2 with client autoplay on and off, near-end resume and the entire post-play interval. Even a transient extra start fails. Gate TV playback on a proven constraint. Document any required client setting and how it is verified.

## 3. Wire the production destination (06–08, 21, 25–28, 34, 38–39)

- Extend existing settings, API, validation and UI for distinct TV power, input/source, Android TV Remote, HA Plex client and client discovery button as applicable. Support shared roles and shared destinations. Preserve existing mappings on upgrade. Prompt for missing or ambiguous references without guessing. Test migrations, restart and reconfiguration.
- Reuse the HA connection and application lifecycle. Authenticate, subscribe once, reconcile snapshots after reconnect and shut down cleanly. Handle attribute-only changes that affect readiness or identity. Separate observation from permission to control. Expose a non-mutating readiness check and actionable reasons for unavailable capabilities.
- From standby, check for unrelated activity, wake only what is necessary, select input, launch `plex://` via Android TV Remote, scan clients through HA if needed and wait for the right controllable Plex client. Use bounded deadlines and observed readiness. Skip satisfied steps. Test slow start, wrong input, intervening users, disappearing entities and an unavailable server.
- Register live adapters through the existing application ports. Keep the same dispatcher, locks and confirmations for web and physical requests. Recheck ownership before each effect. Only allow delayed power-off for an explicitly woken TV still under Beepcorn's control. Exercise all end policies, including leaving Plex open and returning home.

## 4. Deliver the phone path, then Apollo (09–10, 22–23, 28, 37)

- Subscribe to HA `tag_scanned` events and match the configured scanner device and opaque tag ID. Ignore unrelated devices and malformed events. Verify an iPhone-written HA URL on a disposable sticker through the Companion app, including the iOS notification step. Use a compatible NDEF writer if the app cannot supply the chosen ID.
- Separate scan-only devices from presence-aware readers. A second event or elapsed time never proves removal. Suppress provisioning scans and duplicates. Block physical confirmation and any pairing step requiring unavailable evidence. Offer explicit web confirmation for web requests only. Test a real phone scan with a safely provisioned binding. If the phone alone cannot complete pairing, report the precise missing signal and keep the web path usable.
- Implement Apollo through HA discovery and representative fixtures now. Discover device-specific `write_ha_tag`, cancellation, write result, Tag Present, last tag, light and buzzer capabilities. Verify the expected ID by readback before binding. Exercise replacement, wrong sticker, held tag, lift, interrupted writes, reconnect, cancellation, mute and cue ordering. Keep unverified features gated until physical checks pass.

## 5. Retire obsolete paths and prove delivery

- Trace imports, registrations, settings, dependencies, fixtures, tests and documentation. Remove demonstrably unused direct-control code, duplicate orchestration, obsolete flags and stale setup advice. Record what was removed or why nothing qualified. Preserve supported APIs, migration history, Plex reads and authentication. Review `plex_playback.py` and `android_tv.py` by behaviour. Their checks and protocols may remain useful behind HA.
- Extend the Virtual Living Room with realistic HA service calls, event ordering, failures and Plex read evidence. Keep it isolated from production. Add regression tests that fail on direct player commands, duplicate subscriptions, command retries after uncertain results and controls issued after ownership loss. Verify both web and scan paths reach the same adapter.
- Follow [CONTRIBUTING](../../CONTRIBUTING.md) and AGENTS.md. Run relevant backend, frontend, migration, simulation, documentation and container checks, then all required CI gates. Update setup, screenshots where changed, troubleshooting, tested versions and PROGRESS.md. Separate implemented, simulated, observed and blocked items.
- Beta target is a verified web start and phone-triggered start on the Shield with correct history, plus all independently testable Apollo work. Report any shortfall explicitly. Keep physical acceptance (45–46), release checks (47) and approved publication (48) separate. No promotion, tag or publication in this goal.

## Integration references

Check the installed versions against [HA Plex](https://www.home-assistant.io/integrations/plex/), [Android TV Remote](https://www.home-assistant.io/integrations/androidtv_remote/), [HA Tags](https://www.home-assistant.io/integrations/tag/), [Companion links](https://companion.home-assistant.io/docs/integrations/universal-links/), [Apollo scans](https://wiki.apolloautomation.com/products/nfc1/examples/scan-tags/) and [Apollo writes](https://wiki.apolloautomation.com/products/nfc1/examples/write-tags/).
