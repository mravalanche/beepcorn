// SPDX-License-Identifier: AGPL-3.0-only
// Static examples for stories and component tests only.
import type { Evidence, Snapshot } from "../client";
import type { Slot } from "../projection";
import { cards, den, hall, held, phone } from "../readers/examples";
import type { Reader } from "../readers/model";
import { lounge, study } from "../scene/examples";

function slot(reader: Reader): Slot {
  return {
    ...reader, presence: reader.card ? "on" : "off", deadlineMs: null,
    cues: reader.cues.map(cue => ({ ...cue, light: true, sound: true, volume: 50 })),
  };
}

function event(sequence: number, source: string, target: string, action: string, outcome: string,
  parent: number | null = null, request: number | null = null): Evidence {
  return { sequence, at_ms: 2000, source, target, action, outcome, reason: null, revision: null, parent, request };
}

const events = [
  event(1, "control", "desk", "present", "accepted"),
  event(2, "control", "hall", "present", "accepted"),
  event(3, "reader", "desk", "read", "observed", 1),
  event(4, "reader", "hall", "read", "observed", 2),
  event(5, "app", "lounge", "request", "pending", 3, 5),
  event(6, "app", "study", "request", "pending", 4, 6),
  event(7, "plex", "study", "start", "unknown", null, 6),
  event(8, "app", "study", "outcome", "timeout", 6, 6),
  event(9, "plex", "lounge", "start", "observed", 5, 5),
  event(10, "app", "lounge", "outcome", "success", null, 5),
];

export const example: Snapshot = {
  fixture: "family", now_ms: 360000, generation: "sample", epoch: 1, speed: 0, sequence: events.length,
  actors: ["ha", "plex", "desk", "hall", "lounge", "study"].map(alias => ({
    alias, kind: ["desk", "hall"].includes(alias) ? "reader" : ["ha", "plex"].includes(alias) ? alias : "tv", version: 1,
  })),
  events,
  projection: {
    rooms: [lounge, study].map(room => ({
      ...room, online: true, shield: { ...room.shield, online: true },
      stream: room.stream ? { ...room.stream, item: "series-1-3" } : null,
      clientProfile: room.stream ? "alex" : "sam", observedProfile: room.stream ? "alex" : null,
      observedItem: room.stream ? "series-1-3" : null,
      ownedBy: room.stream ? "desk" : null, verified: !!room.stream, remainingEpisodes: room.stream ? 1 : null,
      discrepancies: [], pending: [], singleItem: true, breached: false,
    })),
    cards, readers: [held, hall, phone, den].map(slot),
    ha: {
      online: true, ready: true, configured: true, epoch: 1, entitySubscriptions: 1, tagSubscriptions: 1, failure: null,
      entities: [{ target: "desk", kind: "presence", actual: "on", observed: "on" }],
      calls: [{ atMs: 2000, target: "desk", command: "cue", accepted: true, cue: "success" }],
    },
    plexOnline: true,
    profiles: [{ name: "Alex", alias: "alex", restricted: false }, { name: "Sam", alias: "sam", restricted: false }],
    history: [{ profile: "alex", item: "series-1-3", positionMs: 330000, durationMs: 1200000, watched: false, lastWatchedAt: null }],
    inventory: [
      { alias: "series-1-3", title: "The Lantern Trail · S1 E3 · Into the Mist", kind: "episode", tile: 5,
        playable: true, available: true, artwork: "original" },
      { alias: "film", title: "The Midnight Line", kind: "film", tile: 0, playable: true, available: true, artwork: "original" },
    ],
    faults: [],
  },
};
