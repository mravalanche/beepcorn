// SPDX-License-Identifier: AGPL-3.0-only
// Wire projection from dev/living_room/projection.py. All identifiers are fixture aliases.
import type { Card, Reader, Cue } from "./readers/model";
import type { Room } from "./scene/model";

export type Pending = {
  action: "home" | "off" | "confirm";
  deadlineMs: number;
  reader: string | null;
};

export type Scene = Room & {
  online: boolean;
  shield: Room["shield"] & { online: boolean };
  stream: (NonNullable<Room["stream"]> & { item: string | null }) | null;
  clientProfile: string | null;
  observedProfile: string | null;
  observedItem: string | null;
  ownedBy: string | null;
  verified: boolean;
  remainingEpisodes: number | null;
  discrepancies: readonly string[];
  pending: readonly Pending[];
  singleItem: boolean;
  breached: boolean;
};

export type Slot = Omit<Reader, "cues"> & {
  deadlineMs: number | null;
  presence: string | null;
  cues: readonly (Cue & {light: boolean; sound: boolean; volume: number})[];
};

export type HA = {
  online: boolean;
  configured: boolean;
  ready: boolean;
  epoch: number;
  entitySubscriptions: number;
  tagSubscriptions: number;
  failure: string | null;
  entities: readonly {
    target: string;
    kind: "presence" | "power" | "input" | "app" | "network" | "ready";
    actual: string | null;
    observed: string | null;
  }[];
  calls: readonly {
    atMs: number;
    target: string;
    command: string;
    cue: Cue["kind"] | null;
    accepted: boolean;
  }[];
};

export type Projection = {
  rooms: readonly Scene[];
  readers: readonly Slot[];
  cards: readonly Card[];
  profiles: readonly {alias: string; name: string; restricted: boolean}[];
  history: readonly {
    profile: string;
    item: string;
    positionMs: number;
    durationMs: number | null;
    watched: boolean;
    lastWatchedAt: number | null;
  }[];
  inventory: readonly {
    alias: string;
    title: string;
    tile: number | null;
    available: boolean;
    artwork: "original" | "replaced" | "malformed" | "missing" | null;
    playable: boolean;
    kind: "film" | "series" | "episode";
  }[];
  plexOnline: boolean;
  ha: HA;
  faults: readonly {
    target: string;
    on: string;
    effect: string;
    phase: string;
    waiting: boolean;
    remaining: number;
    seen: number;
    occurrence: number;
    ms: number | null;
    conflict: string | null;
  }[];
};
