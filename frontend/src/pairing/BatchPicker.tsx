// SPDX-License-Identifier: AGPL-3.0-only
import { useEffect, useState, type ComponentProps } from "react";
import { makeTransport } from "../api";
import { Button, CardDesignPreview, CheckboxField, Feedback, Loading, TextField } from "../ui";

export type Card = {
  id: number;
  paired: boolean;
  target: { title: string; kind: "film" | "series" };
  current_design: {
    revision: number;
    design: ComponentProps<typeof CardDesignPreview>["design"];
    has_artwork: boolean;
    printed: boolean;
  };
};

const pageSize = 10;
const maxBatch = 100;

export function BatchPicker({ request, batch, change }: {
  request: typeof fetch;
  batch: Card[];
  change: (cards: Card[]) => void;
}) {
  const [query, setQuery] = useState({ q: "", offset: 0 });
  const [result, setResult] = useState<Card[] | "error">();

  function search(next: typeof query) {
    setResult(undefined);
    setQuery(next);
  }

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    const params = new URLSearchParams({
      q: query.q.trim(), offset: String(query.offset), limit: String(pageSize + 1),
    });
    makeTransport(request)<Card[]>(`cards?${params}`, { signal })
      .then((items) => { if (!signal.aborted) setResult(items); })
      .catch(() => { if (!signal.aborted) setResult("error"); });
    return () => controller.abort();
  }, [request, query]);

  const remove = (id: number) => change(batch.filter((card) => card.id !== id));
  return <>
    <TextField type="search" maxLength={200} label="Search cards" value={query.q}
      onChange={({ target }) => search({ q: target.value, offset: 0 })} />
    {!result ? <Loading label="Loading cards" /> : result === "error" ? <>
      <Feedback tone="error">Could not load cards.</Feedback>
      <Button variant="secondary" onClick={() => search({ ...query })}>Retry</Button>
    </> : !result.length ? <Feedback>{query.q || query.offset
      ? "No matching cards." : "Create cards in the library before pairing."}</Feedback> :
      <div className="grid gap-1 wrap-anywhere">
        {result.slice(0, pageSize).map((card) => {
          const selected = batch.some((item) => item.id === card.id);
          return <CheckboxField key={card.id} checked={selected} disabled={!selected && batch.length >= maxBatch}
            label={`${card.target.title} · #${card.id} · ${card.paired ? "Paired" : "Needs pairing"} · ${card.current_design.printed ? "Printed" : "Not printed"}`}
            onChange={() => selected ? remove(card.id) : change([...batch, card])} />;
        })}
      </div>}
    <div className="ui-page-actions">
      {query.offset > 0 && <Button variant="secondary" onClick={() => search({ ...query, offset: query.offset - pageSize })}>
        Previous cards
      </Button>}
      {Array.isArray(result) && result.length > pageSize && <Button variant="secondary"
        onClick={() => search({ ...query, offset: query.offset + pageSize })}>Next cards</Button>}
    </div>
    <h2 aria-live="polite">Pairing order · {batch.length} of {maxBatch}</h2>
    {!batch.length ? <p>Select cards in the order you want to pair them.</p> :
      <ol className="grid gap-1 max-h-64 overflow-auto" aria-label="Pairing order">
        {batch.map((card, index) => <li key={card.id} className="flex items-center justify-between gap-2">
          <span className="wrap-anywhere">{index + 1}. {card.target.title} · #{card.id}</span>
          <Button variant="quiet" aria-label={`Remove ${card.target.title} #${card.id}`}
            onClick={() => remove(card.id)}>Remove</Button>
        </li>)}
      </ol>}
  </>;
}
