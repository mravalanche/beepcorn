// SPDX-License-Identifier: AGPL-3.0-only
// Storybook and component tests only.
import type { Card, Reader } from "./model";

export const cards: Card[] = [
  {
    alias: "film", label: "The Midnight Line", tile: 0, sticker: "written", binding: "verified",
    design: { title: "The Midnight Line", revision: 2, printed: true },
  },
  {
    alias: "series", label: "The Lantern Trail", tile: 5, sticker: "written", binding: "verified",
    design: { title: "The Lantern Trail", revision: 1, printed: false },
  },
  { alias: "blank", label: "Blank sticker", sticker: "blank", binding: "unpaired" },
  { alias: "spare", label: "Spare sticker", sticker: "blank", binding: "unpaired" },
  { alias: "unknown", label: "Mystery card", sticker: "written", binding: "unknown" },
  { alias: "disabled", label: "Inactive card", sticker: "disabled", binding: "unpaired" },
  { alias: "unreadable", label: "Damaged sticker", sticker: "unreadable", binding: "unknown" },
];

export const desk: Reader = {
  alias: "desk", name: "Desk", role: "both", profile: "Alex", destination: "Lounge",
  card: null, connected: true,
  capabilities: {
    read: true, removal: true, write: true, readback: true, phone: false,
    light: true, sound: true, volume: 50,
  },
  cues: [],
};

export const hall: Reader = {
  ...desk, alias: "hall", name: "Hall", profile: "Sam", capabilities: { ...desk.capabilities, phone: true },
};

export const phone: Reader = {
  alias: "phone", name: "Phone", role: "programming", card: null, connected: true, cues: [],
  capabilities: { ...desk.capabilities, phone: true, light: false, sound: false, write: false, readback: false },
};

export const den: Reader = {
  ...desk, alias: "den", name: "Den", role: "playback", destination: "Study",
  capabilities: { ...desk.capabilities, write: false, readback: false },
};

export const held: Reader = {
  ...desk, card: "series",
  cues: [
    { kind: "read", outcome: "delivered", atMs: 1000 },
    { kind: "success", outcome: "delivered", atMs: 2000 },
  ],
};

export const writing: Reader = { ...desk, card: "blank", pairing: "verify", write: "checking" };
export const mismatch: Reader = { ...desk, card: "blank", pairing: "mismatch", write: "written" };
