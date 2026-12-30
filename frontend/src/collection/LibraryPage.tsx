// SPDX-License-Identifier: AGPL-3.0-only
import { useEffect, useRef, useState } from "react";
import { makeTransport, write } from "../api";
import {
  Button, CheckboxField, CollectionPage, Feedback, Loading,
  MediaCard, MediaGrid, SearchFilters, SelectField, TextField,
} from "../ui";

type MediaType = "film" | "series";
type CatalogueItem = {
  server_id: string;
  rating_key: string;
  title: string;
  kind: MediaType;
  year: number | null;
  missing: boolean;
};
type CataloguePage = { items: CatalogueItem[]; next_offset: number | null };
type Filters = { search: string; kind: MediaType | ""; includeMissing: boolean };
type CatalogueResult = { key: string; page?: CataloguePage; failed?: boolean };
type Notice = { tone: "ready" | "error"; text: string; cardsLink?: true };
type Operation = "refresh" | "create";

const pageSize = 40;
const maximumSelection = 100;
const emptyFilters: Filters = { search: "", kind: "", includeMissing: false };

function mediaKey(item: CatalogueItem): string {
  return JSON.stringify([item.server_id, item.rating_key]);
}

function cataloguePath(filters: Filters, offset: number): string {
  const query = new URLSearchParams({ offset: String(offset), limit: String(pageSize) });
  if (filters.search.trim()) query.set("q", filters.search.trim());
  if (filters.kind) query.set("kind", filters.kind);
  if (filters.includeMissing) query.set("include_missing", "true");
  return `catalogue?${query}`;
}

