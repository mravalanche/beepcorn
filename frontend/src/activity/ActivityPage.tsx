// SPDX-License-Identifier: AGPL-3.0-only
import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import {
  ActivityList,
  ActivityRow,
  Button,
  Feedback,
  Loading,
  Page,
  SelectField,
  StatusLabel,
  TextField,
  type StatusTone,
} from "../ui";
import {
  activityApi,
  activityKinds,
  activityOutcomes,
  maximumRetention,
  type ActivityApi,
  type ActivityEntry,
  type ActivityFilters,
  type ActivityReader,
} from "./activityApi";

const maximumVisible = 100;
const initialFilters: ActivityFilters = { kind: "", outcome: "", reader_id: "" };
const outcomeTones: Record<ActivityEntry["outcome"], StatusTone> = {
  pending: "pending",
  success: "ready",
  failure: "error",
  ignored: "neutral",
};
const streamStatuses = {
  connecting: { label: "Connecting", tone: "pending" },
  connected: { label: "Live", tone: "ready" },
  reconnecting: { label: "Reconnecting", tone: "pending" },
  disconnected: { label: "Live connection unavailable", tone: "error" },
} as const;
const dateFormat = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });

function words(value: string | null | undefined): string | undefined {
  if (typeof value !== "string" || !value) return undefined;
  const label = value.replaceAll("_", " ");
  return label[0].toUpperCase() + label.slice(1);
}

function ActivityRecord({ entry, readers }: { entry: ActivityEntry; readers: ActivityReader[] }) {
  const timestamp = new Date(entry.occurred_at_ms);
  const reader = readers.find(({ id }) => id === entry.reader_id);
  const episode = entry.details?.episode;
  const season = entry.details?.season;
  const parts = [
    words(entry.details?.operation),
    words(entry.details?.reason),
    words(entry.details?.integration),
    reader?.name ?? (entry.reader_id ? `Reader ${entry.reader_id}` : undefined),
    entry.card_id ? `Card ${entry.card_id}` : undefined,
    episode ? (season == null ? `Episode ${episode}` : `Season ${season}, episode ${episode}`) : undefined,
    entry.request_id ? `Request ${entry.request_id}` : undefined,
  ].filter(Boolean);
  return (
    <ActivityRow
      title={activityKinds[entry.kind]}
      timestamp={timestamp.toISOString()}
      timeLabel={dateFormat.format(timestamp)}
      status={{ label: activityOutcomes[entry.outcome], tone: outcomeTones[entry.outcome] }}
    >
      {parts.length > 0 && <p className="wrap-anywhere text-muted">{parts.join(" · ")}</p>}
    </ActivityRow>
  );
}

function mergeEntries(first: ActivityEntry[], second: ActivityEntry[]) {
  const entries = new Map(first.map((entry) => [entry.id, entry]));
  for (const entry of second) entries.set(entry.id, entry);
  return [...entries.values()].sort((left, right) => right.id - left.id).slice(0, maximumVisible);
}

