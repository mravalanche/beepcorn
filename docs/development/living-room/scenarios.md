# Write and replay a living room scenario

Use a scenario to reproduce a sequence of taps, device faults and household changes. Start with a question you can check. If a child leaves a card on the reader while the Shield wakes, how many times does Beepcorn ask Plex to start?

From the repository root with Docker available, run the [slow wake preset](../../../dev/living_room/presets/slow-wake.json).

```sh
./scripts/living-room run slow-wake --seed 27 --repeat 2
```

Each run starts with a fresh fictional household in a network-disabled container. You can leave an interactive room running. Look for the scenario name, repeat count, seed, step count and event count. This preset checks that there are no starts after one virtual second and exactly one attempt and one start after six seconds, with Alex verified.

You can [record in the browser](#record-in-the-browser), [write JSON](#write-version-1-json) or [inject a fault](#inject-a-fault) to reproduce a specific failure.

## Try a change

Save this as `wake-check.json`. The reader reports the same held card twice. The second report must leave the start count unchanged.

```json
{
  "version": 1,
  "name": "wake-check",
  "fixture": "family@1",
  "seed": 27,
  "steps": [
    {"at_ms": 0, "op": "fault", "target": "shield", "on": "wake_player", "effect": "delay", "ms": 3000},
    {"at_ms": 0, "op": "present", "reader": "desk", "card": "film"},
    {"at_ms": 500, "op": "report", "reader": "desk"},
    {"at_ms": 1000, "op": "expect", "metric": "lounge.start_attempts", "equals": 0},
    {"at_ms": 6000, "op": "expect", "metric": "lounge.verified_profile", "equals": "alex"},
    {"at_ms": 6000, "op": "report", "reader": "desk"},
    {"at_ms": 6000, "op": "expect", "metric": "lounge.starts", "equals": 1},
    {"at_ms": 6000, "op": "count", "target": "lounge", "source": "plex", "action": "start", "outcome": "attempt", "equals": 1}
  ]
}
```

```sh
./scripts/living-room run --stdin --repeat 2 < wake-check.json
```

Change the last `equals` to `2` and run again. Expect a failure at step 8 with the expected and observed counts. Restore `1` before keeping the regression. For a custom file, always include `--stdin` and redirect the file, using the actual filename in place of `beepcorn-scenario.json`.

Use `--repeat` with 1–10 runs. The runner compares each replay with the first successful trace, including assertion values, state changes and causal order within each destination. Independent rooms may interleave. The first divergence identifies the step and evidence that differed. A seed override changes the deterministic random choices without changing the file.

### Choose a preset

Run every [preset](../../../dev/living_room/presets) with `./scripts/living-room run --all --repeat 2`. Copy a preset to a local JSON file to edit it.

| Start with | What to watch |
| --- | --- |
| `film-night`, `episode-evening`, `overnight` | Resume position, episode grants, history and a resting card |
| `changing-cards`, `shared-tv`, `two-rooms` | A different candidate, competing readers or independent destinations |
| `slow-wake`, `lost-plex-reply`, `wrong-profile` | Preparation, an ambiguous start or contradictory evidence |
| `parent-remote`, `interrupted-off` | A takeover cancels continuation or delayed power-off |
| `held-reconnect`, `interrupted-write` | Removal after a reconnection or a written sticker without a verified binding |

## Record in the browser

If you open the room controls in more than one tab, choose **Refresh scenarios** when you switch tabs. Recording status can change in another tab without a device event.

1. Start a fresh, paused room with `./scripts/living-room up --fixture family`. For an existing disposable room, `./scripts/living-room reset --fixture family` **erases the current simulated household**. Get a fresh code with `./scripts/living-room access` and open [the room](https://localhost:8443/room/). A restored session or a room where you have already issued commands cannot be the starting point.
2. Open **Scenarios and recordings**. Enter a fictional **Recording name** such as `held-film` and select **Record scenario** before touching any device.
3. Present the film on the desk reader and select **Report again** without lifting. After playback starts, choose **Lounge** under **Check room**, **Total starts** under **Expectation** and `1` under **Expected value**. Select **Add expectation**. This adds a check for replay. You can also record an expectation that you suspect will fail.
4. Let pending actions settle. Advance virtual time through any delays, release barriers and pause the clock. Select **Stop recording**, then **Download scenario**. Save `beepcorn-scenario.json` before leaving the room. The workbench keeps its selection in memory.
5. Run the downloaded file twice with `./scripts/living-room run --stdin --repeat 2 < beepcorn-scenario.json`. Remove unrelated steps and keep the smallest sequence that still demonstrates the behaviour.

For a visual replay, choose **Import scenario** or pick a **Scenario preset** and select **Preview preset**. Check the fixture, duration, household changes, restart, faults and assertions. Preview leaves the room intact. **Replay from start…** followed by **Reset for replay** replaces the simulated household and rotates room access. Use `./scripts/living-room access` again. Choose **Step once** to inspect the timeline or **Run remaining steps**. **Abort replay** stops the interpreter without restoring the previous household. Repeat the same selection to compare it with the first completed replay.

### What the file contains

The recorder saves admitted device actions, supported successful household changes, explicit checks and virtual timestamps. Speed changes and clock steps contribute elapsed virtual time. New cards receive aliases such as `card-1`. Barrier names are remapped. The file omits raw HTTP traffic, sessions, approvals, passwords, tag contents and captured observations. Replay obtains fresh evidence and resolves the current IDs. Login, logout, discovery checks and print previews or downloads are outside the recording.

Use the default card design and primary local poster. Uploads, unsupported mutations, interrupted work, stale controls or stopping while work is pending can make a recording incomplete. The room blocks export of that recording. Reset and record again with the family fixture and its local artwork. An empty recording cannot be exported. When finished with a disposable room, use `./scripts/living-room down` to remove it.

Review names and aliases before sharing. They are visible in JSON and diagnostics. Keep them fictional. Share the small JSON file, failing step, seed and expected outcome. Keep access codes, browser storage, databases, raw traces and household details private. The simulator tests application behaviour with fictional integrations. It cannot confirm a physical tag write, a Shield's wake time, real Plex history or actual media playback.

## Write version 1 JSON

The [schema](../../../dev/living_room/scenario-v1.schema.json) describes the fields. The [parser](../../../dev/living_room/scenario.py) also checks ordering, dependencies and compatible parameters. Use UTF-8 JSON with unique keys and no extra fields. Documents are limited to 1 MiB, nesting depth 12, 5,000 steps including group members, seven virtual days and 50,000 captured events. A separate limit bounds timer transitions. Scripts cannot load remote references, open files or evaluate expressions.

- Use `version: 1`, a `name`, a `fixture`, a `seed` from 0 to 4,294,967,295 and a non-empty `steps` array. Names and custom aliases begin with a lower-case ASCII letter and contain up to 32 lower-case letters, digits or hyphens.
- Every top-level step has an `op` and an absolute integer `at_ms` since fixture readiness. Timers due by that instant run first, with ties in scheduling order. Steps at the same instant run in file order. An action waiting for a future timer can remain in flight.
- To move time forward, give the next step a later timestamp or use `advance` with positive `ms`. Schedule the following step at or after the new time. Include enough time for the final operation to finish. Unfinished work fails replay.
- A `wait` checks a metric until its absolute `deadline_ms`. The deadline must be later than `at_ms`. Reserve the whole interval before scheduling another step, even if the predicate can succeed early. Use a deadline just past the expected change to expose a delay.

### Fixtures and aliases

`clean@1` starts before household setup. `family@1` includes a configured household with fictional HA and Plex connections, a refreshed library and two paired cards. The same aliases are used in both fixtures. A clean household needs configuration before it can act on a scan.

| Alias | Family fixture |
| --- | --- |
| `desk` | Lounge, Alex, playback and writer |
| `hall` | Lounge, Sam, playback, writer and phone pairing |
| `den` | Study, Alex, playback only |
| `phone` | Programming by phone, no light or sound |
| `lounge`, `study` | Destinations and TV targets, paired with `shield` and `study-shield` respectively |
| `ha`, `plex` | Shared integration targets |
| `account`, `alex`, `sam`, `restricted` | Fictional profiles |
| `film`, `series`, `blank`, `spare`, `unknown`, `disabled`, `unreadable` | Physical props. Only the first two start paired. |

A prop, a saved card and a catalogue title have distinct roles. In the family fixture the first two saved cards happen to share their names with the matching props and titles. In [interrupted-write](../../../dev/living_room/presets/interrupted-write.json), the saved card `other` points to the film `boat`, while the reader receives the prop `spare`.

| Item kind | Available aliases |
| --- | --- |
| Film | `film`, `boat`, `remake`, `sequel`, `missing-art`, `bad-art`, `new-art` |
| Series | `series`, `empty`, `exhausted`, `rewatch` |
| Episode | `series-1-1`, `series-1-3`, `series-2-1`, `series-2-2`, `exhausted-1-1`, `exhausted-1-2`, `exhausted-1-3`, `rewatch-1-1`, `rewatch-1-2` |

Episode aliases use season and episode numbers. The gap before `series-1-3` is intentional. Use a film or episode for direct playback and history checks. Use a film or series for a saved card.

### Device actions

| Operation | Fields and effect |
| --- | --- |
| `present`, `substitute` | `reader` and physical `card`. Present into an empty slot or replace an occupied one without a positive lift. Each prop can occupy one slot. |
| `report`, `lift`, `rescan` | `reader`. Repeat the held reading, empty the slot or lift and present again. A rescan can pause or resume playback. |
| `phone` | `reader` and prop `card`. Copy the current pairing URL after lifting the prop, then present it again for verification. |
| `connect`, `disconnect` | `target` a reader, TV, Shield, `ha` or `plex`. Change availability until another action changes it. |
| `manual_start` | `room`, `profile`, `item`, optional `position_ms` starting at zero. Simulate a remote takeover. |
| `pause`, `buffer`, `resume`, `restart`, `stop`, `seek`, `profile` | `room`. Use `buffer` during playback to freeze progress until `resume`. Seek also takes `position_ms` within the stream. Profile selection takes `profile`. |
| `television` | `room`, `control` and `value`. Use a boolean for `power`, `player`, `network` or `ready`, `HDMI 1` or `HDMI 2` for `input`, and `home` or `plex` for `app`. |
| `inventory` | `item` and `change`. Use `remove` or `restore` for any item. Titles also allow `rename` and the artwork states `original`, `replaced`, `missing`, `malformed`. Follow with `refresh` to update the household catalogue. |
| `restart_app` | Restart Beepcorn while devices retain their physical state. Check that previous playback authority is gone. |

### Household actions

These use the household API and its normal validation. Use aliases throughout. A failed API request can stop the scenario.

| Operation | Fields |
| --- | --- |
| `claim` | `mode` of `password` or `disabled`. The simulator supplies any password. |
| `connect_ha`, `connect_plex`, `refresh` | Connect the fixtures, then refresh. Plex accepts `account` of `account` or `restricted` and `libraries` of `both`, `films` or `series`. Defaults are `account` and `both`. |
| `save_destination`, `delete_destination` | `room` |
| `save_reader`, `delete_reader` | `reader`. Saving takes `role` of `programming`, `playback` or `both`. Supply `room` and `profile` only for the two playback roles. |
| `create_card`, `save_poster`, `delete_card` | Saved `card` alias. Creation also needs a `title`. Save the primary poster while available. |
| `pair` | `reader`, `method` of `writer` or `phone` and `cards`, an ordered array of 1–100 distinct saved aliases. Present physical props separately. |
| `confirm_pairing`, `retry_pairing`, `cancel_pairing` | `reader` with a current pairing session |
| `defaults`, `overrides` | Supply `preferences` for the household or `card` and `overrides` for one card. See [episode-evening](../../../dev/living_room/presets/episode-evening.json) for a two-episode limit. |
| `play`, `approve_switch` | `reader` and saved `card`. After a web confirmation request, explicitly approve the same pair before expiry. The interpreter resolves a fresh one-use confirmation. |
| `stop_card` | Send **Stop this card** for the same `reader` and `card`. Requires a verified owned session. A rejected stop cannot be exported. |

### Check the evidence

Use `expect` for an immediate check or `wait` for a bounded one. Both take a dotted `metric` and an exact JSON `equals` value. Use numbers and booleans without quotes. Check the physical result separately from the application's ownership.

| Metric prefix | Suffixes |
| --- | --- |
| Room, e.g. `lounge` | `start_attempts`, `starts`, `remaining`, `position_ms`, `power`, `owned`, `single_item`, `profile`, `verified_profile`, `item`, `status` |
| Reader, e.g. `desk` | `card`, `connected`, `pairing`, `success_cues`, `failure_cues` |
| Prop, e.g. `spare` | `written`, `bound` |
| `ha` | `connected`, `subscriptions` |
| Profile and playable item, e.g. `alex.series-1-3` | `position_ms`, `watched` |

Room status is `idle`, `playing`, `paused`, `buffering` or `unknown`. A missing item, card or verified profile can be `null`. Starts count actual Plex playback, including manual starts. Start attempts count commands. Cue counts include delivered cues. HA subscriptions count tag subscriptions since connection setup. Pairing values follow the [pairing session states](../../../src/beepcorn/pairing.py).

Use `count` with `target`, `action` and `equals`, or `forbid` for zero. Optionally filter by `source` and `outcome` from the [event vocabulary](../../../dev/living_room/vocabulary.py). The interval includes both `since_ms` (default zero) and `at_ms`, up to that assertion in file order. A single start can emit multiple events. Filter for `attempt` when counting requests.

## Inject a fault

In the room, open **Faults and delays**, pick the target, operation, phase and effect, then select **Add fault**. The controls show matching operations, hits left and a **Clear** action for that target and operation. A triggered barrier stays visible as **Waiting at barrier**. Release by name to continue, or choose **Cancel and clear** to reject the waiting command and clear the matching rules. **Expire after** is a duration. Recorded scripts convert it to an absolute `expires_ms`.

In JSON, put the `fault` step before the action that should encounter it. This example uses the first part of [lost-plex-reply](../../../dev/living_room/presets/lost-plex-reply.json). The stream starts on the server. The caller times out after 15 virtual seconds and cannot claim ownership.

```json
{
  "version": 1,
  "name": "missing-ack",
  "fixture": "family@1",
  "seed": 27,
  "steps": [
    {"at_ms": 0, "op": "fault", "target": "lounge", "on": "start", "phase": "after", "effect": "drop"},
    {"at_ms": 0, "op": "present", "reader": "desk", "card": "series"},
    {"at_ms": 0, "op": "expect", "metric": "lounge.item", "equals": "series-1-3"},
    {"at_ms": 14999, "op": "forbid", "target": "desk", "action": "scan", "outcome": "timeout"},
    {"at_ms": 15000, "op": "count", "target": "desk", "source": "app", "action": "scan", "outcome": "timeout", "equals": 1},
    {"at_ms": 15000, "op": "expect", "metric": "lounge.owned", "equals": false},
    {"at_ms": 50001, "op": "expect", "metric": "lounge.start_attempts", "equals": 1}
  ]
}
```

### When a rule fires

- Specify `target`, `on` and `effect`. The default `phase` is `before`. For `start`, use `before` to block a request before acceptance, `after` to interfere with the reply after playback begins, or `observation` to interfere with verification.
- `occurrence` is the first match to affect. `hits` is the number of consecutive matches to affect from then on. Both default to 1 and accept 1–50,000. For example, `"occurrence": 2, "hits": 3` affects matches 2, 3 and 4. The engine reserves hits before waiting, so two commands cannot share the last hit. Matching rules apply in declaration order.
- Optional `expires_ms` must follow the arming time. Matches at or after expiry are unaffected. A `clear` step takes `target` and optionally `on`. Omitting `on` clears every rule on that target. Clearing a rule cannot undo a physical effect.
- All hits are required by default. Clearing or expiring an unused required hit still fails the run. Use `"required": false` in JSON for an optional fault. A triggered barrier still needs a release. Look for `arm`, `trigger` and `clear` events from `fault` when diagnosing a rule.

### Targets, operations and phases

The table lists every supported `on` value. **Single** means all three phase labels match the same point. **Two** means `before` is separate and `after` and `observation` share the second point. **Three** means each phase is distinct. Choose the narrowest target for the test.

| Target | Operations | Phases and scope |
| --- | --- | --- |
| Reader | `read`, `connect` | Single. Physical capture, including readback, or a connection attempt. Only `fail`, `drop` and `corrupt` apply. |
| Reader | `scan`, `report`, `removed` | Single. Scan and report match the same HA tag delivery, including the initial presentation. Removed matches an empty presence update. |
| Reader | `write`, `readback` | Write has two points, before writing and after the sticker changes. Readback has a single point when verification is due. |
| Reader | `cue`, `feedback` | Two. Both names match the same reader feedback service. |
| `ha` | `connect`, `subscribe`, `snapshot` | Single. Connection, tag subscription or initial entity snapshot. Reconnect to exercise these on an already connected fixture. |
| `ha` | `state`, `scan`, `removed` | Single. Shared entity updates, tag deliveries or empty presence updates. A missing or repeated state revision can force a fresh subscription. |
| `ha` | `service`, `cue` | Two. Service covers all calls including feedback. Cue covers feedback alone. |
| Room | `wake_tv`, `select_input`, `off` | Two. Before issuing a TV command or after the physical change, before publishing fresh state. |
| Room | `state`, `snapshot` | Single. Observe TV state or obtain an application destination snapshot. |
| Shield | `wake_player`, `launch_plex`, `home` | Two. Player command and resulting state. |
| Shield | `observe`, `state`, `network`, `ready` | Single. All match the same player readiness check. Use `television` to change a particular physical value. |
| `plex` | `pin`, `discover`, `identity`, `libraries`, `catalogue`, `refresh`, `poster` | Two. Simulated HTTP request and response. Catalogue and refresh both match each metadata page. Discovery can involve several requests. |
| Room or `plex` | `profile` | Two. Before a profile switch or after changing the client profile. |
| Room or `plex` | `visibility`, `progress` | Single. Check media access or read saved progress. |
| Room or `plex` | `start` | Three. Request, reply and verification. A shared Plex rule can be consumed by either room. |
| Room or `plex` | `observe`, `end` | Single. Playback verification or end evidence. Blocked end evidence gives an unknown reason. |
| Room | `autoplay` | Single. Only `fail` applies. On completion of a verified episode, inject an extra client start and revoke single-item capability. |

### Effects and extra fields

| Effect | Behaviour |
| --- | --- |
| `delay`, `reorder` | Require positive `ms`. Both hold this match for that virtual duration. To reorder, schedule another action while the first is waiting. Both remain subject to the operation deadline. |
| `fail` | Reject or fail the operation at the selected point. On simulated Plex HTTP requests this returns 503. See the special `autoplay` case above. |
| `drop` | Suppress delivery or lose a reply. Calls waiting for replies can time out. A physical capture failure is immediate. |
| `disconnect` | Simulate a connection failure at this point. The effect depends on the adapter. For example, HA can close its connection while a Plex HTTP request raises a connection error. Use a separate `disconnect` action for a sustained outage. |
| `stale` | Supply an old tag sequence or playback revision where supported. Other checks treat the evidence as invalid or unavailable. |
| `corrupt` | Supply invalid data, such as an unexpected sticker value, a mismatched readback or an invalid Plex response. Checks without a payload fail closed. |
| `duplicate` | Repeat or flag evidence. Allowed for `scan`, `report`, `removed`, `readback`, `end`, HA `state`, playback `observe`, `start` at `observation`, and `write` after the physical effect. This can repeat readback or invalidate a state stream without issuing another command. |
| `conflict` | Requires `conflict`. Use `wrong_player`, `wrong_profile` or `wrong_item` for playback `observe` or `start` at `observation`. Use `wrong_input` for `select_input`, `state` or `ready`. Conflicting TV evidence blocks verification. To leave the TV physically on another input use `television`. |
| `barrier` | Requires a unique `barrier` alias and one hit. Park the matching operation until an explicit `release` step with that alias. |

A fault changes what a specific adapter can observe or deliver. A [wrong profile report](../../../dev/living_room/presets/wrong-profile.json) can leave Alex's stream advancing while Beepcorn refuses ownership. Check both the reported evidence and the relevant profile's history.

### Control a race

Use a `group` at one timestamp to admit 2–16 actions together. Each member has a unique `barrier` and a nested `action` without `at_ms`. The `release` array lists every member once. Each action can reach an acknowledgement or park before the next member proceeds. Group members can use placement, reader buttons, connection changes, remote buttons or web playback and approval.

The [shared TV preset](../../../dev/living_room/presets/shared-tv.json) uses a second kind of barrier to keep the first scan in progress while both readers compete. Its opening steps are shown here.

```json
[
  {"at_ms": 0, "op": "fault", "target": "shield", "on": "wake_player", "effect": "barrier", "barrier": "asleep"},
  {"at_ms": 0, "op": "group", "actions": [
    {"barrier": "desk", "action": {"op": "present", "reader": "desk", "card": "film"}},
    {"barrier": "hall", "action": {"op": "present", "reader": "hall", "card": "series"}}
  ], "release": ["desk", "hall"]},
  {"at_ms": 0, "op": "expect", "metric": "lounge.start_attempts", "equals": 0},
  {"at_ms": 1000, "op": "release", "barrier": "asleep"}
]
```

Keep group names distinct from pending fault barriers. Release a fault barrier only once a command is parked. Release it before a `wait`, `clear`, `restart_app` or the end of the script. Reverse the group release order in a copy, then adjust the expected viewer and candidate to check the other order.
