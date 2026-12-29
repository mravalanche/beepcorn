// SPDX-License-Identifier: AGPL-3.0-only
import { CardPreferences, type Overrides } from "../playback/Preferences";
import { type FormEvent, useEffect, useRef, useState } from "react";
import { makeTransport, write } from "../api";
import { Button, CardDesignPreview, Feedback, Loading, Page, SelectField } from "../ui";
import { CardArtworkControls } from "./CardArtworkControls";

type Design = {
  template: "borderless" | "framed" | "branded";
  template_version: 1;
  crop: "fill" | "fit";
  font: "fredoka" | "dm-sans";
};

type Revision = {
  revision: number;
  design: Omit<Design, "font"> & { font?: Design["font"] };
  printed: boolean;
  has_artwork?: boolean;
};

type Card = {
  playback_overrides?: Overrides;
  target: { title: string; kind: "film" | "series" };
  current_design: Revision;
};

type LoadState = { status: "loading" } | { status: "error" } | { status: "loaded"; card: Card };

function preferences(revision: Revision): Design {
  return { ...revision.design, font: revision.design.font ?? "fredoka" };
}

function DesignEditor({ path, card, request }: { path: string; card: Card; request: typeof fetch }) {
  const [current, setCurrent] = useState(card.current_design);
  const [draft, setDraft] = useState(() => preferences(card.current_design));
  const [saving, setSaving] = useState(false);
  const [artworkBusy, setArtworkBusy] = useState(false);
  const [preview, setPreview] = useState<string>();
  const [notice, setNotice] = useState<"saved" | "error">();
  const pending = useRef<AbortController | undefined>(undefined);
  const saved = preferences(current);
  const changed = draft.template !== saved.template || draft.crop !== saved.crop || draft.font !== saved.font;
  const disabled = saving || artworkBusy;

  useEffect(() => () => pending.current?.abort(), []);

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!changed || disabled || pending.current) return;

    const controller = new AbortController();
    pending.current = controller;
    setSaving(true);
    setNotice(undefined);
    try {
      const revision = await makeTransport(request)<Revision>(`${path}/design-revisions`, {
        ...write("POST", draft),
        signal: controller.signal,
      });
      if (controller.signal.aborted) return;
      setCurrent(revision);
      setDraft(preferences(revision));
      setNotice("saved");
    } catch {
      if (!controller.signal.aborted) setNotice("error");
    } finally {
      if (pending.current === controller) pending.current = undefined;
      if (!controller.signal.aborted) setSaving(false);
    }
  }

  return (
    <div className="ui-workspace">
      <div className="grid gap-4 min-w-0">
        <form className="ui-panel" onSubmit={save} aria-label="Design preferences">
          <h2>Design preferences</h2>
          <SelectField label="Template" value={draft.template} disabled={disabled}
            onChange={(event) => setDraft({ ...draft, template: event.target.value as Design["template"] })}>
            <option value="borderless">Borderless</option>
            <option value="framed">Framed</option>
            <option value="branded">Branded</option>
          </SelectField>
          <SelectField label="Artwork crop" value={draft.crop} disabled={disabled}
            onChange={(event) => setDraft({ ...draft, crop: event.target.value as Design["crop"] })}>
            <option value="fill">Fill the frame</option>
            <option value="fit">Fit the whole image</option>
          </SelectField>
          <SelectField label="Title font" value={draft.font} disabled={disabled}
            onChange={(event) => setDraft({ ...draft, font: event.target.value as Design["font"] })}>
            <option value="fredoka">Fredoka</option>
            <option value="dm-sans">DM Sans</option>
          </SelectField>
          <div className="ui-page-actions">
            <Button type="submit" disabled={disabled || !changed}>{saving ? "Saving design…" : "Save design"}</Button>
          </div>
          {notice === "saved" && <Feedback tone="ready">Design saved.</Feedback>}
          {notice === "error" && <Feedback tone="error">Could not save the design. Try again.</Feedback>}
        </form>
        <CardArtworkControls path={path} request={request} disabled={saving} onBusy={setArtworkBusy}
          onPreview={setPreview} onSaved={(revision) => {
            setCurrent({ ...revision, has_artwork: true });
            setPreview(undefined);
            setNotice(undefined);
            if (!changed) setDraft(preferences(revision));
          }} />
        <CardPreferences path={path} request={request} kind={card.target.kind} policy={card.playback_overrides ?? {}} />
      </div>
      <section className="ui-panel" aria-label="Card preview">
        <h2>Card preview</h2>
        <CardDesignPreview
          title={card.target.title}
          kind={card.target.kind}
          design={draft}
          artwork={preview ?? (current.has_artwork ? `/api/v1/${path}/design-revisions/${current.revision}/artwork` : undefined)}
        />
      </section>
    </div>
  );
}

function CardDesign({ cardId, request }: { cardId: string; request: typeof fetch }) {
  const path = `cards/${encodeURIComponent(cardId)}`;
  const [load, setLoad] = useState<LoadState>({ status: "loading" });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    makeTransport(request)<Card>(path, { signal: controller.signal }).then((card) => {
      if (!controller.signal.aborted) setLoad({ status: "loaded", card });
    }).catch(() => {
      if (!controller.signal.aborted) setLoad({ status: "error" });
    });
    return () => controller.abort();
  }, [attempt, path, request]);

  return (
    <Page title="Card designer" description={load.status === "loaded" ? load.card.target.title : undefined}
      actions={<a className="ui-button" data-variant="secondary" href="/">Back to Cards</a>}>
      {load.status === "loading" ? <Loading label="Loading card" /> : load.status === "error" ? <>
        <Feedback tone="error">Could not load this card.</Feedback>
        <div><Button variant="secondary" onClick={() => {
          setLoad({ status: "loading" });
          setAttempt((value) => value + 1);
        }}>Retry</Button></div>
      </> : <DesignEditor card={load.card} path={path} request={request} />}
    </Page>
  );
}

export function CardDesignPage({ cardId, request = fetch }: { cardId: string; request?: typeof fetch }) {
  return <CardDesign key={cardId} cardId={cardId} request={request} />;
}