function ActivityHistory({ api, filters, readers }: {
  api: ActivityApi;
  filters: ActivityFilters;
  readers: ActivityReader[];
}) {
  const [phase, setPhase] = useState<"loading" | "ready" | "error">("loading");
  const [stream, setStream] = useState<keyof typeof streamStatuses>("connecting");
  const [entries, setEntries] = useState<ActivityEntry[]>([]);
  const [nextId, setNextId] = useState<number | null>(null);
  const [loadingOlder, setLoadingOlder] = useState(false);
  const [olderError, setOlderError] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const lifetime = useRef<AbortController | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    lifetime.current = controller;
    let closeStream: (() => void) | undefined;
    setPhase("loading");
    setStream("connecting");
    setLoadingOlder(false);
    setOlderError(false);

    async function load() {
      try {
        const page = await api.getHistory(filters, null, controller.signal);
        if (controller.signal.aborted) return;
        const visible = mergeEntries([], page.entries);
        setEntries(visible);
        setNextId(page.next_before_id);
        setPhase("ready");
        let cursor = visible[0]?.id ?? 0;
        try {
          closeStream = api.openStream(filters, cursor, {
            connected() {
              if (!controller.signal.aborted) setStream("connected");
            },
            interrupted(closed) {
              if (!controller.signal.aborted) setStream(closed ? "disconnected" : "reconnecting");
            },
            received(entry) {
              if (controller.signal.aborted || entry.id <= cursor) return;
              cursor = entry.id;
              setEntries((current) => mergeEntries([entry], current));
            },
          });
        } catch {
          setStream("disconnected");
        }
      } catch {
        if (!controller.signal.aborted) setPhase("error");
      }
    }

    void load();
    return () => {
      controller.abort();
      closeStream?.();
    };
  }, [api, filters, attempt]);

  async function loadOlder() {
    const signal = lifetime.current?.signal;
    if (!signal || signal.aborted || loadingOlder || nextId === null) return;
    setLoadingOlder(true);
    setOlderError(false);
    try {
      const page = await api.getHistory(filters, nextId, signal);
      if (signal.aborted) return;
      setEntries((current) => mergeEntries(current, page.entries));
      setNextId(page.next_before_id);
    } catch {
      if (!signal.aborted) setOlderError(true);
    } finally {
      if (!signal.aborted) setLoadingOlder(false);
    }
  }

  if (phase === "loading") return <Loading label="Loading activity" />;
  if (phase === "error") {
    return (
      <div className="grid gap-3">
        <Feedback tone="error">Unable to load activity.</Feedback>
        <div><Button variant="secondary" onClick={() => setAttempt((count) => count + 1)}>Retry history</Button></div>
      </div>
    );
  }

  const filtered = Boolean(filters.kind || filters.outcome || filters.reader_id);
  const status = streamStatuses[stream];
  return (
    <div className="grid gap-4">
      <div className="flex flex-wrap items-center gap-3">
        <span role="status"><StatusLabel tone={status.tone}>{status.label}</StatusLabel></span>
        {stream === "disconnected" && (
          <Button variant="secondary" onClick={() => setAttempt((count) => count + 1)}>Reconnect</Button>
        )}
      </div>
      {entries.length > 0 ? (
        <ActivityList>
          {entries.map((entry) => <ActivityRecord key={entry.id} entry={entry} readers={readers} />)}
        </ActivityList>
      ) : (
        <Feedback>{filtered ? "No activity matches these filters." : "No activity yet."}</Feedback>
      )}
      {olderError && <Feedback tone="error">Unable to load older activity.</Feedback>}
      {nextId !== null && (
        entries.length >= maximumVisible ? (
          <p className="text-muted">Showing up to {maximumVisible} events. Narrow the filters to find specific activity.</p>
        ) : (
          <div>
            <Button variant="secondary" disabled={loadingOlder} onClick={() => void loadOlder()}>
              {loadingOlder ? "Loading older activity" : "Load older activity"}
            </Button>
          </div>
        )
      )}
    </div>
  );
}

