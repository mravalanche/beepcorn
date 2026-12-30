// SPDX-License-Identifier: AGPL-3.0-only
import { PlayDialog } from "../playback/PlayDialog";
import { useEffect, useState } from "react";
import { makeTransport } from "../api";
import { Button, CollectionPage, Feedback, Loading, MediaCard, MediaGrid, SearchFilters, SelectField, StatusLabel, TextField } from "../ui";

const pageSize = 25;
const defaultQuery = { title: "", kind: "", printed: "", paired: "", offset: 0 };

type Card = {
  id: number;
  paired: boolean;
  target: { title: string; kind: "film" | "series" };
  current_design: { revision: number; printed: boolean; has_artwork?: boolean };
};

type Results = { cards: Card[]; next: boolean };

export function CardsPage({ request = fetch }: { request?: typeof fetch }) {
  const [query, setQuery] = useState(defaultQuery);
  const [playing, setPlaying] = useState<Card>();
  const [results, setResults] = useState<Results>();
  const [failed, setFailed] = useState(false);
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    const params = new URLSearchParams({ offset: String(query.offset), limit: String(pageSize + 1) });
    if (query.title.trim()) params.set("q", query.title.trim());
    if (query.kind) params.set("kind", query.kind);
    if (query.printed) params.set("printed", query.printed);
    if (query.paired) params.set("paired", query.paired);
    makeTransport(request)<Card[]>(`cards?${params}`, { signal }).then((cards) => {
      if (!signal.aborted) {
        setResults({ cards: cards.slice(0, pageSize), next: cards.length > pageSize });
      }
    }).catch(() => {
      if (!signal.aborted) setFailed(true);
    });
    return () => controller.abort();
  }, [query, request, retry]);

  function update(next: typeof defaultQuery) {
    setResults(undefined);
    setFailed(false);
    setQuery(next);
  }

  const filtered = Boolean(query.title.trim() || query.kind || query.printed || query.paired);
  return (
    <CollectionPage
      title="Cards"
      actions={<>
        <a className="ui-button" data-variant="secondary" href="/pair">Pair cards</a>
        <a className="ui-button" href="/library">Browse library</a>
      </>}
      filters={
        <SearchFilters
          activeFilters={[query.kind, query.printed, query.paired].filter(Boolean).length}
          label="Card filters"
          search={<TextField type="search" label="Search cards" maxLength={200} value={query.title}
            onChange={(event) => update({ ...query, title: event.target.value, offset: 0 })} />}
          filters={<>
            <SelectField label="Media type" value={query.kind}
              onChange={(event) => update({ ...query, kind: event.target.value, offset: 0 })}>
              <option value="">All types</option>
              <option value="film">Films</option>
              <option value="series">Series</option>
            </SelectField>
            <SelectField label="Print status" value={query.printed}
              onChange={(event) => update({ ...query, printed: event.target.value, offset: 0 })}>
              <option value="">All states</option>
              <option value="true">Printed</option>
              <option value="false">Not printed</option>
            </SelectField>
            <SelectField label="Pairing status" value={query.paired}
              onChange={(event) => update({ ...query, paired: event.target.value, offset: 0 })}>
              <option value="">All states</option>
              <option value="true">Paired</option>
              <option value="false">Needs pairing</option>
            </SelectField>
            {filtered && <Button variant="secondary" onClick={() => update(defaultQuery)}>Clear filters</Button>}
          </>}
        />
      }
    >
      {failed ? <>
        <Feedback tone="error">Could not load cards.</Feedback>
        <div><Button variant="secondary" onClick={() => { setFailed(false); setRetry((value) => value + 1); }}>Retry</Button></div>
      </> : !results ? <Loading label="Loading cards" /> : <>
        {results.cards.length ? (
          <MediaGrid>
            {results.cards.map((card) => (
              <MediaCard key={card.id} title={card.target.title} href={`/cards/${card.id}/design`}
                poster={card.current_design.has_artwork ? {
                  src: `/api/v1/cards/${card.id}/design-revisions/${card.current_design.revision}/artwork`,
                } : undefined}
                status={card.current_design.printed ? { label: "Printed", tone: "ready" } : { label: "Not printed", tone: "pending" }}
                details={<>
                  <StatusLabel tone={card.paired ? "ready" : "pending"}>{card.paired ? "Paired" : "Needs pairing"}</StatusLabel>
                  <span>{card.target.kind === "film" ? "Film" : "Series"}</span>
                  <Button variant="secondary" aria-label={`Play on… ${card.target.title}`} onClick={() => setPlaying(card)}>Play on…</Button>
                </>} />
            ))}
          </MediaGrid>
        ) : (
          <Feedback>{filtered ? "No cards match these filters."
            : query.offset ? "There are no cards on this page." : "No cards yet. Browse the library to create your first cards."}</Feedback>
        )}
        {(query.offset > 0 || results.next) && (
          <nav aria-label="Card pages" className="ui-page-actions">
            <Button variant="secondary" disabled={!query.offset}
              onClick={() => update({ ...query, offset: query.offset - pageSize })}>Previous page</Button>
            <Button variant="secondary" disabled={!results.next}
              onClick={() => update({ ...query, offset: query.offset + pageSize })}>Next page</Button>
          </nav>
        )}
      </>}
      {playing && <PlayDialog card={playing} request={request} onClose={() => setPlaying(undefined)} />}
    </CollectionPage>
  );
}
