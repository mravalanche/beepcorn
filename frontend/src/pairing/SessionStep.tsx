// SPDX-License-Identifier: AGPL-3.0-only
import { useEffect, useState } from "react";
import { ApiRequestError, makeTransport, write } from "../api";
import { Button, CardDesignPreview, Feedback, Loading, StepFlow, TextField } from "../ui";
import type { Card } from "./BatchPicker";

export type Method = "phone" | "writer";
type Action = "cancel" | "confirm" | "retry";

const endings = {
  complete: "Pairing complete. Remove the last tag before using the reader.",
  cancelled: "Pairing cancelled. Remove any tag from the reader.",
  expired: "The session expired. Remove any tag before starting again.",
  disconnected: "The reader disconnected. Check the connection before starting again.",
  failed: "Pairing stopped. Check the reader and remove any tag before starting again.",
};
export type Session = {
  id: string;
  version: number;
  reader_id: string;
  method: Method;
  card_ids: number[];
  completed: number;
  status: "present" | "confirm" | "phone" | "verify" | "remove" | "mismatch" | keyof typeof endings;
  tag_url: string | null;
  replace_title: string | null;
};

export const steps = ["Reader", "Cards", "Pair", "Finish"];

function Guidance({ session }: { session: Session }) {
  switch (session.status) {
    case "present":
      return <Feedback>Place the tag on the reader and leave it there for checking.</Feedback>;
    case "confirm":
      return <Feedback tone="pending">
        This tag is already paired with {session.replace_title ?? "another card"}. Replacing it will remove that link.
      </Feedback>;
    case "phone":
      return <>
        <Feedback>Lift the tag. Use an NFC writer on your phone to save the exact address below as an NDEF URL.
          If the Companion app cannot use the supplied ID, use another NDEF writer.
          Return the tag to the selected reader for verification. On iPhone, tap the NFC notification for later playback scans.</Feedback>
        <TextField label="Tag URL" value={session.tag_url ?? ""} readOnly onFocus={(event) => event.target.select()} />
      </>;
    case "verify":
      return <Feedback>Keep the tag on the reader while Beepcorn checks the written ID.</Feedback>;
    case "remove":
      return <Feedback tone="ready">Tag verified. Lift it before placing the next tag.</Feedback>;
    case "mismatch":
      return <Feedback tone="error">The tag did not match. Lift it from the reader, then retry this card.</Feedback>;
  }
}

export function SessionStep({ request, initial, batch, reader }: {
  request: typeof fetch;
  initial: Session;
  batch: Card[];
  reader: string;
}) {
  const [session, setSession] = useState(initial);
  const [busy, setBusy] = useState(false);
  const [missing, setMissing] = useState(false);
  const [error, setError] = useState("");
  const path = `pairing/sessions/${session.id}`;
  const { completed, status, card_ids } = session;
  const finished = missing || Object.hasOwn(endings, status);

  useEffect(() => {
    if (finished || busy || error) return;
    const controller = new AbortController();
    const { signal } = controller;
    const timer = setTimeout(async () => {
      try {
        const next = await makeTransport(request)<Session>(path, { signal });
        if (!signal.aborted) setSession(next);
      } catch (cause) {
        if (signal.aborted) return;
        if (cause instanceof ApiRequestError && cause.status === 404) setMissing(true);
        else setError("Could not check progress. Refresh before continuing.");
      }
    }, 1000);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [request, path, session, busy, error, finished]);

  async function update(action?: Action) {
    setBusy(true);
    setError("");
    try {
      const send = makeTransport(request);
      setSession(action
        ? await send<Session>(`${path}/${action}`, write("POST", { version: session.version }))
        : await send<Session>(path));
    } catch (cause) {
      if (cause instanceof ApiRequestError && cause.status === 404) {
        setMissing(true);
        return;
      }
      setError(cause instanceof ApiRequestError && cause.status === 409
        ? "This action is no longer available. Lift the tag if needed and refresh progress."
        : "Could not confirm the session state. Refresh before continuing.");
    } finally {
      setBusy(false);
    }
  }

  // A verified card remains on display until the reader reports its removal.
  const index = status === "remove" ? completed - 1 : completed;
  const card = batch.find((item) => item.id === card_ids[index]);
  const design = card?.current_design;
  return <StepFlow title="Pair cards" steps={steps} currentStep={finished ? 3 : 2} description={reader}>
    <h2 aria-live="polite">{missing ? "Pairing session unavailable" : `${completed} of ${card_ids.length} verified`}</h2>
    {finished ? <>
      <Feedback tone={status === "complete" ? "ready" : status === "cancelled" ? "neutral" : "error"}>
        {missing ? "Remove the tag and check saved pairings in Cards before starting again."
          : endings[status as keyof typeof endings]}
      </Feedback>
      <div className="ui-page-actions">
        <a className="ui-button" href="/">View cards</a>
        <a className="ui-button" data-variant="secondary" href="/pair">Start again</a>
      </div>
    </> : <>
      {card && design && <>
        <p className="wrap-anywhere">Card {index + 1} · {card.target.title} · #{card.id}</p>
        <CardDesignPreview {...card.target} design={design.design} artwork={design.has_artwork
          ? `/api/v1/cards/${card.id}/design-revisions/${design.revision}/artwork` : undefined} />
      </>}
      {busy ? <Loading label="Updating session" /> : error ? <Feedback tone="error">{error}</Feedback>
        : <Guidance session={session} />}
      <div className="ui-page-actions">
        {error ? <Button onClick={() => update()}>Refresh progress</Button> : <>
          {status === "confirm" && <Button variant="danger" disabled={busy} onClick={() => update("confirm")}>
            Replace pairing
          </Button>}
          {status === "mismatch" && <Button disabled={busy} onClick={() => update("retry")}>Retry card</Button>}
        </>}
        <Button variant="secondary" disabled={busy} onClick={() => update("cancel")}>Cancel pairing</Button>
      </div>
    </>}
  </StepFlow>;
}
