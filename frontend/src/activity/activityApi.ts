// SPDX-License-Identifier: AGPL-3.0-only
export const activityKinds = {
  scan: "Scan",
  playback_request: "Playback request",
  playback_outcome: "Playback result",
  pairing: "Pairing",
  card_edit: "Card edit",
  reader_edit: "Reader edit",
  configuration_edit: "Configuration edit",
  connection: "Connection",
} as const;

export const activityOutcomes = {
  pending: "Pending",
  success: "Succeeded",
  failure: "Failed",
  ignored: "Ignored",
} as const;

export type ActivityFilters = {
  kind: keyof typeof activityKinds | "";
  outcome: keyof typeof activityOutcomes | "";
  reader_id: string;
};

export type ActivityEntry = {
  id: number;
  occurred_at_ms: number;
  kind: keyof typeof activityKinds;
  outcome: keyof typeof activityOutcomes;
  card_id: number | null;
  reader_id: string | null;
  destination_id: string | null;
  request_id: string | null;
  details: {
    operation: string | null;
    reason: string | null;
    integration: string | null;
    season: number | null;
    episode: number | null;
  };
};

type ActivityResult = {
  entries: ActivityEntry[];
  next_before_id: number | null;
};

export type ActivityReader = { id: string; name: string };

type StreamHandlers = {
  connected: () => void;
  interrupted: (closed: boolean) => void;
  received: (entry: ActivityEntry) => void;
};

export interface ActivityApi {
  getHistory(filters: ActivityFilters, beforeId: number | null, signal: AbortSignal): Promise<ActivityResult>;
  getReaders(signal: AbortSignal): Promise<ActivityReader[]>;
  getRetention(signal: AbortSignal): Promise<number>;
  saveRetention(days: number, signal: AbortSignal): Promise<number>;
  openStream(filters: ActivityFilters, afterId: number, handlers: StreamHandlers): () => void;
}

const endpoint = "/api/v1/activity";
export const maximumRetention = 3650;
const maximumDate = 8_640_000_000_000_000;

function filterParams(filters: ActivityFilters): URLSearchParams {
  const params = new URLSearchParams();
  if (filters.kind) params.set("kind", filters.kind);
  if (filters.outcome) params.set("outcome", filters.outcome);
  if (filters.reader_id) params.set("reader_id", filters.reader_id);
  return params;
}

async function request<T>(path: string, options: RequestInit): Promise<T> {
  const response = await fetch(path, options);
  if (!response.ok) throw new Error("The activity request failed.");
  return response.json() as Promise<T>;
}

function isEntry(value: unknown): value is ActivityEntry {
  if (!value || typeof value !== "object") return false;
  const entry = value as Partial<ActivityEntry>;
  return typeof entry.id === "number" && Number.isSafeInteger(entry.id) && entry.id > 0
    && typeof entry.occurred_at_ms === "number" && Number.isSafeInteger(entry.occurred_at_ms)
    && entry.occurred_at_ms >= 0 && entry.occurred_at_ms <= maximumDate
    && typeof entry.kind === "string" && Object.hasOwn(activityKinds, entry.kind)
    && typeof entry.outcome === "string" && Object.hasOwn(activityOutcomes, entry.outcome);
}

function retentionDays(days: number): number {
  if (!Number.isInteger(days) || days < 1 || days > maximumRetention) {
    throw new Error("The activity retention is invalid.");
  }
  return days;
}

export const activityApi: ActivityApi = {
  async getHistory(filters, beforeId, signal) {
    const params = filterParams(filters);
    params.set("limit", "25");
    if (beforeId !== null) params.set("before_id", String(beforeId));
    const result = await request<ActivityResult>(`${endpoint}?${params}`, { signal });
    if (!Array.isArray(result.entries) || !result.entries.every(isEntry)
      || (result.next_before_id !== null
        && (!Number.isSafeInteger(result.next_before_id) || result.next_before_id < 1))) {
      throw new Error("The activity history is invalid.");
    }
    return result;
  },
  async getReaders(signal) {
    const readers = await request<ActivityReader[]>("/api/v1/readers", { signal });
    if (!Array.isArray(readers)
      || !readers.every((item) => item && typeof item.id === "string" && typeof item.name === "string")) {
      throw new Error("The activity readers are invalid.");
    }
    return readers;
  },
  async getRetention(signal) {
    const { days } = await request<{ days: number }>(`${endpoint}/retention`, { signal });
    return retentionDays(days);
  },
  async saveRetention(days, signal) {
    const saved = await request<{ days: number }>(`${endpoint}/retention`, {
      method: "PUT",
      headers: { "Content-Type": "application/json", "X-Beepcorn-Request": "1" },
      body: JSON.stringify({ days }),
      signal,
    });
    return retentionDays(saved.days);
  },
  openStream(filters, afterId, handlers) {
    const params = filterParams(filters);
    params.set("after_id", String(afterId));
    const source = new EventSource(`${endpoint}/stream?${params}`);
    source.onopen = handlers.connected;
    source.onerror = () => handlers.interrupted(source.readyState === EventSource.CLOSED);
    source.addEventListener("activity", (message: MessageEvent<string>) => {
      let entry: unknown;
      try {
        entry = JSON.parse(message.data);
      } catch {
        return;
      }
      if (isEntry(entry)) handlers.received(entry);
    });
    return () => source.close();
  },
};
