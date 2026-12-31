// SPDX-License-Identifier: AGPL-3.0-only
import { useState } from "react";
import { Button, Feedback, Loading, StatusLabel } from "../src/ui";
import { RoomShell } from "./RoomShell";
import { manualCommand, type Controls, type Snapshot } from "./client";
import { Inspector } from "./controls/Inspector";
import { RunControls } from "./controls/RunControls";
import { Timeline } from "./controls/Timeline";
import { CardShelf } from "./readers/CardShelf";
import { useScenarios, type WorkbenchModel } from "./scenarios/service";
import { RoomScene } from "./scene/RoomScene";
import { useRoom } from "./useRoom";
import "./dashboard.css";

function Issues({ view }: { view: Snapshot }) {
  const { rooms, readers, faults, ha, plexOnline } = view.projection;
  const offline = [
    ...(!ha.online ? ["Home Assistant"] : []),
    ...(!plexOnline ? ["Plex"] : []),
    ...rooms.filter(room => !room.online).map(room => room.name + " TV"),
    ...rooms.filter(room => !room.shield.online).map(room => room.name + " Shield"),
    ...readers.filter(reader => !reader.connected).map(reader => reader.name),
  ];
  const failed = [...view.events].reverse().find(event => event.source === "control" &&
    (event.outcome === "applied" || event.outcome === "failed" || event.outcome === "stale"));
  return (
    <>
      {faults.length > 0 && <StatusLabel tone="pending">{faults.length} active {faults.length === 1 ? "fault" : "faults"}</StatusLabel>}
      {ha.configured && ha.online && !ha.ready && <StatusLabel tone="pending">
        {ha.failure ? "Home Assistant subscription failed" : "Home Assistant reconnecting · advance time"}
      </StatusLabel>}
      {!!offline.length && <StatusLabel tone="error">Offline · {offline.join(", ")}</StatusLabel>}
      {failed && failed.outcome !== "applied" && <StatusLabel tone="error">
        {failed.target} · {failed.action} · {failed.outcome}
      </StatusLabel>}
    </>
  );
}

export function Workspace({ view, workbench, disabled, send }: Controls & { view: Snapshot; workbench?: WorkbenchModel }) {
  const replay = workbench?.status?.replaying;
  const recording = workbench?.status?.recording.active;
  const controls = { disabled: disabled || !!workbench?.busy || !!replay, send };
  const [selected, setSelected] = useState("");
  const [device, setDevice] = useState("");
  const [inspect, setInspect] = useState(true);
  const { rooms, readers, cards } = view.projection;
  const room = rooms.find(entry => entry.alias === selected) ?? rooms[0];
  const reader = readers.find(entry => entry.alias === device) ?? readers[0];
  if (!room) return <Feedback tone="pending">No virtual rooms available.</Feedback>;
  return (
    <>
      <div className="room-topline">
        <RunControls view={view} {...controls} />
        <Issues view={view} />
        {recording && <StatusLabel tone="pending">Recording · {workbench.status?.recording.steps} steps</StatusLabel>}
        {replay && <StatusLabel tone="pending">Replay · Step {workbench.status?.index}</StatusLabel>}
        <Button variant="quiet" aria-expanded={inspect} aria-controls="room-inspector" onClick={() => setInspect(!inspect)}>
          {inspect ? "Hide inspector" : "Show inspector"}
        </Button>
      </div>
      <div className="room-dashboard" data-inspect={inspect}>
        <div className="room-interaction">
          <RoomScene rooms={rooms} selected={room.alias} onSelect={setSelected}
            disabled={controls.disabled} onCommand={(target, command) =>
              controls.send(room.alias, manualCommand(target === room.shield.alias, command))} />
          <CardShelf cards={cards} readers={readers} disabled={controls.disabled} onCommand={controls.send}
            onSelection={slot => {
              setDevice(slot.alias);
              const linked = rooms.find(entry => entry.name === slot.destination);
              if (linked && !slot.conflict) setSelected(linked.alias);
            }} />
        </div>
        <div id="room-inspector" hidden={!inspect}>
          <Inspector workbench={workbench} offline={disabled} view={view} room={room} reader={reader} {...controls} />
        </div>
      </div>
      <Timeline view={view} />
    </>
  );
}

export function Dashboard({ csrf, lock }: { csrf: string; lock: () => void }) {
  const { view, connection, busy, notice, gap, disabled, send, retry, dismiss } = useRoom(csrf, lock);
  const workbench = useScenarios(csrf, lock, view?.sequence);
  return (
    <RoomShell connection={connection} actions={<>
      {view && <span className="room-fixture">{view.fixture === "family" ? "Family" : "Clean"} · Run {view.epoch}</span>}
      <a className="room-household" href="/" target="_blank" rel="noopener noreferrer">Open Beepcorn</a>
    </>}>
      {connection === "offline" && <Feedback tone="error">
        Controls paused. The last observation may be out of date. Reconnecting…
        <Button variant="secondary" onClick={retry}>Reconnect</Button>
      </Feedback>}
      {(gap || notice) && <Feedback tone={notice ? "error" : "pending"}>
        {notice} {gap && "The event stream has a gap. Earlier evidence may be missing."}
        <Button variant="quiet" onClick={dismiss}>Dismiss</Button>
      </Feedback>}
      {busy && <span className="room-wait" role="status">Sending action…</span>}
      {view ? <Workspace workbench={workbench} key={view.generation} view={view} disabled={disabled} send={send} /> :
        <Loading label="Room unlocked. Loading the latest observations…" />}
    </RoomShell>
  );
}
