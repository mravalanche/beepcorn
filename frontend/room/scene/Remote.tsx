// SPDX-License-Identifier: AGPL-3.0-only
import { useState } from "react";
import { Button, SelectField } from "../../src/ui";
import { type DeviceActions, type Room, type Stream, duration } from "./model";

type Props = DeviceActions & { room: Room };

function Seek({ stream, disabled, onSeek }: {
  stream: Stream;
  disabled?: boolean;
  onSeek: (ms: number) => void;
}) {
  const [draft, setDraft] = useState<number>();
  const position = draft ?? stream.positionMs;
  return (
    <div className="room-seek">
      <label>
        Seek to {duration(position)} of {duration(stream.durationMs)}
        <input
          type="range" aria-label="Seek position" min={0} max={stream.durationMs}
          step={1000} value={position} aria-valuetext={duration(position)}
          disabled={disabled} onChange={event => setDraft(event.currentTarget.valueAsNumber)}
        />
      </label>
      <Button
        variant="secondary" disabled={disabled || draft === undefined}
        onClick={() => { onSeek(position); setDraft(undefined); }}
      >
        Seek
      </Button>
    </div>
  );
}

export function Remote({ room, onCommand, disabled }: Props) {
  const { stream, shield } = room;
  const canResume = stream?.state === "paused" || stream?.state === "buffering";
  const unavailable = disabled || room.observation !== "current" || !shield.awake || !shield.connected || !stream;
  return (
    <div className="room-remote" role="group" aria-label="Manual remote">
      <span>Remote</span>
      <Button
        variant="secondary" disabled={disabled || room.powered === null}
        onClick={() => onCommand(room.alias, { op: "power", on: !room.powered })}
      >
        <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round">
          <path d="M12 3V11M7 6A8.5 8.5 0 1 0 17 6" />
        </svg>
        {room.powered === null ? "TV power" : room.powered ? "TV off" : "TV on"}
      </Button>
      <Button
        variant="secondary"
        disabled={unavailable || (!canResume && stream?.state !== "playing")}
        onClick={() => onCommand(shield.alias, { op: canResume ? "resume" : "pause" })}
      >
        <svg aria-hidden="true" viewBox="0 0 24 24" fill="currentColor">
          <path d={canResume ? "M5 3L21 12L5 21Z" : "M5 4H10V20H5ZM14 4H19V20H14Z"} />
        </svg>
        {canResume ? "Resume" : "Pause"}
      </Button>
      <Button
        variant="secondary" disabled={unavailable}
        onClick={() => onCommand(shield.alias, { op: "stop" })}
      >
        <svg aria-hidden="true" viewBox="0 0 24 24" fill="currentColor">
          <rect x="4" y="4" width="16" height="16" rx="3" />
        </svg>
        Stop
      </Button>
    </div>
  );
}

export function DeviceSettings({ room, disabled, onCommand }: Props) {
  const { stream, shield } = room;
  const plex = shield.plexOpen === null ? "unknown" : shield.plexOpen ? "open" : "closed";
  const readiness = shield.ready === null ? "readiness unknown" : shield.ready ? "ready" : "not ready";
  return (
    <details className="room-devices">
      <summary>Input, seek and Shield controls</summary>
      <div className="room-device-settings">
        <SelectField
          label="TV input" value={room.input ?? ""}
          disabled={disabled || !room.powered || !room.inputs.length}
          onChange={event => onCommand(room.alias, { op: "select_input", input: event.target.value })}
        >
          {room.input === null && <option disabled value="">Unknown</option>}
          {room.inputs.map(input => <option key={input}>{input}</option>)}
        </SelectField>
        {stream && (
          <Seek
            key={JSON.stringify([stream.title, stream.episode, stream.profile, stream.durationMs])}
            stream={stream}
            disabled={disabled || room.observation !== "current" || !shield.awake || !shield.connected}
            onSeek={ms => onCommand(shield.alias, { op: "seek", ms })}
          />
        )}
        <p>Plex {plex} · {readiness}</p>
        <div className="ui-page-actions" role="group" aria-label="Manual Shield controls">
          {stream && (
            <Button
              variant="secondary"
              disabled={disabled || room.observation !== "current" || !shield.awake || !shield.connected || stream.state !== "playing"}
              onClick={() => onCommand(shield.alias, { op: "buffer" })}
            >
              Simulate buffering
            </Button>
          )}
          <Button
            variant="secondary" disabled={disabled || shield.awake === null}
            onClick={() => onCommand(shield.alias, { op: "power", on: !shield.awake })}
          >
            {shield.awake ? "Sleep Shield" : "Wake Shield"}
          </Button>
          <Button
            variant="secondary" disabled={disabled || shield.connected === null}
            onClick={() => onCommand(shield.alias, { op: "network", on: !shield.connected })}
          >
            {shield.connected ? "Disconnect Shield" : "Connect Shield"}
          </Button>
          <Button
            variant="secondary" disabled={disabled || !shield.awake || shield.plexOpen === null}
            onClick={() => onCommand(shield.alias, { op: "launch_plex", on: !shield.plexOpen })}
          >
            {shield.plexOpen ? "Close Plex" : "Launch Plex"}
          </Button>
          <Button
            variant="secondary" disabled={disabled || !shield.awake || !shield.plexOpen || shield.ready === null}
            onClick={() => onCommand(shield.alias, { op: "ready", on: !shield.ready })}
          >
            {shield.ready ? "Set Plex not ready" : "Set Plex ready"}
          </Button>
        </div>
      </div>
    </details>
  );
}
