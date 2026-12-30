// SPDX-License-Identifier: AGPL-3.0-only
import type { Controls, Snapshot } from "../client";
import type { Scene, Slot } from "../projection";
import { Workbench } from "../scenarios/Workbench";
import type { WorkbenchModel } from "../scenarios/service";
import { Faults } from "./Faults";
import { Connections, HomeAssistant, Inventory, Plex, Session } from "./Inspection";

function Guide() {
  return (
    <div className="room-group">
      <p>Use only the fictional household. Get a setup secret with <code>./scripts/living-room bootstrap</code> for a clean installation.</p>
      <a className="room-household" href="/" target="_blank" rel="noopener noreferrer">Open Beepcorn in a new tab</a>
      <p>In Settings choose <strong>Use Plex token</strong>. Guided sign-in is unavailable here.</p>
      <dl className="room-facts">
        <dt>Plex token</dt><dd><code>room-catalogue</code></dd>
        <dt>Server</dt><dd>Lantern · Films and Series</dd>
        <dt>HA URL</dt><dd><code>http://127.0.0.1:18123</code></dd>
        <dt>HA token</dt><dd><code>room-ha-token</code></dd>
      </dl>
      <p>Check the saved Home Assistant connection for device suggestions. Save Desk as a programming reader with device ID <code>desk</code>.</p>
      <p>For playback in Lounge use these destination fields and save a reader with profile 701 for Alex or 702 for Sam.</p>
      <dl className="room-facts">
        <dt>Television</dt><dd>media_player.lounge_tv</dd>
        <dt>Input</dt><dd>select.lounge_input</dd>
        <dt>Source</dt><dd>HDMI 1</dd>
        <dt>Player</dt><dd>media_player.shield</dd>
      </dl>
    </div>
  );
}

export function Inspector({ view, room, reader, workbench, offline, ...controls }: Controls & {
  view: Snapshot;
  room: Scene;
  reader?: Slot;
  workbench?: WorkbenchModel;
  offline: boolean;
}) {
  const props = { view, ...controls };
  const waiting = view.projection.faults.filter(fault => fault.waiting).length;
  return (
    <aside className="ui-panel room-inspector" aria-label="Inspector">
      <Session view={view} room={room} reader={reader} />
      <details><summary>Household setup</summary><Guide /></details>
      {workbench && <Workbench model={workbench} disabled={offline} />}
      <details><summary>Client and history</summary><Plex {...props} room={room} /></details>
      <details><summary>Device connections</summary><Connections {...props} /></details>
      <details><summary>Home Assistant</summary><HomeAssistant ha={view.projection.ha} /></details>
      <details><summary>Plex inventory</summary><Inventory {...props} /></details>
      <details><summary>Faults and delays · {view.projection.faults.length}{waiting > 0 && " · " + waiting + " waiting"}</summary><Faults {...props} /></details>
    </aside>
  );
}
