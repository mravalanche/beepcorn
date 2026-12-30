// SPDX-License-Identifier: AGPL-3.0-only
import { type Room, type Stream, duration } from "./model";
import { Lamp, Plant } from "./Furnishings";
import { Poster } from "./Poster";

const playback = { playing: "Playing", paused: "Paused", buffering: "Buffering", unknown: "Unknown" };

export function screenState(room: Room) {
  const { shield } = room;
  if (room.powered === false) return "Standby";
  if (room.powered === null) return "TV state unknown";
  if (room.input === null) return "Input unknown";
  if (room.input !== shield.input) return room.input;
  if (shield.awake !== true) return shield.awake === false ? "Shield asleep" : "Shield state unknown";
  if (shield.connected !== true) return shield.connected === false ? "Shield offline" : "Connection unknown";
  if (!shield.plexOpen) return shield.plexOpen === false ? "Shield home" : "Plex state unknown";
  if (room.observation !== "current") return room.observation === "stale" ? "Stale observation" : "Unknown session";
  if (room.stream) return playback[room.stream.state];
  if (shield.ready === null) return "Readiness unknown";
  return shield.ready ? "Plex ready" : "Plex starting";
}

export function visibleStream(room: Room) {
  return room.powered && room.input === room.shield.input && room.shield.awake &&
    room.shield.connected && room.shield.plexOpen && room.observation === "current"
    ? room.stream : null;
}

export function Playhead({ stream }: { stream: Stream }) {
  const elapsed = duration(stream.positionMs);
  const total = duration(stream.durationMs);
  return (
    <div className="room-playhead">
      <progress
        aria-label="Playback progress" aria-valuetext={`${elapsed} of ${total}`}
        value={stream.positionMs} max={stream.durationMs}
      />
      <span>{elapsed}</span>
      <span>{total}</span>
    </div>
  );
}

export function Television({ room }: { room: Room }) {
  const stream = visibleStream(room);
  const state = screenState(room);
  return (
    <div className="room-stage">
      <Plant />
      <div className="room-television" role="group" aria-label={`${room.name} TV`} data-on={room.powered}>
        {stream ? (
          <div className="room-programme">
            <div className="room-cover"><Poster tile={stream.tile} /></div>
            <div>
              <span className="room-screen-state">{state} · {stream.profile ?? "Unknown profile"}</span>
              <h2>{stream.title}</h2>
              {stream.episode && <p>{stream.episode}</p>}
              <Playhead stream={stream} />
            </div>
          </div>
        ) : (
          <div className="room-idle">
            <svg aria-hidden="true" viewBox="0 0 48 48" fill="none" stroke="currentColor" strokeWidth="4" strokeLinecap="round">
              {room.powered ? (
                <path d="M8 13H40V33H8ZM18 40H30M24 34V39" />
              ) : (
                <path d="M24 5V23M14 11A17 17 0 1 0 34 11" />
              )}
            </svg>
            <h2>{state}</h2>
          </div>
        )}
      </div>
      <Lamp />
    </div>
  );
}
