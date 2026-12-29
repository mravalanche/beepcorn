// SPDX-License-Identifier: AGPL-3.0-only
import { useEffect, useState } from "react";
import { makeTransport } from "../api";
import { Button, Feedback, Loading, SelectField, TextField, type SheetItem } from "../ui";

export type Item = Omit<SheetItem, "artwork"> & { has_artwork: boolean; printed: boolean };
export type Reference = { card_id: number; revision: number };
type Card = {
  id: number;
  target: Pick<Item, "title" | "kind">;
  current_design: Pick<Item, "design" | "has_artwork" | "printed"> & { revision: number };
};

const pageSize = 25;

function RevisionChoice({ request, card, disabled, add }: {
  request: typeof fetch;
  card: Card;
  disabled: boolean;
  add: (cards: Card[]) => void;
}) {
  const [history, setHistory] = useState<Card["current_design"][] | "error">([]);
  const [selected, setSelected] = useState(card.current_design.revision);
  const previous = card.current_design.revision > 1;
  useEffect(() => {
    if (!previous) return;
    const controller = new AbortController();
    const { signal } = controller;
    makeTransport(request)<Card["current_design"][]>(`cards/${card.id}/design-revisions`, { signal })
      .then((revisions) => {
        if (!signal.aborted) setHistory(revisions.filter((item) => item.revision < card.current_design.revision).reverse());
      }).catch(() => {
        if (!signal.aborted) setHistory("error");
      });
    return () => controller.abort();
  }, [card, previous, request]);

  const choices = [card.current_design, ...(history === "error" ? [] : history)];
  const revision = choices.find((item) => item.revision === selected);
  return <>
    {previous && <SelectField label="Design revision" value={selected}
      onChange={({ target }) => setSelected(Number(target.value))}>
      {choices.map((item, index) => <option key={item.revision} value={item.revision}>
        {index === 0 && "Current · "}Revision {item.revision} · {item.design.template} · {item.printed ? "Printed" : "Not printed"}
      </option>)}
    </SelectField>}
    {history === "error" && <Feedback tone="error">Could not load older designs. You can still add the current revision.</Feedback>}
    <Button disabled={disabled || !revision} onClick={() => revision && add([{ ...card, current_design: revision }])}>
      Add card
    </Button>
  </>;
}

export function CardPicker({ request, remaining, onAdd }: {
  request: typeof fetch;
  remaining: number;
  onAdd: (references: Reference[], items: Item[]) => void;
}) {
  const [query, setQuery] = useState({ search: "", offset: 0 });
  const [result, setResult] = useState<Card[] | "error">();
  const [index, setIndex] = useState(0);

  function search(next: typeof query) {
    setIndex(0);
    setResult(undefined);
    setQuery(next);
  }

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    const params = new URLSearchParams({
      q: query.search.trim(), offset: String(query.offset), limit: String(pageSize + 1),
    });
    makeTransport(request)<Card[]>(`cards?${params}`, { signal }).then((cards) => {
      if (!signal.aborted) setResult(cards);
    }).catch(() => {
      if (!signal.aborted) setResult("error");
    });
    return () => controller.abort();
  }, [query, request]);

  function add(cards: Card[]) {
    onAdd(cards.map(({ id, current_design }) => ({ card_id: id, revision: current_design.revision })),
      cards.map(({ target, current_design }) => ({
        title: target.title, kind: target.kind, design: current_design.design,
        has_artwork: current_design.has_artwork, printed: current_design.printed,
      })));
  }

  const page = Array.isArray(result) ? result.slice(0, pageSize) : [];
  return <>
    <div className="grid gap-3 md:grid-cols-2">
      <TextField type="search" label="Search cards" value={query.search} maxLength={200}
        onChange={(event) => search({ search: event.target.value, offset: 0 })} />
      {!result ? <Loading label="Finding cards" /> : result === "error" ? <div className="ui-page-actions">
        <Feedback tone="error">Could not load cards.</Feedback>
        <Button variant="secondary" onClick={() => search({ ...query })}>Retry</Button>
      </div> : !page.length ? <Feedback>{query.search ? "No matching cards." : "No cards here. Create cards in the library."}</Feedback>
        : <SelectField label="Card to add" value={index} onChange={({ target }) => setIndex(Number(target.value))}>
          {page.map(({ id, target, current_design }, position) =>
            <option key={id} value={position}>{target.title} · {target.kind} · #{id} · revision {current_design.revision}</option>)}
        </SelectField>}
    </div>
    <div className="ui-page-actions">
      {page[index] && <RevisionChoice key={page[index].id} request={request} card={page[index]}
        disabled={!remaining} add={add} />}
      {page.length > 1 && <Button variant="secondary" disabled={page.length > remaining}
        onClick={() => add(page)}>Add all {page.length} current designs</Button>}
      {query.offset > 0 && <Button variant="quiet"
        onClick={() => search({ ...query, offset: query.offset - pageSize })}>Previous cards</Button>}
      {Array.isArray(result) && result.length > pageSize && <Button variant="quiet"
        onClick={() => search({ ...query, offset: query.offset + pageSize })}>Next cards</Button>}
      {!remaining && <span>Queue full (100 cards).</span>}
    </div>
  </>;
}
