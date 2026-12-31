# Hardware readiness report

Follow the [HA control plan](../ha-control.md) for new runs. Record the HA integration and entity roles used for each command, with independent Plex evidence. Test web playback and iPhone scans separately from Apollo.

**30 December 2026 · All physical checks pending.** No operator was authorised to connect equipment, use accounts, access a household or change viewing history. No live evidence was collected. The [evidence ledger](../living-room-evidence.md) records the Linux simulation with Beepcorn 0.1.0, clean@1 and family@1. These fixtures make assumptions about capabilities that real devices may lack.

| Product milestones | Device, environment and version | Pending check and failure condition |
| --- | --- | --- |
| 02–04, 14–17, 19, 33 | Plex account, server and Home versions unrecorded | With explicit permission and test profiles, verify sign-in, server identity, restricted catalogue scope, paging, artwork and refresh. On warm and cold clients, verify active and PIN-restricted users, matching session identity and correct stop progress. Any fallback or change to another history fails. |
| 05, 08, 24–28, 38, 45 | Shield, Android TV and Google TV versions each unrecorded | Record each OS and Plex client separately. Try episode limits 1 and 2 with autoplay on and off, resume, near-end, natural completion and manual stop. Observe the whole post-play interval. Any extra start, even transient, fails. Establish a queue guarantee or a verified client constraint. |
| 06–08, 21, 34 | HA Core, integration, TV and player firmware unrecorded | Verify authentication, registry, subscriptions, reconnect and service timing. Test power, input, slow wake, app readiness, intervention and lost observations. No command may interrupt unrelated playback or power off an ineligible TV. |
| 09–10, 22–23, 37 | Apollo reader, firmware, disposable tags, phone and OS unrecorded | Observe presence, repeated reports, genuine removal, substitution and reconnect. Verify URL write, readback, wrong sticker, interruption, phone transfer, light, sound, mute and volume. No binding without matching evidence. |
| 40–42, 45–46 | Printer, paper, driver, insert and pouch unrecorded | Measure actual-size rulers, insert fit, alignment and seal clearance. Rehearse claim, print, cut, pair, standby playback, history, suppression, confirmation, shared readers, episode limits and power policy. Record usability problems. |

For each authorised run add its date, operator and scope of permission, Beepcorn revision, exact device and software versions, setup, expected and observed results, link to redacted evidence, limitations and next check. Keep raw identifiers, account details, credentials, media names and personal histories out of the report. Use dedicated test accounts, disposable tags and synthetic media only.

These outstanding [integration checks](../../using-beepcorn.md#integration-status) keep live pairing and playback disabled. A simulated pass cannot close physical milestones 45 or 46, enable a driver or authorise release 48.

## 31 December 2026 · Read-only inventory

Codex used the authorised HA MCP connection on Core 2026.12.3. The following are observations from one snapshot. No household actions, account changes or viewing tests ran.

| Integration | Observation |
| --- | --- |
| Android TV Remote | One remote with current activity and feature mask 4. Its media player reported assumed state and mask 153529. |
| webOS | A media player advertised a source list and mask 24377. Wake from standby remains untested. |
| Plex | A button and two unavailable media players with mask 131584. One matched the Shield by name. Neither supplied active identity or positive transport evidence. |
| Mobile App and ESPHome | Mobile devices registered. No matching NFC-1 presence or write capability found. No phone events observed or solicited. |

HA listed remote turn-on and command, player power, source selection, play media, play, pause, stop and button press. These are domain registrations. Permissions, integration credentials, matching server, active profile, controllability and observed effects remain unverified. No independent integration builds, firmware or Plex versions were established. The workspace had neither a local application data directory nor Beepcorn credential overrides. MCP credentials cannot stand in for application onboarding.
