// SPDX-License-Identifier: AGPL-3.0-only
import { useState } from "react";
import { Button, Feedback, SelectField, StatusLabel, TextField } from "../../src/ui";
import type { Controls, InventoryChange, Snapshot } from "../client";
import type { Projection, Scene, Slot } from "../projection";
import { duration } from "../scene/model";
import { timestamp } from "./RunControls";

type Props = Controls & { room: Scene; view: Snapshot };

function profileName(model: Projection, alias: string | null) {
  return model.profiles.find(item => item.alias === alias)?.name ?? "Unknown";
}

function itemName(model: Projection, alias: string | null) {
  return model.inventory.find(item => item.alias === alias)?.title ?? "Unknown";
}

export function Session({ room, view, reader }: Pick<Props, "room" | "view"> & { reader?: Slot }) {
  const model = view.projection;
  return (
    <section className="room-group" aria-label="Playback evidence">
      <h2>{room.name} playback</h2>
      <dl className="room-facts">
        <dt>{reader?.name ?? "Reader"}</dt>
        <dd>{reader?.conflict ? "Conflicting assignment" : reader?.profile ?? "No playback profile"}</dd>
        <dt>Client</dt><dd>{profileName(model, room.clientProfile)}</dd>
        <dt>On Shield</dt><dd>{room.stream ? itemName(model, room.stream.item) + " · " + room.stream.state : "Idle"}</dd>
        <dt>On server</dt>
        <dd>{room.observedProfile
          ? profileName(model, room.observedProfile) + " · " + itemName(model, room.observedItem)
          : room.observation === "current" && !room.stream ? "Idle" : "Unknown"}</dd>
        <dt>Control</dt><dd>{room.verified ? "Verified · " + (room.ownedBy ?? "Beepcorn") : "No verified control"}</dd>
        <dt>Episodes left</dt><dd>{room.remainingEpisodes ?? "No known budget"}</dd>
        <dt>Single item</dt><dd>{room.breached ? "Revoked after autoplay" : room.singleItem ? "Supported" : "Unsupported"}</dd>
      </dl>
      {room.pending.map((item, index) => <p key={index}>
        {item.reader ?? room.name} · {item.action} due at {timestamp(item.deadlineMs)}
      </p>)}
      {reader?.deadlineMs != null && <p>{reader.name} pairing deadline · {timestamp(reader.deadlineMs)}</p>}
      {room.breached && <Feedback tone="error">External autoplay breached the episode limit.</Feedback>}
      {room.discrepancies.length > 0 &&
        <Feedback tone="pending">Observations disagree on {room.discrepancies.join(", ")}.</Feedback>}
    </section>
  );
}

export function Plex({ view, room, send, disabled }: Props) {
  const model = view.projection;
  const [manual, setManual] = useState("");
  const playable = model.inventory.filter(item => item.playable && item.available);
  const item = playable.find(entry => entry.alias === manual) ?? playable[0];
  const history = model.history.filter(entry => entry.item === item?.alias);
  return (
    <div className="room-group">
      <SelectField label="Active Plex client" disabled={disabled} value={room.clientProfile ?? ""}
        onChange={event => send(room.alias, { op: "profile", profile: event.target.value })}>
        <option value="" disabled>Unknown profile</option>
        {model.profiles.map(profile => <option key={profile.alias} value={profile.alias}>
          {profile.name}{profile.restricted ? " · Restricted" : ""}
        </option>)}
      </SelectField>
      <p>This changes the {room.name} client. Reader settings stay the same.</p>
      {item ? <>
        <SelectField label="Film or episode" value={item.alias} onChange={event => setManual(event.target.value)}>
          {playable.map(entry => <option key={entry.alias} value={entry.alias}>{entry.title} · {entry.alias}</option>)}
        </SelectField>
        <form className="room-group" onSubmit={event => {
          event.preventDefault();
          if (room.clientProfile) send(room.alias, {
            op: "manual_start", profile: room.clientProfile, item: item.alias,
            position_ms: Number(new FormData(event.currentTarget).get("offset")),
          });
        }}>
          <TextField type="number" label="Start at (ms)" name="offset" min={0} max={604800000} defaultValue={0} required />
          <Button type="submit" variant="secondary" disabled={disabled || !room.clientProfile}>Start manual playback</Button>
        </form>
        <h3>Progress by profile</h3>
        <dl className="room-facts">
          {model.profiles.map(profile => {
            const entry = history.find(row => row.profile === profile.alias);
            return <div key={profile.alias}>
              <dt>{profile.name}</dt>
              <dd>{entry ? <>
                {duration(entry.positionMs)}{entry.durationMs !== null && " / " + duration(entry.durationMs)}
                {" · "}{entry.watched ? "Watched" : "Unwatched"}
                {entry.lastWatchedAt !== null && <small>Last watched {new Date(entry.lastWatchedAt * 1000).toISOString()}</small>}
              </> : "Unknown"}</dd>
            </div>;
          })}
        </dl>
      </> : <Feedback>No playable items available.</Feedback>}
    </div>
  );
}