export function LibraryPage({ request = fetch }: { request?: typeof fetch }) {
  const [filters, setFilters] = useState(emptyFilters);
  const [offset, setOffset] = useState(0);
  const [generation, setGeneration] = useState(0);
  const [result, setResult] = useState<CatalogueResult>();
  const [selection, setSelection] = useState(() => new Map<string, CatalogueItem>());
  const [operation, setOperation] = useState<Operation>();
  const activeOperation = useRef(false);
  const [notice, setNotice] = useState<Notice>();
  const path = cataloguePath(filters, offset);
  const page = result?.key === path ? result.page : undefined;
  const failed = result?.key === path && result.failed;
  const filtered = Boolean(filters.search.trim() || filters.kind || filters.includeMissing);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    const send = makeTransport(request);
    send<CataloguePage>(path, { signal }).then((page) => {
      if (signal.aborted) return;
      setResult({ key: path, page });
      const unavailable = page.items.filter((item) => item.missing).map(mediaKey);
      if (unavailable.length) {
        setSelection((current) => {
          if (!unavailable.some((key) => current.has(key))) return current;
          const next = new Map(current);
          unavailable.forEach((key) => next.delete(key));
          return next;
        });
      }
    }).catch(() => {
      if (!signal.aborted) setResult({ key: path, failed: true });
    });
    return () => controller.abort();
  }, [generation, path, request]);

  function changeFilters(next: Filters) {
    setFilters(next);
    setOffset(0);
  }

  function select(item: CatalogueItem, checked: boolean) {
    const key = mediaKey(item);
    setSelection((current) => {
      const next = new Map(current);
      if (!checked) {
        next.delete(key);
      } else if (!item.missing && next.size < maximumSelection) {
        next.set(key, item);
      }
      return next;
    });
  }

  function retry() {
    setResult(undefined);
    setGeneration((current) => current + 1);
  }

  async function run(kind: Operation) {
    if (activeOperation.current || (kind === "create" && !selection.size)) return;
    activeOperation.current = true;
    setOperation(kind);
    setNotice(undefined);
    const send = makeTransport(request);
    try {
      if (kind === "refresh") {
        await send("catalogue/sync", write("POST"));
        // A new snapshot can change availability, including titles on other pages.
        setSelection(new Map());
        setResult(undefined);
        setOffset(0);
        setGeneration((current) => current + 1);
        setNotice({
          tone: "ready", text: selection.size ? "Library refreshed. Select titles again." : "Library refreshed.",
        });
      } else {
        const cards = Array.from(selection.values(), (item) => ({
          target: {
            kind: item.kind, server_id: item.server_id, media_key: item.rating_key,
            title: item.title,
          },
        }));
        await send("cards/batch", write("POST", { cards }));
        setSelection(new Map());
        setNotice({
          tone: "ready", text: cards.length === 1 ? "Created 1 card." : `Created ${cards.length} cards.`, cardsLink: true,
        });
      }
    } catch {
      setNotice({
        tone: "error",
        text: kind === "refresh" ? "Could not refresh Plex. You can still browse the cached library."
          : "Could not confirm card creation. Check Cards before retrying.",
      });
    } finally {
      activeOperation.current = false;
      setOperation(undefined);
    }
  }

  return (
    <CollectionPage
      title="Library"
      description="Browse the titles saved from Plex."
      actions={<>
        <Button variant="secondary" disabled={Boolean(operation)} onClick={() => void run("refresh")}>
          {operation === "refresh" ? "Refreshing library…" : "Refresh library"}
        </Button>
        <a className="ui-button" data-variant="quiet" href="/settings">Plex settings</a>
      </>}
      filters={<SearchFilters
        activeFilters={[filters.kind, filters.includeMissing].filter(Boolean).length}
        label="Library filters"
        search={<TextField
          type="search" label="Search library" maxLength={200} value={filters.search}
          onChange={(event) => changeFilters({ ...filters, search: event.target.value })}
        />}
        filters={<>
          <SelectField label="Media type" value={filters.kind}
            onChange={(event) => {
              const kind = event.target.value;
              changeFilters({ ...filters, kind: kind === "film" || kind === "series" ? kind : "" });
            }}>
            <option value="">All media</option>
            <option value="film">Films</option>
            <option value="series">Series</option>
          </SelectField>
          <CheckboxField label="Show unavailable" checked={filters.includeMissing}
            onChange={(event) => changeFilters({ ...filters, includeMissing: event.target.checked })} />
          {filtered && <Button variant="secondary" onClick={() => changeFilters(emptyFilters)}>Clear filters</Button>}
        </>}
      />}
    >
      {notice && <Feedback tone={notice.tone}>{notice.text} {notice.cardsLink && <a href="/">View Cards</a>}</Feedback>}
      {selection.size > 0 && (
        <div className="ui-page-actions">
          <span role="status">{selection.size} of {maximumSelection} selected</span>
          <Button disabled={Boolean(operation)} onClick={() => void run("create")}>
            {operation === "create" ? "Creating cards…" : "Create cards"}
          </Button>
          <Button variant="quiet" disabled={Boolean(operation)} onClick={() => setSelection(new Map())}>
            Clear selection
          </Button>
        </div>
      )}
      {failed ? (
        <Feedback tone="error">
          Could not load the library. <Button variant="secondary" onClick={retry}>Retry</Button>
        </Feedback>
      ) : !page ? <Loading label="Loading library" /> : page.items.length === 0 ? (
        <Feedback>
          {filtered ? "No titles match these filters." : offset > 0 ? "No more titles on this page."
            : <>Your library cache is empty. Choose libraries in <a href="/settings">Plex settings</a> and refresh.</>}
        </Feedback>
      ) : (
        <MediaGrid>
          {page.items.map((item) => {
            const key = mediaKey(item);
            const checked = selection.has(key);
            return <MediaCard key={key} title={item.title}
              status={item.missing ? { label: "Unavailable", tone: "pending" } : undefined}
              details={<>
                <span>{item.kind === "film" ? "Film" : "Series"}{item.year ? ` · ${item.year}` : ""}</span>
                {(!item.missing || checked) && (
                  <CheckboxField label="Select for a card" aria-label={`Select ${item.title}`}
                    checked={checked} disabled={Boolean(operation) || (!checked && selection.size === maximumSelection)}
                    onChange={(event) => select(item, event.target.checked)} />
                )}
              </>}
            />;
          })}
        </MediaGrid>
      )}
      {page && (offset > 0 || page.next_offset !== null) && (
        <nav className="ui-page-actions" aria-label="Library pages">
          <Button variant="secondary" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - pageSize))}>
            Previous page
          </Button>
          <Button variant="secondary" disabled={page.next_offset === null} onClick={() => {
            if (page.next_offset !== null) setOffset(page.next_offset);
          }}>
            Next page
          </Button>
        </nav>
      )}
    </CollectionPage>
  );
}
