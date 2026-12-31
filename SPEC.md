# Product contract

## Household control

Home Assistant is required for playback and reader integration. Route every household control through HA, including Plex playback. Keep direct Plex access for sign-in, catalogue, artwork, profile visibility, progress and session verification. Beepcorn owns selection and playback policy. See the [HA control plan](docs/development/ha-control.md).

## First run and everyday use

One Docker service, one persistent /data mount. First-run wizard selects local password login or explicitly disabled auth. Protect an unclaimed setup with a one-time local bootstrap secret. Environment overrides win and appear locked with their variable names. Never echo secrets. Plex login via guided sign-in or pasted token, then choose server and libraries. Configure Home Assistant URL and token. Discover devices, test connectivity and assign roles without custom HA YAML.

A reader can play, programme or do both. Playback requires a Plex profile, destination and HA controls for TV, input and player. Multiple readers may point at one player. The initial household has two writers and one playback location, an Nvidia Shield. Android TV and Google TV are the target family. List verified device and client versions separately.

## Library, cards and print

- Cache selected library metadata in SQLite. Manual and scheduled refresh. Flag unavailable media after a complete successful sync. Keep cards when media disappears. Permit local browsing and reprinting during an outage.
- Make films and whole series into cards individually or in batches. Start with the active Plex poster. Offer all available Plex artwork and uploaded images. Persist only the selected image per design, plus layout, crop, font and template version for repeatable reprints. Changing Plex art never silently changes a card.
- Offer borderless, framed with title and branded designs. Provide presets for fonts, colours and visible title, year, runtime and rating as applicable. Save preferences and preview. No freeform editor.
- Pairing and print progress are independent. A downloaded PDF doesn't prove a sheet was printed. Let the user mark printing complete and reprint. Support either order. Typical flow is select titles, export, cut, attach stickers, pick a reader, then match the displayed artwork and tap each card in turn.
- Single-sided multipage PDF, live sheet preview, fit count, orientation optimisation, cut marks, margins, gaps and optional calibration. A4 default, A3, US Letter, Legal and custom paper. Metric and imperial units. Separate pouch exterior from actual insert. Suggested preset 58 × 87 mm in a 65 × 95 mm pouch. At 5 mm margins and 2 mm gaps a 3 × 3 layout fits both A4 and Letter. Check the pouch maker's seal allowance. Never shrink artwork to squeeze in more cards. Print at actual size.
- Pick any capable reader for a temporary exclusive pairing session. Write a generated opaque tag ID, verify by reading it back, then advance exactly once. Generic HA readers can verify phone-written tags. Guide the user through writing the same HA tag URL. Confirm before overwriting a known tag. On cancel, expiry, error or disconnect restore normal mode safely. Suppress playback of the provisioning tap and require removal before a new scan.
- Cards is home. Search and filter by state and genre. Library, Print, Activity and Settings have distinct routes. Play on… selects a playback reader configuration and follows scan rules including visible confirmation. Searchable live history covers scans, reader, selected episodes, requests, outcomes, pairing, edits and connection problems. Configurable retention.

## Playback contract

1. Tap once. Removal never stops playback. Suppress repeated reports from a resting card. Unknown tags do nothing beyond feedback and logging.
2. Check destination state before interruption. For different content already playing, cue confirmation, then require the same new card to be lifted and presented again within a configurable window (proposed 5 s). Bind to reader, destination, card and current session. Expire on state change. A different candidate starts over. Never interpret repeated hardware reports as confirmation.
3. Same active card actions configurable independently for films and TV. Default pause/resume. Also allow ignore, restart and TV-only next episode. Preserve the original episode budget on pause/resume. A deliberate next request starts a new bounded session.
4. Wake Shield and TV, select input as needed, wait for readiness. Use the configured profile and leave it selected afterwards. Never fall back to the owner. Fail visibly if unavailable, disallowed or ambiguous.
5. Films start from the beginning by default, optionally resume. TV resumes an unfinished episode first, then selects the next unwatched episode in Plex order. When exhausted default to random, avoiding immediate repeats when possible. Offer least recently watched or stop as fallback options. Never clear watch history. Global film, exhaustion and episode-limit policies support per-card overrides.
6. Default one episode per scan. Enforce a positive finite episode limit, including resumed episodes. No uncontrolled autoplay. On natural completion leave Plex open, return home or switch off with optional delay. Offer power-off only when Beepcorn woke the TV. Cancel pending actions on user intervention, new playback or lost ownership. Never power off an unrelated session.
7. Reader cues where supported. Proposed short green success after verified playback, amber pulse and double beep for confirmation, red with distinct unknown-card and failure sounds. Separate read acknowledgement from playback success. Respect device volume and disabled feedback.

## Later

Native OIDC including Keycloak, portable export/import excluding credentials by default, parental controls, grouped series with selection policies, two-sided cards, optional HA and other players. A separate physical button can be handled externally. No dependency on remapping a reader reset button.
