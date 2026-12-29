// SPDX-License-Identifier: AGPL-3.0-only
import { useEffect, useState } from "react";
import { ApiRequestError, apiResponse, makeTransport, write } from "../api";
import {
  Button, Feedback, Loading, Page, PrintWorkspace, SheetPreview, StatusLabel, type SheetLayout,
} from "../ui";
import { CardPicker, type Item, type Reference } from "./CardPicker";
import { SheetSettings, type Sheet, type Unit } from "./SheetSettings";

type Queue = { cards: Reference[]; items: Item[]; sheet: Sheet; unit: Unit };
type Job = { cards: Reference[]; sheet: Sheet };

function useLayout(request: typeof fetch, { cards, sheet }: Job) {
  const [preview, setPreview] = useState<Job & { result: SheetLayout | string }>();
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    if (!cards.length) return;
    const controller = new AbortController();
    const { signal } = controller;
    const timer = setTimeout(() => {
      makeTransport(request)<SheetLayout>("print/preview", {
        ...write("POST", { cards, sheet }), signal,
      }).then((result) => {
        if (!signal.aborted) setPreview({ cards, sheet, result });
      }).catch((error) => {
        if (!signal.aborted) setPreview({ cards, sheet, result: error instanceof ApiRequestError && error.status === 422
          ? "Check the dimensions, margins and shifts. Each insert must fit inside the paper."
          : "Could not preview this queue. Check the cards and try again." });
      });
    }, 150);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [cards, sheet, request, attempt]);
  const layout = preview?.cards === cards && preview.sheet === sheet ? preview.result : undefined;
  return { layout, retry: () => { setPreview(undefined); setAttempt(attempt + 1); } };
}

function Preview({ layout, queue }: { layout: SheetLayout; queue: Queue }) {
  const [page, setPage] = useState(0);
  const pages = Math.ceil(queue.cards.length / layout.count);
  const current = Math.min(page, pages - 1);
  const start = current * layout.count;
  const items = queue.items.slice(start, start + layout.count).map((item, index) => {
    const { card_id, revision } = queue.cards[start + index];
    return { ...item, artwork: item.has_artwork
      ? `/api/v1/cards/${card_id}/design-revisions/${revision}/artwork` : undefined };
  });
  const dimensions = queue.unit === "in"
    ? `${Number((layout.width_mm / 25.4).toFixed(6))} × ${Number((layout.height_mm / 25.4).toFixed(6))} in`
    : `${layout.width_mm} × ${layout.height_mm} mm`;
  const label = `Sheet ${current + 1} of ${pages}`;
  return <>
    <p role="status">{layout.count} per sheet · {dimensions}
      {layout.rotated && " · Cards rotated"}</p>
    <div className="ui-page-actions">
      {pages > 1 && <Button variant="secondary" disabled={!current}
        onClick={() => setPage(current - 1)}>Previous sheet</Button>}
      <span>{label}</span>
      {pages > 1 && <Button variant="secondary" disabled={current === pages - 1}
        onClick={() => setPage(current + 1)}>Next sheet</Button>}
    </div>
    <SheetPreview items={items} layout={layout} label={label} />
    <small>Check the PDF for final colours and title wrapping. Print single-sided at actual size (100%).</small>
  </>;
}

async function download(request: typeof fetch, calibration: boolean, job: Job) {
  const response = await apiResponse(request, calibration ? "print/calibration" : "print/pdf",
    write("POST", calibration ? job.sheet : job));
  if (response.headers.get("content-type") !== "application/pdf") throw new Error("Expected a PDF");
  const link = document.createElement("a");
  link.href = URL.createObjectURL(await response.blob());
  link.download = calibration ? "beepcorn-calibration.pdf" : "beepcorn-cards.pdf";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 60_000);
}

