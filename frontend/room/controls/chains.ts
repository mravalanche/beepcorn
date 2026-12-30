// SPDX-License-Identifier: AGPL-3.0-only
import type { Evidence } from "../client";

// Only explicit parent and request aliases are causal. Events with identical
// timestamps, devices or revision numbers may belong to unrelated taps.
export function eventChains(events: readonly Evidence[]) {
  const edges = new Map<number, Set<number>>();
  const requests = new Map<number, number>();
  function neighbours(key: number) {
    if (!edges.has(key)) edges.set(key, new Set());
    return edges.get(key)!;
  }
  function connect(a: number, b: number) {
    neighbours(a).add(b);
    neighbours(b).add(a);
  }
  for (const { sequence, parent, request } of events) {
    neighbours(sequence);
    if (parent != null) connect(sequence, parent);
    if (request != null) {
      const previous = requests.get(request);
      if (previous !== undefined) connect(sequence, previous);
      requests.set(request, sequence);
    }
  }
  const bySequence = new Map(events.map(event => [event.sequence, event]));
  type Chain = { targets: Set<string>; ids: Set<number>; missing: boolean };
  const result = new Map<number, Chain>();
  for (const id of edges.keys()) {
    if (result.has(id)) continue;
    const group: Chain = { targets: new Set(), ids: new Set([id]), missing: false };
    for (const cursor of group.ids) {
      result.set(cursor, group);
      const event = bySequence.get(cursor);
      if (event) group.targets.add(event.target);
      else group.missing = true;
      for (const link of neighbours(cursor)) group.ids.add(link);
    }
  }
  return result;
}

export type Filters = {
  source: string;
  action: string;
  destination: string;
  reader: string;
  outcome: string;
  request: string;
  start: string;
  end: string;
};

export const empty: Filters = {
  source: "", action: "", destination: "", reader: "", outcome: "", request: "", start: "", end: "",
};

export function filtered(events: readonly Evidence[], filters: Filters, selected?: number) {
  const chains = eventChains(events);
  return events.filter(event => {
    const group = chains.get(event.sequence)!;
    return (selected === undefined || group.ids.has(selected))
      && (!filters.source || event.source === filters.source)
      && (!filters.action || event.action === filters.action)
      && (!filters.reader || group.targets.has(filters.reader))
      && (!filters.destination || group.targets.has(filters.destination))
      && (!filters.outcome || event.outcome === filters.outcome)
      && (!filters.request || event.request === Number(filters.request))
      && (!filters.start || event.at_ms >= Number(filters.start))
      && (!filters.end || event.at_ms <= Number(filters.end));
  });
}