function RetentionControl({ api, onSaved }: { api: ActivityApi; onSaved: () => void }) {
  const heading = useId();
  const lifetime = useRef<AbortController | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [saved, setSaved] = useState<number | null>(null);
  const [days, setDays] = useState("");
  const [loadError, setLoadError] = useState(false);
  const [saving, setSaving] = useState(false);
  const [feedback, setFeedback] = useState<{ label: string; tone: StatusTone } | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    lifetime.current = controller;
    setLoadError(false);
    setSaved(null);
    void api.getRetention(controller.signal).then((value) => {
      if (controller.signal.aborted) return;
      setSaved(value);
      setDays(String(value));
    }).catch(() => {
      if (!controller.signal.aborted) setLoadError(true);
    });
    return () => controller.abort();
  }, [api, attempt]);

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const next = Number(days);
    const signal = lifetime.current?.signal;
    if (!signal || signal.aborted || saving || next === saved) return;
    if (!Number.isInteger(next) || next < 1 || next > maximumRetention) {
      setFeedback({ label: `Enter a whole number from 1 to ${maximumRetention}.`, tone: "error" });
      return;
    }
    setSaving(true);
    setFeedback(null);
    try {
      const value = await api.saveRetention(next, signal);
      if (signal.aborted) return;
      setSaved(value);
      setDays(String(value));
      setFeedback({ label: "Retention saved.", tone: "ready" });
      onSaved();
    } catch {
      if (!signal.aborted) setFeedback({ label: "Unable to save retention.", tone: "error" });
    } finally {
      if (!signal.aborted) setSaving(false);
    }
  }

  return (
    <aside aria-labelledby={heading} className="ui-panel">
      <h2 id={heading}>Activity retention</h2>
      {loadError ? (
        <div className="grid gap-3">
          <Feedback tone="error">Unable to load retention.</Feedback>
          <div><Button variant="secondary" onClick={() => setAttempt((count) => count + 1)}>Retry retention</Button></div>
        </div>
      ) : saved === null ? (
        <Loading label="Loading retention" />
      ) : (
        <form className="grid gap-3" onSubmit={(event) => void save(event)}>
          <TextField
            label="Keep activity for (days)"
            hint="Saving a shorter period removes older activity."
            type="number"
            min={1}
            max={maximumRetention}
            required
            value={days}
            disabled={saving}
            onChange={(event) => {
              setDays(event.target.value);
              setFeedback(null);
            }}
          />
          <div>
            <Button type="submit" disabled={saving || Number(days) === saved}>
              {saving ? "Saving" : "Save retention"}
            </Button>
          </div>
          {feedback && <Feedback tone={feedback.tone}>{feedback.label}</Feedback>}
        </form>
      )}
    </aside>
  );
}

export function ActivityPage({ api = activityApi }: { api?: ActivityApi }) {
  const [filters, setFilters] = useState(initialFilters);
  const [readers, setReaders] = useState<ActivityReader[]>([]);
  const [refresh, setRefresh] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    void api.getReaders(controller.signal).then((items) => {
      if (!controller.signal.aborted) setReaders(items);
    }).catch(() => {
      if (!controller.signal.aborted) setReaders([]);
    });
    return () => controller.abort();
  }, [api]);

  return (
    <Page title="Activity">
      <div className="grid items-start gap-6 lg:grid-cols-3">
        <section aria-label="Activity history" className="grid min-w-0 gap-4 lg:col-span-2">
          <div className="grid gap-3 sm:grid-cols-3" role="group" aria-label="Activity filters">
            <SelectField
              label="Event type"
              value={filters.kind}
              onChange={(event) => setFilters({ ...filters, kind: event.target.value as ActivityFilters["kind"] })}
            >
              <option value="">All events</option>
              {Object.entries(activityKinds).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </SelectField>
            <SelectField
              label="Outcome"
              value={filters.outcome}
              onChange={(event) => setFilters({ ...filters, outcome: event.target.value as ActivityFilters["outcome"] })}
            >
              <option value="">All outcomes</option>
              {Object.entries(activityOutcomes).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </SelectField>
            <SelectField
              label="Reader"
              value={filters.reader_id}
              onChange={(event) => setFilters({ ...filters, reader_id: event.target.value })}
            >
              <option value="">All readers</option>
              {readers.map(({ id, name }) => <option key={id} value={id}>{name}</option>)}
            </SelectField>
          </div>
          <ActivityHistory key={JSON.stringify([filters, refresh])} api={api} filters={filters} readers={readers} />
        </section>
        <RetentionControl api={api} onSaved={() => setRefresh((count) => count + 1)} />
      </div>
    </Page>
  );
}
