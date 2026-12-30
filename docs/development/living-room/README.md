# Virtual Living Room

Try a film card from standby, compare two profiles or see what happens when a player starts but the reply goes missing. You’ll use the normal Beepcorn app in one tab and control the simulated household in another. The TV shows artwork and a playback clock. No media is streamed. Everything from the tags to the Plex histories is fictional.

## Try a tap

Use a Linux checkout with Bash, a local Docker Engine 25 or later, Compose v2.24 or later and port 8443 free on loopback. Start in the repository root. The first build needs network access to download images and locked packages.

```sh
./scripts/living-room up --fixture family
```

1. [Trust the printed public certificate in a disposable browser profile](../living-room.md#trust-this-room-only). Compare the fingerprint with `./scripts/living-room status`. Use the exact hostname and port in both tabs.
2. Open [Beepcorn](https://localhost:8443/) and [Virtual Living Room](https://localhost:8443/room/). In a private terminal run `./scripts/living-room login` for the generated household password. Run `./scripts/living-room access` for the separate one-use room code. Keep both private. Never use a real password or connect a real service.
3. In the room select **The Midnight Line** (**Film** on a phone), choose **Desk** and press **Present**. Watch the lounge wake and start the film as Alex. Open **Reader, sticker and cues**. Compare the acknowledgement and verified playback with Activity in Beepcorn.
4. Leave the card on Desk and choose **Report again**. There should still be one start. Use **+5 s** to advance the paused clock. Then **Lift** the card. A subsequent presentation counts as a new tap.
5. **Stop** the film with the remote. Try **The Lantern Trail** (**Series** on a phone) on **Den** in the study. Compare the two TVs and look at **Client and history**. A manual intervention can end Beepcorn’s authority over a session.

On smaller screens use **Open menu** in Beepcorn to reach Activity or Settings. The room’s own menu has the theme selector. **Open Beepcorn** takes you back to the household.

For first use, start with [a clean household](../living-room.md#start-with-a-clean-household) instead. Claim it with the setup secret, choose the fictional Plex token and HA endpoint, and configure readers in Settings. Save and print a card in Beepcorn. Start pairing there, then present a blank on the selected writer in the room. Advance time for readback and lift when prompted. A saved design, printed insert and verified sticker are separate things.

![Lounge playing a fictional film with the remote, sticker shelf, four readers, Home Assistant observations and linked events](screenshots/chromium-inspector-dark-desktop.png)

## Explore the controls

- **Lounge** and **Study** select the TV. The other room shows its current status. On phones use **Physical card** and **Reader**. On desktop you can also drag a card to an empty reader. **Lift and rescan** deliberately presents it again. Use **Lift** before moving a held card. Follow any confirmation, retry and cancellation prompts in Beepcorn.
- Desk and Hall share the lounge and use different profiles. Den controls the study. Try the phone method in Beepcorn and simulate copying the proposed link before presenting the sticker for verification. An unverified write can change the physical sticker while leaving the previous saved binding intact.
- **Input, seek and Shield controls** let you change input, wake the player and launch Plex. During playback, choose **Simulate buffering** and advance time. The position stays fixed until **Resume**. **Client and history** changes the active client profile independently of the reader’s configured viewer. Compare the TV, player and server. A dark TV can hide a running session. Unknown evidence means Beepcorn cannot safely act on it.
- **Device connections** simulates outages. Use **Home Assistant** to compare the actual and observed values. In **Plex inventory**, change availability, then refresh the library in Beepcorn. Compare the live listing against the last successful cache. Reprint a saved card while Plex is offline.
- Select the clock to advance by milliseconds, step to the next timer or run at 1×, 10×, 60× or 600×. Virtual time drives playback and deadlines. If a tap seems stuck, check the time, barriers and connections before trying it again. Room access expires in real time.
- **Evidence timeline** shows the newest events first. Use **Pause follow** to hold your place while time continues. Filter by source, action, reader, destination, outcome, request or elapsed time. Choose **Follow chain** to connect the physical report to the decision, effect, observation and cue. Gaps mean some evidence has fallen outside the available window.

[See the phone layout](screenshots/chromium-playing-light-phone.png) and [review other states in both themes](visual-review.md).

## Reproduce a failure

Open **Scenarios and recordings** and preview `lost-plex-reply`. Save any recording before you continue. **Reset for replay** erases the simulated household and invalidates room access. Get a new code and step through the scenario. The episode starts once. At 15 virtual seconds the request times out. Beepcorn cannot claim ownership or turn the TV off. Compare `slow-wake` for delayed success and `held-reconnect` for a card left in place through an outage.

To try this manually, start a fresh family demo. Under **Faults and delays** set the target to `lounge`, operation to `start`, phase to **After**, effect to `drop` and hits to one. Choose **Add fault**, present the series on Desk, then advance by 15,000 ms. Check both the timeline and Activity. **Clear** removes future matching rules. Release a parked barrier by name, or choose **Cancel and clear** to cancel the waiting command.

Read the [scenario guide](scenarios.md) for recording, the fault reference, replay and assertions. The [architecture guide](architecture.md) explains adapter contracts and time. The [checks](checks.md), [evidence ledger](../living-room-evidence.md) and [hardware report](hardware.md) distinguish simulated results from pending device checks.

## Finish or recover

Close both tabs, [remove browser trust](../living-room.md#stop-and-remove-trust) and run `./scripts/living-room down`. This removes the disposable household. For a demo you want to resume, [start with explicit retention](../living-room.md#keep-a-family-demo). To explore restart without teardown, use `./scripts/living-room restart-app`. Reload the household after restart. A held card must be lifted before another tap.

| Symptom | What to do |
| --- | --- |
| Docker unavailable or a build cannot find the local app image | Check the local Unix socket, daemon permissions and default local builder. Remote Docker contexts are intentionally ignored. Use a checkout with the locked dependencies and build files. |
| Gateway unhealthy or wrong certificate | Check port 8443 and run `status` through the launcher. Verify the current fingerprint and the dedicated profile. Stop if they disagree. Never disable verification. |
| Setup secret rejected | Check whether the household has already been claimed. Family mode uses `login`. On an unclaimed database use `bootstrap`. The room always uses `access`. |
| Room code rejected or controls unavailable | Enter the latest code within five minutes of issue. Reload after a reset. Check the clock and replay state. If the stream reports a gap, inspect the new snapshot before acting. Never repeat an ambiguous command automatically. |
| Existing options or foreign resource warning | Use the original fixture and retention flags with the same user and state directory. Keep ownership markers intact. Investigate mismatched labels before cleanup. Never prune unrelated Docker resources. |

### Optional second proxy

The default gateway needs no extra proxy. With the interactive stack stopped, run `bash scripts/check-room-proxy.sh` to try the [local example](../../../dev/living_room/LocalProxy.caddyfile) in a temporary project. It binds a second TLS listener at localhost port 9443 **inside** the gateway namespace. It tests exact authority, rejection of missing or foreign write origins, cookie protection and unbuffered events. Teardown removes both issuers.

If you manage an additional proxy, explicitly restrict access to authorised developers, use a dedicated HTTPS origin and verify both TLS hops. Check the exact external Host and Origin before translating only that origin to the internal one. Preserve missing origins, strip forwarding headers, disable request logging and buffering, and pass through same-origin request and CSRF headers. Never expose the gateway directly to the LAN. Remote proxies and tailnets have no verification here.
