# Reviewing the room in a browser

Use Linux with local Docker Compose, Node 22.12 or later in the 22 series and npm. From the checkout root install the locked packages and capture both engines.

```sh
npm ci --prefix frontend
./scripts/living-room test --browser --suite visual
./scripts/living-room test --browser --suite visual-webkit
```

Each run prints a temporary review directory. Open the eight sheets there for an overview, then compare the full images with the [reviewed captures](screenshots). Compare like for like. Use the standalone commands above for run 1. A reset within the full suite increments the run number. Check event sequences against the ledger if they change. Avoid refreshing reference files in bulk. Review the corresponding layout and behaviour first. Retain only unauthored fixture content from the simulation scene. Never collect images during access, claim, settings or tag entry.

## Review on 30 December 2026 · e89c314

Playwright 1.58.2 drove live tabs over trusted HTTPS with reduced motion, local fonts loaded, paused time and both system themes. Chromium covered 390 × 844, 1440 × 1000, 320 × 640, 768 × 1024, 844 × 390 and a desktop layout with 200% CSS zoom. Touch WebKit covered portrait and landscape. Captures include the scrollable page except for viewport shots of dialogs. The inspector and timeline have their own scroll regions. The repeated captures showed the same layouts. Absolute event counts and parent sequence numbers can vary with household requests during setup. Compare the actions and their order within the chain. The following links show the light phone and dark desktop views. The directory includes the reverse combination too.

| State | Phone | Desktop | What to check |
| --- | --- | --- | --- |
| Idle | [Light](screenshots/chromium-idle-light-phone.png) | [Dark](screenshots/chromium-idle-dark-desktop.png) | Dark TV, standby, selected sticker and destination |
| Held | [Light](screenshots/chromium-held-light-phone.png) | [Dark](screenshots/chromium-held-dark-desktop.png) | Lift instruction, repeat and rescan controls |
| Writing | [Light](screenshots/chromium-writing-light-phone.png) | [Dark](screenshots/chromium-writing-dark-desktop.png) | Busy slot, progress and household verification |
| Playing | [Light](screenshots/chromium-playing-light-phone.png) | [Dark](screenshots/chromium-playing-dark-desktop.png) | Local poster, client profile, elapsed time and manual control |
| Failure | [Light](screenshots/chromium-failure-light-phone.png) | [Dark](screenshots/chromium-failure-dark-desktop.png) | Connection loss and recovery action |
| Inspector | [Light](screenshots/chromium-inspector-light-phone.png) | [Dark](screenshots/chromium-inspector-dark-desktop.png) | Actual and observed states alongside the scene |
| Modal | [Light](screenshots/chromium-modal-light-phone.png) | [Dark](screenshots/chromium-modal-dark-desktop.png) | Speed, focus, time controls and reset entry |
| Reset | [Light](screenshots/chromium-reset-light-phone.png) | [Dark](screenshots/chromium-reset-dark-desktop.png) | Destructive effects and a way back |

### Findings and corrections

- The container originally lacked the local poster sheet. The build now copies it. The playback check decodes the image and verifies its origin before capture.
- Tight clock controls crowded small screens. The compact view keeps the TV, remote and card action together, with secondary controls in disclosures. A programmed blank sticker now retains a stable numbered identity in the picker. The title and pairing state appear next to the action. After the physical write the shelf and reader show **Sticker 1** or **Sticker 2** while awaiting readback. Only a verified binding can supply the saved title.
- WebKit stretched the shared dialog across the phone, leaving a large space between the text and actions. The shared dialog now uses the compact navigation change from [PR 3](https://github.com/mravalanche/beepcorn/pull/3). It stays within the available height and scrolls in landscape. Recheck [clock settings](screenshots/webkit-modal-dark-phone.png) and [reset](screenshots/webkit-reset-dark-phone.png). Escape returns focus to the clock.
- A restrictive referrer policy prevented same-origin setup in WebKit. Both engines now complete setup with exact origin checks. Mobile journeys exercise the picker and tap controls without dragging.

[Browser assertions](../../../frontend/room/e2e/visual.pw.ts) cover page overflow, frozen time, visible connection state, phone dialog bounds, selected 44 px controls, keyboard presentation, focus return and a polite lift announcement. [Token tests](../../../frontend/src/ui/style-policy.test.ts) check body text at 4.5 to 1 and focus at 3 to 1 against the two main surfaces. These checks exercise accessible markup and interaction. They do not certify speech output from assistive technology, OS magnification or a physical phone.
