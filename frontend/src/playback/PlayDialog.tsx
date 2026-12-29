// SPDX-License-Identifier: AGPL-3.0-only
import { useEffect, useRef, useState } from "react";
import { makeTransport, write } from "../api";
import { Button, Dialog, Feedback, Loading, SelectField } from "../ui";

type Reader = { id: string; name: string; role: string; plex_profile_id: string; destination_id: string };
type Destination = { id: string; name: string };
type Result = { outcome: string; confirmation?: string };

const messages: Record<string, string> = {
  submitted: "Playback action verified.",
  ignored: "This reader is set to ignore repeat taps.",
  unavailable: "Playback is unavailable or the confirmation expired. Check the player and reader settings.",
  timeout: "The player took too long. Check the TV before trying again.",
  mismatch: "Could not verify playback. Check the Plex profile, title and current session.",
  unknown_tag: "This card is no longer available. Refresh Cards.",
};

export function PlayDialog({ card, request, onClose }: {
  card: { id: number; target: { title: string } }; request: typeof fetch; onClose: () => void;
}) {
  const [readers, setReaders] = useState<Reader[]>();
  const [reader, setReader] = useState("");
  const [result, setResult] = useState<Result>();
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const pending = useRef(false);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    const send = makeTransport(request);
    Promise.all([send<Reader[]>("readers", { signal }), send<Destination[]>("playback-destinations", { signal })])
      .then(([items, destinations]) => {
        if (signal.aborted) return;
        setReaders(items.flatMap((item) => {
          const room = destinations.find((d) => d.id === item.destination_id);
          return room && item.role !== "programming" && item.plex_profile_id
            ? [{ ...item, name: `${item.name} · ${room.name} · ${item.plex_profile_id}` }] : [];
        }));
      }).catch(() => { if (!signal.aborted) setFailed(true); });
    return () => controller.abort();
  }, [request]);

  async function submit() {
    if (pending.current || !reader) return;
    pending.current = true;
    setBusy(true);
    try {
      setResult(await makeTransport(request)<Result>("play", write("POST", {
        reader_id: reader, card_id: card.id, confirmation: result?.confirmation,
      })));
    } catch {
      setResult({ outcome: "failed" });
    } finally {
      pending.current = false;
      setBusy(false);
    }
  }

  const confirm = result?.outcome === "confirm" && result.confirmation;
  const done = result?.outcome === "submitted" || result?.outcome === "ignored";
  return <Dialog title={`Play ${card.target.title}`} open onClose={onClose}
    actions={readers?.length && !done ? <Button disabled={!reader || busy} onClick={submit}>
      {busy ? "Checking…" : confirm ? "Confirm switch" : "Play"}
    </Button> : null}>
    {failed ? <Feedback tone="error">Could not load readers. Close and try again.</Feedback>
      : !readers ? <Loading label="Loading readers" />
        : readers.length ? <SelectField label="Reader, destination and Plex profile" disabled={busy}
          value={reader} onChange={(event) => { setReader(event.target.value); setResult(undefined); }}>
          <option value="">Choose a reader</option>
          {readers.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
        </SelectField> : <Feedback>Set up a playback reader in <a href="/settings">Settings</a>.</Feedback>}
    {busy ? <Feedback>Checking the player. Closing this window will not cancel the request.</Feedback>
      : confirm ? <Feedback tone="pending">Another title is playing. Switch to {card.target.title}?</Feedback>
        : result && <Feedback tone={done ? "ready" : "error"}>
          {messages[result.outcome] ?? "Could not confirm playback. Check the TV and Activity before retrying."}
        </Feedback>}
  </Dialog>;
}
