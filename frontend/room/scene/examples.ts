// SPDX-License-Identifier: AGPL-3.0-only
// Storybook and component tests only. Runtime state comes from the room snapshot.
import type { Room, Stream } from "./model";

export const stream: Stream = {
  title: "The Lantern Trail",
  episode: "S1 E3 · Into the Mist",
  tile: 5,
  positionMs: 330000,
  durationMs: 1200000,
  state: "playing",
  profile: "Alex",
  source: "beepcorn",
};

export const lounge: Room = {
  alias: "lounge",
  name: "Lounge",
  powered: true,
  inputs: ["HDMI 1", "HDMI 2", "Live TV"],
  input: "HDMI 1",
  shield: {
    alias: "shield",
    input: "HDMI 1",
    awake: true,
    connected: true,
    plexOpen: true,
    ready: true,
  },
  observation: "current",
  stream,
};

export const standby: Room = {
  ...lounge, stream: null, powered: false, input: "Live TV",
  shield: { ...lounge.shield, awake: false, plexOpen: false, ready: false },
};

export const study: Room = {
  ...standby, alias: "study", name: "Study", shield: { ...standby.shield, alias: "study-shield" },
};
