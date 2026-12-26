# Proposed implementation

One modular Python service, one process owning device subscriptions and timers. FastAPI serves a built React/TypeScript SPA, versioned JSON endpoints and a server-sent activity stream. Vite, Tailwind, shadcn/ui primitives and Storybook for development. SQLAlchemy, Alembic and SQLite on local /data with foreign keys, short transactions and migrations tested against an existing database. Persist selected assets alongside the database. No Redis or external DB. Use Pillow for bounded image processing and ReportLab for PDF. Build frontend in a separate Docker stage. Keep the runtime non-root. Bind to a configurable port. Provide liveness and dependency-aware status separately.

## Boundaries

- Core use cases accept typed commands and return outcomes. Inject clock, random selection, catalogue, playback, power, reader and feedback interfaces. No HA entity names or Plex SDK types in domain logic.
- Plex handles library, profiles, progress, playback requests and session observation directly. Isolate any blocking Python PlexAPI calls with timeouts and bounded workers. Keep catalogue access separate from playback identity. Check visibility with the target user before starting. A token for a managed account does not establish which user the TV app displays.
- HA adapter uses the native WebSocket API for registry and state discovery, subscriptions, service calls, bounded reconnect with jitter, resubscription and reconciliation. Map stable identifiers and flag missing entities. No custom YAML. Use HA for power, input, app launch and reader cues. Device-specific launch and readiness belong behind an Android TV adapter. Never use blind sequences of remote keypresses to select a profile.
- Apollo and generic drivers expose explicit read/write/presence/feedback capabilities. Normalise tag IDs rather than hardware UIDs. Use random UUIDs encoded as https://www.home-assistant.io/tag/<uuid>. Verify IDs on real devices before committing to a write path. Do not assume phone UI accepts a supplied ID. Offer a compatible NDEF URL writer if needed. No secrets on tags. If removal is unobservable, verify reader event behaviour before enabling double-tap confirmation. Fail closed on ambiguous repeats.
- Web and reader actions enter the same dispatcher. Acquire a per-destination lock, recheck state, resolve action and persist a request ID. Reader state is idle, pairing or awaiting confirmation. Playback session tracks target, expected user, media, session ID, remaining count, original power state and ownership. Avoid replay after disconnect or restart. Cancel timers if ownership cannot be re-established. Log success only on observing the matching stream.
- Never persist raw API responses, tokens in URLs or sensitive headers in logs. Protect local credentials with a modern password hash, secure session cookies and CSRF checks. Restrict secrets to environment or protected local storage. Bound upload bytes and decoded pixels, validate content, strip metadata and use generated paths. Use fixed trusted media endpoints. Avoid cross-origin credential forwarding.

## Storage outline

Server → library → media keyed by server and Plex key, with stable GUID hints for relinking. Keep series/episode parent and order. Fetch user progress live before playback. Cache only profile-scoped progress if necessary. Card references target, optional overrides and design revision. Design references selected asset, template version, layout and fonts. Tag binding has unique opaque ID and card reference. Print batches record revision and status independently. Reader points optionally to playback profile and destination. Store configuration, local users, activity and sync health separately. On missing media retain links for explicit repair. Version every schema change.

## Hardware checks before claiming support

Record date, versions, setup, redacted observations and pass/fail. Use a dedicated test profile and a short test item. Never use other people's watch history as a test fixture.

1. Compare cold start, awake Plex, another active profile and PIN-protected selection. Observe the actual account on the server and progress after stopping. Reject wrong user. If switching is unavailable, report the constraint and request a decision about preselecting a profile. Never silently downgrade.
2. Test limits 1 and 2 with Plex autoplay enabled and disabled, near natural end and after a manual stop. Monitor server sessions through the post-play interval. An unintended episode starting even briefly is a failure. Establish whether a bounded queue or a documented client setting is necessary.
3. Test off TV, wrong input, delayed network and existing unrelated playback. Confirm loss of state cancels delayed power actions.
4. Capture a held tag, lift and retap, write and readback, wrong tag, generic phone-written tag and disconnect during pairing. Check whether native cues need disabling to avoid duplicate feedback.

### Implementation references

- [Plex account API wrapper](https://python-plexapi.readthedocs.io/en/latest/modules/myplex.html) and [Plex post-play behaviour](https://support.plex.tv/articles/202605013-play-queue-post-play-screen/)
- [Home Assistant WebSocket API](https://developers.home-assistant.io/docs/api/websocket/) and [Companion tag format](https://companion.home-assistant.io/docs/integrations/universal-links/)
- [Apollo NFC-1 operations](https://wiki.apolloautomation.com/products/nfc1/examples/read-and-write-tags/) and [feedback](https://wiki.apolloautomation.com/products/nfc1/examples/led-and-buzzer/)
