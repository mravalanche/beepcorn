// SPDX-License-Identifier: AGPL-3.0-only
import type { Projection } from "./projection";
import type { ReaderCommand } from "./readers/model";
import type { DeviceCommand } from "./scene/model";

export type Evidence = {
  sequence: number;
  at_ms: number;
  source: string;
  target: string;
  action: string;
  outcome: string;
  parent: number | null;
  request: number | null;
  reason: string | null;
  revision: number | null;
};

export type Snapshot = {
  generation: string;
  sequence: number;
  now_ms: number;
  speed: number;
  actors: readonly { alias: string; kind: string; version: number }[];
  epoch: number;
  fixture: "clean" | "family";
  projection: Projection;
  events: readonly Evidence[];
};

export type InventoryChange = "remove" | "restore" | "rename" | "original" | "replaced" | "missing" | "malformed";

export type Command =
  | ReaderCommand
  | { op: "substitute"; card: string }
  | { op: "pause" | "buffer" | "resume" | "restart" | "stop" | "connect" | "disconnect" | "step" | "restart_app" }
  | { op: "advance"; ms: number }
  | { op: "speed"; value: 0 | 1 | 10 | 60 | 600 }
  | { op: "seek"; position_ms: number }
  | { op: "profile"; profile: string }
  | { op: "manual_start"; profile: string; item: string; position_ms: number }
  | { op: "television"; control: "power" | "player" | "ready" | "network"; value: boolean }
  | { op: "television"; control: "app"; value: "home" | "plex" }
  | { op: "television"; control: "input"; value: string }
  | { op: "inventory"; item: string; change: InventoryChange }
  | { op: "reset"; fixture: Snapshot["fixture"] }
  | { op: "release"; barrier: string }
  | { op: "clear"; on?: string }
  | { op: "fault"; on: string; phase: "before" | "after" | "observation";
      effect: "fail" | "drop" | "delay" | "duplicate" | "disconnect" | "stale" | "corrupt" | "barrier" | "reorder" | "conflict";
      ms?: number; hits: number; occurrence?: number; ttl_ms?: number; barrier?: string;
      conflict?: "wrong_input" | "wrong_player" | "wrong_profile" | "wrong_item" };

export type Controls = { disabled: boolean; send: (target: string, command: Command) => void };

export function manualCommand(player: boolean, command: DeviceCommand): Command {
  switch (command.op) {
    case "power": return { op: "television", control: player ? "player" : "power", value: command.on };
    case "launch_plex": return { op: "television", control: "app", value: command.on ? "plex" : "home" };
    case "select_input": return { op: "television", control: "input", value: command.input };
    case "ready":
    case "network": return { op: "television", control: command.op, value: command.on };
    case "seek": return { op: "seek", position_ms: command.ms };
    default: return command;
  }
}

const base = "/room/api/v1/";
export class RoomError extends Error {
  constructor(readonly status: number) {
    super("Room request failed");
  }
}

async function request(path: string, signal: AbortSignal, init?: RequestInit) {
  const response = await fetch(base + path, {
    signal: AbortSignal.any([signal, AbortSignal.timeout(15000)]),
    credentials: "same-origin", cache: "no-store", redirect: "error", ...init,
  });
  if (!response.ok) throw new RoomError(response.status);
  return response.json();
}

export async function snapshot(signal: AbortSignal): Promise<Snapshot> {
  const view = await request("snapshot", signal);
  if (!view?.generation || !Number.isSafeInteger(view.sequence) || !Number.isSafeInteger(view.now_ms)
    || !Array.isArray(view.actors) || !Array.isArray(view.events)
    || !Array.isArray(view.projection?.rooms) || !Array.isArray(view.projection.readers)
    || !Array.isArray(view.projection.cards)) throw new RoomError(502);
  return view;
}

export async function submit(
  view: Snapshot, csrf: string, target: string, command: Command, signal: AbortSignal,
) {
  const actor = view.actors.find(item => item.alias === target);
  if (!actor) throw new RoomError(409);
  const receipt = await request("actions", signal, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Beepcorn-Request": "1", "X-Room-CSRF": csrf },
    body: JSON.stringify({
      generation: view.generation, action_id: crypto.randomUUID(), target, version: actor.version, command,
    }),
  });
  if (command.op !== "reset" && (receipt?.generation !== view.generation ||
    !Number.isSafeInteger(receipt.sequence) || !Number.isSafeInteger(receipt.version))) {
    throw new RoomError(502);
  }
}

// SSE carries evidence, never client-side state transitions. Coalesce bursts into
// one authoritative read, keeping a single request in flight per subscription.
export function observe(
  signal: AbortSignal,
  update: (snapshot: Snapshot) => void,
  offline: () => void,
  expired: () => void,
  gap: () => void,
) {
  let stream: EventSource | undefined;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let due = Infinity;
  let busy = false;
  let queued = false;
  let cursor = 0;
  let generation: string | undefined;
  let attempts = 0;

  function close() {
    clearTimeout(timer);
    due = Infinity;
    stream?.close();
    stream = undefined;
  }

  function schedule(ms: number) {
    if (signal.aborted) return;
    if (busy) { queued = true; return; }
    const when = performance.now() + ms;
    if (when >= due) return;
    due = when;
    clearTimeout(timer);
    timer = setTimeout(read, ms);
  }

  function resync() {
    close();
    gap();
    schedule(0);
  }

  function listen(view: Snapshot) {
    cursor = view.sequence;
    const params = new URLSearchParams({ generation: view.generation, cursor: String(cursor) });
    const source = new EventSource(base + "events?" + params);
    stream = source;
    source.addEventListener("change", event => {
      if (stream !== source) return;
      if (Number(event.lastEventId) !== cursor + 1) return resync();
      cursor++;
      schedule(60);
    });
    source.addEventListener("gap", () => { if (stream === source) resync(); });
    source.onopen = () => { if (stream === source) schedule(0); };
    source.onerror = () => {
      if (stream !== source) return;
      offline();
      // EventSource resumes with Last-Event-ID. A closed stream (e.g. expired
      // session) needs a new authenticated snapshot to discover why it ended.
      if (source.readyState === EventSource.CLOSED) close();
      schedule(1500);
    };
  }

  async function read() {
    clearTimeout(timer);
    due = Infinity;
    busy = true;
    let next: number | undefined;
    try {
      const view = await snapshot(signal);
      if (signal.aborted) return;
      if (generation !== undefined && generation !== view.generation) {
        close();
        gap();
      }
      generation = view.generation;
      if (!stream) listen(view);
      update(view);
      if (stream?.readyState === EventSource.CONNECTING) offline();
      attempts = 0;
      if (view.speed > 0) next = 500;
    } catch (error) {
      if (signal.aborted) return;
      close();
      if (error instanceof RoomError && [401, 403].includes(error.status)) {
        queued = false;
        expired();
      } else {
        offline();
        next = Math.min(10000, 1000 * 2 ** attempts++);
      }
    } finally {
      busy = false;
      if (queued || next !== undefined) schedule(queued ? 0 : next!);
      queued = false;
    }
  }
  signal.addEventListener("abort", close, { once: true });
  void read();
  return () => schedule(0);
}