function Editor({ request, initial }: { request: typeof fetch; initial: Queue }) {
  const [queue, setQueue] = useState(initial);
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<{ message: string; error?: boolean }>();
  const [markVersion, setMarkVersion] = useState(0);
  const { cards, sheet, items, unit } = queue;
  const { layout, retry } = useLayout(request, { cards, sheet });

  function edit(changes: Partial<Queue>) {
    setQueue({ ...queue, ...changes });
    setDirty(true);
    setNotice(undefined);
  }

  async function run(action: () => Promise<void>, message: string, failure: string) {
    if (busy) return;
    setBusy(true);
    setNotice(undefined);
    try {
      await action();
      setNotice({ message });
    } catch (error) {
      const status = error instanceof ApiRequestError ? error.status : 0;
      setNotice({ error: true, message: status === 413 ? "Too much artwork. Try a smaller batch."
        : status === 429 ? "Another export is running. Try again shortly."
        : status === 404 ? "A queued revision is missing. Remove it and try again." : failure });
    } finally {
      setBusy(false);
    }
  }

  function save() {
    return run(async () => {
      const saved = await makeTransport(request)<Queue>("print/queue", write("PUT", { cards, sheet, unit }));
      setQueue(saved);
      setDirty(false);
    }, "Queue and settings saved.", "Could not save. Check the sheet settings and try again.");
  }

  function mark(selected: Reference[], printed: boolean) {
    return run(async () => {
      await apiResponse(request, "print/printed", write("POST", { cards: selected, printed }));
      setQueue({ ...queue, items: items.map((item, index) => selected.some((ref) =>
        ref.card_id === cards[index].card_id && ref.revision === cards[index].revision)
        ? { ...item, printed } : item) });
      setMarkVersion((version) => version + 1);
    }, "Print status updated.", "Could not update print status. Try again.");
  }

  const exportButton = <Button disabled={busy || !layout || typeof layout === "string"}
    onClick={() => run(() => download(request, false, { cards, sheet }),
      "PDF download started. Print status is unchanged.",
      "Could not download the PDF. Check your settings and try again.")}>Download PDF</Button>;

  return <PrintWorkspace title="Print" description="Add a card again for another copy. Each copy keeps the design revision you chose."
    actions={<>
      <Button variant="secondary" disabled={busy || !dirty} onClick={save}>Save queue and settings</Button>
      {exportButton}
    </>}
    queue={<section className="ui-panel" aria-label="Print queue">
      <div className="ui-page-actions">
        <h2>Print queue · {cards.length}</h2>
        {dirty && <StatusLabel tone="pending">Unsaved changes</StatusLabel>}
      </div>
      <fieldset disabled={busy} className="grid gap-3 min-w-0">
        <CardPicker key={markVersion} request={request} remaining={100 - cards.length}
          onAdd={(refs, added) => edit({ cards: [...cards, ...refs], items: [...items, ...added] })} />
        {cards.length > 0 && <>
          <ol aria-label="Queued revisions" className="grid gap-2 overflow-auto max-h-64">
            {items.map(({ title, printed }, index) => {
              const { card_id, revision } = cards[index];
              const name = `${title} · #${card_id} · revision ${revision}`;
              return <li key={index} className="flex flex-wrap items-center justify-between gap-2 border-b border-edge py-2">
                <span className="wrap-anywhere">{index + 1}. {name}</span>
                <div className="ui-page-actions">
                  <StatusLabel tone={printed ? "ready" : "pending"}>{printed ? "Printed" : "Not printed"}</StatusLabel>
                  <Button variant="secondary" onClick={() => mark([cards[index]], !printed)}
                    aria-label={`${printed ? "Clear print status" : "Mark printed"} · ${index + 1}. ${name}`}>
                    {printed ? "Clear print status" : "Mark printed"}
                  </Button>
                  <Button variant="quiet" aria-label={`Remove ${index + 1}. ${name}`}
                    onClick={() => edit({ cards: cards.filter((_, i) => i !== index),
                      items: items.filter((_, i) => i !== index) })}>Remove</Button>
                </div>
              </li>;
            })}
          </ol>
          <div className="ui-page-actions">
            <Button variant="secondary" disabled={items.every((item) => item.printed)}
              onClick={() => mark(cards, true)}>Mark all printed</Button>
            <Button variant="quiet" onClick={() => edit({ cards: [], items: [] })}>Clear queue</Button>
            <small>Print status applies immediately to all copies of a revision.</small>
          </div>
        </>}
      </fieldset>
      {busy && <Loading label="Working…" />}
      {notice && <Feedback tone={notice.error ? "error" : "ready"}>{notice.message}</Feedback>}
    </section>}
    settings={<fieldset disabled={busy} className="grid gap-3 min-w-0">
      <SheetSettings sheet={sheet} unit={unit} onChange={(sheet, unit) => edit({ sheet, unit })} />
      <Button variant="secondary" onClick={() => run(() => download(request, true, { cards, sheet }),
        "Calibration PDF download started.", "Check your settings. Calibration needs at least 120 × 120 mm of paper.")}>
        Download calibration PDF
      </Button>
    </fieldset>}
    preview={!cards.length ? <Feedback>Add a card to preview your sheet.</Feedback>
      : !layout ? <Loading label="Preparing preview" /> : typeof layout === "string"
        ? <>
          <Feedback tone="error">{layout}</Feedback>
          <Button variant="secondary" onClick={retry}>Retry preview</Button>
        </> : <Preview layout={layout} queue={queue} />}
  />;
}

export function PrintPage({ request = fetch }: { request?: typeof fetch }) {
  const [queue, setQueue] = useState<Queue | "error">();
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    makeTransport(request)<Queue>("print/queue", { signal }).then((queue) => {
      if (!signal.aborted) setQueue(queue);
    }).catch(() => {
      if (!signal.aborted) setQueue("error");
    });
    return () => controller.abort();
  }, [request, retry]);

  if (!queue || queue === "error") return <Page title="Print">{!queue ? <Loading label="Loading print queue" /> : <>
    <Feedback tone="error">Could not load the print queue.</Feedback>
    <div><Button variant="secondary" onClick={() => { setQueue(undefined); setRetry(retry + 1); }}>Retry</Button></div>
  </>}</Page>;
  return <Editor initial={queue} request={request} />;
}
