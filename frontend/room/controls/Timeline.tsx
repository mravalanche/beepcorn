// SPDX-License-Identifier: AGPL-3.0-only
import { useRef, useState } from "react";
import { ActivityRow, Button, Feedback, SelectField, TextField, type StatusTone } from "../../src/ui";
import type { Evidence, Snapshot } from "../client";
import { words } from "./Faults";
import { timestamp } from "./RunControls";
import { empty, eventChains, filtered, type Filters } from "./chains";

const windowSize = 24;

function tone(outcome: string): StatusTone {
  if (["failed", "timeout", "mismatch", "lost", "unavailable", "rejected"].includes(outcome)) return "error";
  if (["success", "completed", "delivered"].includes(outcome)) return "ready";
  if (["unknown", "stale", "pending", "dropped", "blocked", "unknown_tag"].includes(outcome)) return "pending";
  return "neutral";
}

function FiltersPanel({ view, events, filters, change }: {
  view: Snapshot;
  events: readonly Evidence[];
  filters: Filters;
  change: (next: Filters) => void;
}) {
  function options(label: string, key: "source" | "action" | "outcome" | "destination" | "reader", values: string[]) {
    return <SelectField label={label} value={filters[key]}
      onChange={event => change({ ...filters, [key]: event.target.value })}>
      <option value="">All</option>
      {[...new Set([...values, filters[key]].filter(Boolean))].sort().map(value =>
        <option key={value} value={value}>{words(value)}</option>)}
    </SelectField>;
  }
  function number(label: string, key: "start" | "end" | "request") {
    return <TextField type="number" min={key === "request" ? 1 : 0} label={label} value={filters[key]}
      onChange={event => change({ ...filters, [key]: event.target.value })} />;
  }
  return (
    <details>
      <summary>Filter events</summary>
      <div className="room-filters">
        {options("Source", "source", events.map(event => event.source))}
        {options("Action", "action", events.map(event => event.action))}
        {options("Outcome", "outcome", events.map(event => event.outcome))}
        {options("Destination", "destination", view.projection.rooms.map(room => room.alias))}
        {options("Reader in chain", "reader", view.projection.readers.map(reader => reader.alias))}
        {number("Request number", "request")}
        {number("From (ms)", "start")}
        {number("Through (ms)", "end")}
      </div>
    </details>
  );
}

export function Timeline({ view }: { view: Snapshot }) {
  const [paused, setPaused] = useState<readonly Evidence[]>();
  const [filters, setFilters] = useState(empty);
  const [selected, setSelected] = useState<number>();
  const [offset, setOffset] = useState(0);
  const list = useRef<HTMLOListElement>(null);
  const events = paused ?? view.events;
  const chain = selected !== undefined && eventChains(events).get(selected);
  const matching = filtered(events, filters, selected);
  if (!chain) matching.reverse();
  const page = matching.slice(offset, offset + windowSize);

  function jump(index = 0) {
    setOffset(index);
    if (list.current) list.current.scrollTop = 0;
  }
  function follow() {
    setPaused(undefined);
    setSelected(undefined);
    jump();
  }
  function focus(sequence: number) {
    setSelected(sequence);
    setPaused(events);
    setFilters(empty);
    jump();
  }
  const filtersActive = Object.values(filters).some(Boolean);
  const truncated = events.length > 0 && events[0].sequence > 1;
  return (
    <section className="ui-panel room-timeline" aria-label="Evidence timeline">
      <div className="room-line">
        <h2>Evidence timeline</h2>
        <div className="ui-page-actions">
          <Button variant="secondary" onClick={() => paused ? follow() : setPaused(events)}>
            {paused ? "Follow live" : "Pause follow"}
          </Button>
          {(filtersActive || chain) && <Button variant="quiet" onClick={() => {
            setFilters(empty);
            setSelected(undefined);
            jump();
          }}>Clear filters</Button>}
        </div>
      </div>
      <p>{paused ? "View paused. The virtual clock is independent." : "Following live · newest first"}
        {chain && " · Chain for #" + selected + " · earliest first"}
      </p>
      <FiltersPanel view={view} events={events} filters={filters} change={next => {
        setFilters(next);
        jump();
      }} />
      {truncated && <p>Recent events only. History before #{events[0].sequence} is outside this window.</p>}
      {chain && chain.missing && <Feedback tone="pending">Part of this chain is missing. Earlier causes are unknown.</Feedback>}
      <div className="room-line">
        <span>{matching.length} matching events{page.length > 0 && " · Showing " + (offset + 1) + "–" + (offset + page.length)}</span>
        {matching.length > windowSize && <div className="ui-page-actions">
          <Button disabled={!offset} variant="quiet" onClick={() => jump(offset - windowSize)}>Previous events</Button>
          <Button disabled={offset + page.length >= matching.length} variant="quiet" onClick={() => {
            setPaused(events);
            jump(offset + windowSize);
          }}>Next events</Button>
        </div>}
      </div>
      {page.length > 0 ? (
        <ol ref={list} className="ui-activity-list" aria-label="Room events" tabIndex={0}
          onScroll={event => { if (!paused && event.currentTarget.scrollTop > 0) setPaused(events); }}>
          {page.map(event => <ActivityRow key={event.sequence}
            title={"#" + event.sequence + " · " + event.source + " · " + event.target + " · " + words(event.action)}
            timestamp={"PT" + (event.at_ms / 1000) + "S"} timeLabel={timestamp(event.at_ms)}
            status={{ tone: tone(event.outcome), label: words(event.outcome) }}>
            <p>
              {event.reason && words(event.reason) + " · "}
              {event.parent != null && "Parent #" + event.parent + " · "}
              {event.request != null && "Request " + event.request + " · "}
              {event.revision != null ? "Revision " + event.revision : "Revision unknown"}
            </p>
            {!chain && <Button variant="quiet" aria-label={"Follow chain for event " + event.sequence}
              onClick={() => focus(event.sequence)}>Follow chain</Button>}
          </ActivityRow>)}
        </ol>
      ) : <p>{filtersActive ? "No events match these filters." : "Waiting for evidence."}</p>}
    </section>
  );
}