const changes: Record<InventoryChange, string> = {
  remove: "Remove", restore: "Restore", rename: "Rename", original: "Original artwork",
  replaced: "Replace artwork", missing: "Remove artwork", malformed: "Break artwork",
};

export function Inventory({ view, disabled, send }: Controls & { view: Snapshot }) {
  const [selected, setSelected] = useState("");
  const items = view.projection.inventory;
  const item = items.find(entry => entry.alias === selected) ?? items[0];
  if (!item) return <Feedback>No media to change.</Feedback>;
  const options: InventoryChange[] = !item.available ? ["restore"] :
    item.kind === "episode" ? ["remove"] : ["remove", "rename", "original", "replaced", "missing", "malformed"];
  return (
    <div className="room-group">
      <SelectField label="Plex inventory" value={item.alias} onChange={event => setSelected(event.target.value)}>
        {items.map(entry => <option key={entry.alias} value={entry.alias}>{entry.title} · {entry.alias}</option>)}
      </SelectField>
      <p>{item.available ? "Available · Artwork " + (item.artwork ?? "unknown") : "Unavailable"}</p>
      <div className="ui-page-actions">
        {options.map(change => <Button key={change} variant="secondary" disabled={disabled}
          onClick={() => send("plex", { op: "inventory", item: item.alias, change })}>{changes[change]}</Button>)}
      </div>
      <p>Refresh the Beepcorn library to update its cache. Saved card designs stay unchanged.</p>
    </div>
  );
}

export function Connections({ view, disabled, send }: Controls & { view: Snapshot }) {
  const { ha, plexOnline, rooms, readers } = view.projection;
  const devices = [
    { alias: "ha", name: "Home Assistant", online: ha.online },
    { alias: "plex", name: "Plex", online: plexOnline },
    ...rooms.flatMap(room => [
      { alias: room.alias, name: room.name + " TV", online: room.online },
      { alias: room.shield.alias, name: room.name + " Shield", online: room.shield.online },
    ]),
    ...readers.map(reader => ({ alias: reader.alias, name: reader.name, online: reader.connected })),
  ];
  return (
    <ul className="room-group">
      {devices.map(device => <li className="room-line" key={device.alias}>
        <StatusLabel tone={device.online ? "ready" : "error"}>
          {device.name} · {device.online ? "Online" : "Offline"}
        </StatusLabel>
        <Button disabled={disabled} variant="secondary"
          aria-label={(device.online ? "Disconnect " : "Connect ") + device.name}
          onClick={() => send(device.alias, { op: device.online ? "disconnect" : "connect" })}>
          {device.online ? "Disconnect" : "Connect"}
        </Button>
      </li>)}
    </ul>
  );
}

export function HomeAssistant({ ha }: Pick<Projection, "ha">) {
  return (
    <div className="room-group">
      <p>{!ha.configured ? "Not configured" : ha.ready ? "Ready" : "Not ready"} · Connection {ha.epoch}</p>
      <p>Subscriptions · {ha.entitySubscriptions} entities · {ha.tagSubscriptions} tags</p>
      {ha.failure && <Feedback tone="error">{ha.failure}</Feedback>}
      <h3>Actual → observed</h3>
      <dl className="room-facts">
        {ha.entities.map(entity => <div key={entity.target + entity.kind}>
          <dt>{entity.target} · {entity.kind}</dt>
          <dd>{entity.actual ?? "Unknown"} → {entity.observed ?? "Unknown"}</dd>
        </div>)}
      </dl>
      <h3>Recent service calls</h3>
      {!ha.calls.length && <p>None yet.</p>}
      <ol className="room-group">
        {ha.calls.slice(-20).reverse().map((call, index) => <li key={index}>
          {timestamp(call.atMs)} · {call.target} · {call.command} {call.cue}
          {" · "}{call.accepted ? "Accepted" : "Rejected"}
        </li>)}
      </ol>
    </div>
  );
}
