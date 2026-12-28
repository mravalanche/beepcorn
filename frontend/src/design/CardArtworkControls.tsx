// SPDX-License-Identifier: AGPL-3.0-only
import { type ChangeEvent, useEffect, useRef, useState } from "react";
import { makeTransport, write } from "../api";
import { Button, Feedback, Loading, SelectField, TextField } from "../ui";

type PlexPoster = { id: string; selected: boolean };
type ArtworkChoice = { source: "plex"; id: string } | { source: "upload"; file: File };
type Notice = { tone: "ready" | "neutral" | "error"; text: string };
type Operation = "list" | "save";

export type ArtworkRevision = {
  revision: number;
  printed: boolean;
  design: {
    template: "borderless" | "framed" | "branded";
    template_version: 1;
    crop: "fill" | "fit";
    font?: "fredoka" | "dm-sans";
  };
};

type CardArtworkControlsProps = {
  path: string;
  request: typeof fetch;
  disabled: boolean;
  onBusy: (busy: boolean) => void;
  onPreview: (url?: string) => void;
  onSaved: (revision: ArtworkRevision) => void;
};

const imageTypes = ["image/png", "image/jpeg", "image/webp"];
const maximumBytes = 8 * 1024 * 1024;

export function CardArtworkControls({
  path, request, disabled, onBusy, onPreview, onSaved,
}: CardArtworkControlsProps) {
  const [posters, setPosters] = useState<PlexPoster[]>([]);
  const [choice, setChoice] = useState<ArtworkChoice>();
  const [operation, setOperation] = useState<Operation>();
  const [notice, setNotice] = useState<Notice>();
  const pending = useRef<AbortController | undefined>(undefined);
  const objectUrl = useRef<string | undefined>(undefined);
  const posterPath = `${path}/plex-artwork`;
  const unavailable = disabled || Boolean(operation);

  useEffect(() => () => {
    pending.current?.abort();
    if (objectUrl.current) URL.revokeObjectURL(objectUrl.current);
  }, []);

  function choose(next?: ArtworkChoice) {
    if (objectUrl.current) {
      URL.revokeObjectURL(objectUrl.current);
      objectUrl.current = undefined;
    }

    setChoice(next);
    if (next?.source === "plex") {
      onPreview(`/api/v1/${posterPath}/${encodeURIComponent(next.id)}`);
      return;
    }
    if (next?.source === "upload" && typeof URL.createObjectURL === "function") {
      objectUrl.current = URL.createObjectURL(next.file);
    }
    onPreview(objectUrl.current);
  }

  async function run(kind: Operation, task: (signal: AbortSignal) => Promise<void>, failure: string) {
    if (disabled || pending.current) return;
    const controller = new AbortController();
    pending.current = controller;
    setOperation(kind);
    setNotice(undefined);
    onBusy(true);
    try {
      await task(controller.signal);
    } catch {
      if (!controller.signal.aborted) setNotice({ tone: "error", text: failure });
    } finally {
      pending.current = undefined;
      if (!controller.signal.aborted) {
        setOperation(undefined);
        onBusy(false);
      }
    }
  }

  function loadPosters() {
    void run("list", async (signal) => {
      const choices = await makeTransport(request)<PlexPoster[]>(posterPath, { signal });
      if (signal.aborted) return;
      setPosters(choices);
      const initial = choices.find((poster) => poster.selected) ?? choices[0];
      if (initial) choose({ source: "plex", id: initial.id });
      else {
        if (choice?.source === "plex") choose();
        setNotice({ tone: "neutral", text: "Plex has no posters for this title. You can upload artwork instead." });
      }
    }, "Could not load Plex posters. Try again or upload artwork.");
  }

  function chooseFile(event: ChangeEvent<HTMLInputElement>) {
    const file = event.currentTarget.files?.[0];
    event.currentTarget.value = "";
    if (!file) return;
    if (!file.size || file.size > maximumBytes || (file.type && !imageTypes.includes(file.type))) {
      setNotice({ tone: "error", text: "Choose a PNG, JPEG or WebP image up to 8 MiB." });
      return;
    }

    setNotice(undefined);
    choose({ source: "upload", file });
  }

  function save() {
    if (!choice) return;
    void run("save", async (signal) => {
      const send = makeTransport(request);
      const revision = choice.source === "plex"
        ? await send<ArtworkRevision>(`${posterPath}/${encodeURIComponent(choice.id)}`, { ...write("POST"), signal })
        : await send<ArtworkRevision>(`${path}/artwork`, { ...write("POST"), body: choice.file, signal });
      if (signal.aborted) return;
      onSaved(revision);
      choose();
      setNotice({ tone: "ready", text: "Artwork saved." });
    }, "Could not save the artwork. Check the image or try again.");
  }

  return (
    <section className="ui-panel" aria-label="Artwork">
      <h2>Artwork</h2>
      <div className="ui-page-actions">
        <Button variant="secondary" disabled={unavailable} onClick={loadPosters}>Load Plex posters</Button>
      </div>
      {operation === "list" && <Loading label="Loading Plex posters" />}
      {posters.length > 0 && (
        <SelectField label="Plex poster" disabled={unavailable}
          value={choice?.source === "plex" ? choice.id : ""}
          onChange={(event) => {
            if (event.target.value) {
              setNotice(undefined);
              choose({ source: "plex", id: event.target.value });
            }
          }}>
          <option value="" disabled>Choose a poster</option>
          {posters.map((poster, index) => (
            <option key={poster.id} value={poster.id}>
              {poster.selected ? "Current Plex poster" : `Poster ${index + 1}`}
            </option>
          ))}
        </SelectField>
      )}
      <TextField label="Artwork file" type="file" accept={imageTypes.join(",")} disabled={unavailable}
        hint="PNG, JPEG or WebP up to 8 MiB." onChange={chooseFile} />
      {choice?.source === "upload" && <p>Selected file {choice.file.name}</p>}
      {choice && (
        <div className="ui-page-actions">
          <Button disabled={unavailable} onClick={save}>{operation === "save" ? "Saving artwork…" : "Save artwork"}</Button>
          <Button variant="secondary" disabled={unavailable} onClick={() => {
            choose();
            setNotice(undefined);
          }}>Cancel preview</Button>
        </div>
      )}
      {notice && <Feedback tone={notice.tone}>{notice.text}</Feedback>}
    </section>
  );
}
