// SPDX-License-Identifier: AGPL-3.0-only
import type { Meta, StoryObj } from "@storybook/react-vite";
import { useState } from "react";
import { type Theme, ThemeProvider } from "../../src/theme";
import { RoomShell } from "../RoomShell";
import { RoomScene } from "./RoomScene";
import { lounge, standby, stream, study } from "./examples";
import type { Room } from "./model";

const meta = { title: "Virtual Living Room/Scene", parameters: { layout: "fullscreen" } } satisfies Meta;
export default meta;

function Scene({ room, offline }: { room: Room; offline: boolean }) {
  const [selected, select] = useState(room.alias);
  const [last, setLast] = useState("");
  return (
    <RoomShell connection={offline ? "offline" : "online"}>
      <RoomScene
        rooms={[room, study]} selected={selected} onSelect={select} disabled={offline}
        onCommand={(target, command) => setLast(`Manual · ${target} · ${command.op}`)}
      />
      {last && <p role="status">{last}</p>}
    </RoomShell>
  );
}

function example(theme: Theme, room: Room, offline = false): StoryObj<typeof meta> {
  return {
    render: () => (
      <ThemeProvider initialPreference={theme}>
        <Scene room={room} offline={offline} />
      </ThemeProvider>
    ),
  };
}

const disagreement: Room = { ...lounge, powered: false };
const longTitle: Room = {
  ...lounge,
  stream: {
    ...stream, state: "paused", tile: undefined,
    title: "A Very Long Trail Through the Woods and the Haunted Mountains Beyond the Distant Sea",
  },
};
const stale: Room = { ...lounge, observation: "stale" };
export const LightPlaying = example("light", lounge);
export const DarkPlaying = example("dark", lounge);
export const LightStandby = example("light", standby);
export const DarkStandby = example("dark", standby);
export const LightDisagreement = example("light", disagreement);
export const DarkDisagreement = example("dark", disagreement);
export const LightLongTitle = example("light", longTitle);
export const DarkLongTitle = example("dark", longTitle);
export const LightOffline = example("light", stale, true);
export const DarkOffline = example("dark", stale, true);
