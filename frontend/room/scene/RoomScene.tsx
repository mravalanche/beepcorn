// SPDX-License-Identifier: AGPL-3.0-only
import { Button, Feedback, StatusLabel } from "../../src/ui";
import { DeviceSettings, Remote } from "./Remote";
import { screenState, Television, visibleStream } from "./Television";
import { type Room, type DeviceActions, duration } from "./model";
import "./scene.css";

function RoomSwitcher({ rooms, active, onSelect }: {
  rooms: readonly Room[];
  active: Room;
  onSelect: (alias: string) => void;
}) {
  return (
    <div className="room-switcher" role="group" aria-label="View room">
      {rooms.map(room => (
        <Button
          key={room.alias} variant="secondary" aria-pressed={room === active}
          aria-label={room.name} onClick={() => onSelect(room.alias)}
        >
          <span>
            <strong>{room.name}</strong>
            <StatusLabel tone={room.observation !== "current" ? "pending" : room.powered ? "ready" : "neutral"}>
              {screenState(room)}{room !== active && visibleStream(room) && ` · ${room.stream?.title}`}
            </StatusLabel>
          </span>
        </Button>
      ))}
    </div>
  );
}

function Console({ room }: { room: Room }) {
  const { shield } = room;
  return (
    <div className="room-console">
      <span className="room-box" data-awake={shield.awake} aria-hidden="true" />
      <span>
        Shield {shield.awake === null ? "unknown" : shield.awake ? "awake" : "asleep"}
        {shield.connected === false ? " · Offline" : shield.connected === null ? " · Network unknown" : ""}
      </span>
      <span>Input · {room.input ?? "Unknown"}</span>
    </div>
  );
}

function SessionNote({ room }: { room: Room }) {
  const { stream } = room;
  if (room.observation !== "current") {
    return <Feedback tone="pending">Plex session {room.observation}. Playback controls need a fresh observation.</Feedback>;
  }
  if (!stream) return null;
  const source = { manual: "Manual playback", beepcorn: "Beepcorn playback", unknown: "Unknown source" };
  return visibleStream(room) ? (
    <p className="room-source">{source[stream.source]}</p>
  ) : (
    <Feedback tone="pending">
      {source[stream.source]} · Plex reports {stream.title} {stream.state} at {duration(stream.positionMs)}.
      {" "}The TV isn’t showing this stream.
    </Feedback>
  );
}

export function RoomScene({ rooms, selected, onSelect, disabled, onCommand }: DeviceActions & {
  rooms: readonly Room[];
  selected: string;
  onSelect: (alias: string) => void;
}) {
  const room = rooms.find(item => item.alias === selected) ?? rooms[0];
  if (!room) return <Feedback>No virtual rooms available.</Feedback>;
  const controls = { room, disabled, onCommand };
  return (
    <section className="room-scene" aria-label="Television and remote">
      <RoomSwitcher rooms={rooms} active={room} onSelect={onSelect} />
      <div className="room-theatre">
        <Television room={room} />
        <Console room={room} />
      </div>
      <SessionNote room={room} />
      <Remote {...controls} />
      <DeviceSettings key={room.alias} {...controls} />
    </section>
  );
}
