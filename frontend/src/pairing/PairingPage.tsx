// SPDX-License-Identifier: AGPL-3.0-only
import { useEffect, useState } from "react";
import { ApiRequestError, makeTransport, write } from "../api";
import { Button, Feedback, Loading, SelectField, StepFlow } from "../ui";
import { BatchPicker, type Card } from "./BatchPicker";
import { SessionStep, steps, type Method, type Session } from "./SessionStep";

type Reader = { id: string; name: string; methods: Method[] };

export function PairingPage({ request = fetch }: { request?: typeof fetch }) {
  const [readers, setReaders] = useState<Reader[]>();
  const [reader, setReader] = useState<Reader>();
  const [method, setMethod] = useState<Method>();
  const [batch, setBatch] = useState<Card[]>([]);
  const [choosingCards, setChoosingCards] = useState(false);
  const [session, setSession] = useState<Session>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);

  function choose(next?: Reader) {
    setReader(next);
    setMethod(next?.methods[0]);
  }

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    makeTransport(request)<Reader[]>("pairing/readers", { signal }).then((items) => {
      if (signal.aborted) return;
      setReaders(items);
      choose(items.find((item) => item.methods.length) ?? items[0]);
    }).catch(() => { if (!signal.aborted) setError("Could not load pairing readers."); });
    return () => controller.abort();
  }, [request, attempt]);

  async function start() {
    if (busy || !reader || !method || !batch.length) return;
    setError("");
    setBusy(true);
    try {
      setSession(await makeTransport(request)<Session>("pairing/sessions", write("POST", {
        reader_id: reader.id, card_ids: batch.map((card) => card.id), method,
      })));
    } catch (cause) {
      setError(cause instanceof ApiRequestError && cause.status === 409
        ? "Reader or cards unavailable. Lift any tag, check the reader and try again."
        : "Could not start pairing. Check the reader and selected cards, then try again.");
    } finally {
      setBusy(false);
    }
  }

  if (session && reader) return <SessionStep initial={session} batch={batch} reader={reader.name} request={request} />;
  return <StepFlow title="Pair cards" steps={steps} currentStep={choosingCards ? 1 : 0}
    description={choosingCards ? reader?.name : "Match each physical tag to a saved card, before or after printing."}>
    {error && <Feedback tone="error">{error}</Feedback>}
    {!readers ? error
      ? <Button onClick={() => { setError(""); setAttempt(attempt + 1); }}>Retry</Button>
      : <Loading label="Loading readers" /> : choosingCards ? <>
      <fieldset className="grid gap-3 min-w-0" disabled={busy}>
        <BatchPicker request={request} batch={batch} change={setBatch} />
        <div className="ui-page-actions">
          <Button variant="secondary" onClick={() => { setError(""); setChoosingCards(false); }}>Change reader</Button>
          <Button disabled={!batch.length} onClick={start}>Start pairing</Button>
        </div>
      </fieldset>
      {busy && <Loading label="Starting pairing" />}
    </> : <>
      {reader ? <>
        <SelectField label="Pairing reader" value={reader.id}
          onChange={({ target }) => choose(readers.find((item) => item.id === target.value))}>
          {readers.map(({ id, name }) => <option key={id} value={id}>{name}</option>)}
        </SelectField>
        {method && <>
          <SelectField label="Write tags with" value={method}
            onChange={({ target }) => setMethod(target.value as Method)}>
            {reader.methods.map((value) => <option value={value} key={value}>
              {value === "phone" ? "NFC phone" : "Reader"}
            </option>)}
          </SelectField>
          {method === "phone" && <p>Use the phone to write the sticker. This reader must still check it and report when you lift it.</p>}
          <p>Remove any tag first. Starting pairing reserves this reader and pauses playback scans on it. Keep this page open until you finish or cancel.</p>
          <Button onClick={() => setChoosingCards(true)}>Choose cards</Button>
        </>}
      </> : <Feedback>Save a reader with a programming role in Settings.</Feedback>}
      {!method && <>
        <Feedback tone="pending">Pairing needs a connected reader that can verify the tag and report its removal.
          A scan-only phone cannot do this alone. Check device readiness in Settings.
          You can still use Play on… in Cards without a tag.</Feedback>
        <div><a className="ui-button" href="/settings">Open settings</a></div>
      </>}
    </>}
  </StepFlow>;
}
