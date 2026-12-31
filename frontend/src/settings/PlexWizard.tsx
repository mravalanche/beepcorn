// SPDX-License-Identifier: AGPL-3.0-only
import { type FormEvent, useEffect, useId, useRef, useState } from "react";
import { Button, CheckboxField, Feedback, Loading, SelectField, StepIndicator, TextField } from "../ui";
import { makeTransport, ApiRequestError, write, type Send } from "../api";

const endpoint = "settings/plex";
const steps = ["Sign in", "Server", "Libraries"] as const;

type ServerChoice = { server_id: string; server_url: string };
type Selection = ServerChoice & { account_profile_id: string; library_ids: string[] };
type Configuration = { token_configured: boolean; locked: Record<string, string>; selection: Selection | null };
type Server = { id: string; name: string; https_origins: string[] };
type Library = { id: string; name: string; kind: "film" | "series" };
type Discovery = { servers: Server[]; libraries: Library[] | null };
type Attempt = { id: string; authorization_url: string };
type Status = "pending" | "authorized" | "denied" | "expired" | "cancelled" | "saved";
type Credentials = { token: string } | { sign_in_id: string } | Record<string, never>;

function authorizationLink(value: string): string | undefined {
  try {
    const url = new URL(value);
    if (url.origin === "https://app.plex.tv" && url.pathname === "/auth"
        && !url.username && !url.password) return url.href;
  } catch {
    return undefined;
  }
}

function PlexSetup({ initial, send, onSaved }: { initial: Configuration; send: Send; onSaved?: () => void }) {
  const [saved, setSaved] = useState(initial);
  const [mode, setMode] = useState<"choose" | "token">("choose");
  const [draftToken, setDraftToken] = useState("");
  const credentials = useRef<Credentials>({});
  const [attempt, setAttempt] = useState<Attempt>();
  const [servers, setServers] = useState<Server[]>();
  const [serverId, setServerId] = useState("");
  const [origin, setOrigin] = useState("");
  const [libraries, setLibraries] = useState<Library[]>();
  const [selected, setSelected] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const running = useRef(false);
  const stepContent = useRef<HTMLDivElement>(null);
  const [notice, setNotice] = useState<{ text: string; tone: "ready" | "error" | "pending" }>();
  const stage = libraries ? 2 : servers ? 1 : 0;
  const locked = saved.locked.token;
  const server = servers?.find((item) => item.id === serverId);
  const activeStep = `${stage}/${mode}/${attempt?.id ?? ""}`;
  const lastStep = useRef(activeStep);
  useEffect(() => {
    if (lastStep.current !== activeStep) stepContent.current?.focus();
    lastStep.current = activeStep;
  }, [activeStep]);

  async function run(error: string, operation: () => Promise<void>) {
    if (running.current) return;
    running.current = true;
    setBusy(true);
    setNotice(undefined);
    try {
      await operation();
    } catch {
      setNotice({ text: error, tone: "error" });
    } finally {
      running.current = false;
      setBusy(false);
    }
  }

  function reset() {
    credentials.current = {};
    setDraftToken("");
    setMode("choose");
    setAttempt(undefined);
    setServers(undefined);
    setLibraries(undefined);
    setSelected([]);
    setServerId("");
    setOrigin("");
  }

  async function discover(auth: Credentials) {
    const result = await send<Discovery>(`${endpoint}/discover`, write("POST", auth));
    if (!result.servers.length) {
      setNotice({ text: "No accessible Plex servers were found. Check your Plex access and try again.", tone: "error" });
      return;
    }
    credentials.current = auth;
    setDraftToken("");
    const previous = result.servers.find((item) => item.id === saved.selection?.server_id);
    const choice = previous ?? (result.servers.length === 1 ? result.servers[0] : undefined);
    setServerId(choice?.id ?? "");
    setOrigin(choice?.https_origins.find((url) => url === saved.selection?.server_url)
      ?? choice?.https_origins[0] ?? "");
    setServers(result.servers);
  }

  function submitToken(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (draftToken.trim()) void run("Could not find servers with this Plex token.", () => discover({ token: draftToken.trim() }));
  }

  function start() {
    return run("Could not start Plex sign-in. Try again.", async () => {
      const started = await send<Attempt>(`${endpoint}/sign-in`, write("POST"));
      setAttempt(started);
      if (!authorizationLink(started.authorization_url)) {
        setNotice({ text: "Plex returned an invalid sign-in link. Cancel setup and try again.", tone: "error" });
      }
    });
  }

  function check() {
    if (!attempt) return;
    const id = encodeURIComponent(attempt.id);
    return run("Could not check Plex sign-in or find servers. Try again.", async () => {
      const result = await send<{ status: Status }>(`${endpoint}/sign-in/${id}/check`, write("POST")).catch((error) => {
        if (error instanceof ApiRequestError && error.status === 404) {
          return { status: "expired" as const };
        }
        throw error;
      });
      if (result.status === "authorized") {
        await discover({ sign_in_id: attempt.id });
      } else if (result.status === "pending") {
        setNotice({ text: "Waiting for Plex authorization. Finish signing in on Plex, then check again.", tone: "pending" });
      } else {
        reset();
        setNotice({
          text: result.status === "denied" ? "Plex denied sign-in. You can try again."
            : "This Plex sign-in attempt has ended. Start a new attempt.",
          tone: "error",
        });
      }
    });
  }

  function cancel() {
    return run("Could not cancel Plex sign-in. Try again.", async () => {
      if (attempt) {
        await send(`${endpoint}/sign-in/${encodeURIComponent(attempt.id)}`, write("DELETE")).catch((error) => {
          if (!(error instanceof ApiRequestError) || error.status !== 404) throw error;
        });
      }
      reset();
      setNotice({ text: "Plex setup cancelled.", tone: "pending" });
    });
  }

  function findLibraries(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!server || !origin) return;
    void run("Could not find Plex libraries. Try again or choose another connection.", async () => {
      const result = await send<Discovery>(`${endpoint}/discover`, write("POST", {
        ...credentials.current, server_id: server.id, server_url: origin,
      }));
      if (!result.libraries?.length) {
        setNotice({ text: "No accessible film or series libraries were found.", tone: "error" });
        return;
      }
      const previous = saved.selection?.server_id === server.id ? saved.selection.library_ids : [];
      setSelected(result.libraries.filter((item) => previous.includes(item.id)).map((item) => item.id));
      setLibraries(result.libraries);
    });
  }

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!server || !origin || !selected.length) return;
    void run("Could not save Plex settings. Try again.", async () => {
      const updated = await send<Configuration>(endpoint, write("PUT", {
        ...credentials.current, server_id: server.id, server_url: origin, library_ids: selected,
      }));
      setSaved(updated);
      onSaved?.();
      reset();
      setNotice({ text: "Plex settings saved.", tone: "ready" });
    });
  }

  const href = attempt && authorizationLink(attempt.authorization_url);
  return (
    <>
      {saved.selection && <p>{saved.selection.library_ids.length === 1
        ? "One Plex library is configured."
        : `${saved.selection.library_ids.length} Plex libraries are configured.`}</p>}
      {saved.selection && <p>Signed-in Plex account ID · {saved.selection.account_profile_id}</p>}
      {locked && <p>Plex token locked by {locked}.</p>}
      <StepIndicator steps={steps} currentStep={stage} />
      <div ref={stepContent} tabIndex={-1} aria-label={steps[stage]}>
        {stage === 0 && (
          attempt ? (
            <div className="ui-page-actions">
              {href && <a className="ui-button" href={href} target="_blank" rel="noopener noreferrer">Open Plex sign-in</a>}
              <Button variant="secondary" disabled={busy || !href} onClick={check}>Check sign-in</Button>
            </div>
          ) : mode === "token" ? (
            <form className="grid gap-4" onSubmit={submitToken}>
              <TextField label="Plex token" type="password" autoComplete="new-password" autoCapitalize="none"
                spellCheck={false} value={draftToken} onChange={(event) => setDraftToken(event.target.value)}
                required disabled={busy} />
              <div><Button type="submit" disabled={busy || !draftToken.trim()}>Find servers</Button></div>
            </form>
          ) : (
            <div className="ui-page-actions">
              {!locked && <>
                <Button disabled={busy} onClick={start}>Guided sign-in</Button>
                <Button variant="secondary" disabled={busy} onClick={() => { setMode("token"); setNotice(undefined); }}>Use Plex token</Button>
              </>}
              {saved.token_configured && <Button variant={locked ? "primary" : "secondary"} disabled={busy}
                onClick={() => run("Could not find servers with the configured token.", () => discover({}))}>Use configured token</Button>}
            </div>
          )
        )}
        {stage === 1 && (
          <form className="grid gap-4" onSubmit={findLibraries}>
            <SelectField label="Plex server" required disabled={busy} value={serverId} onChange={(event) => {
              const next = servers?.find((item) => item.id === event.target.value);
              setServerId(event.target.value);
              setOrigin(next?.https_origins[0] ?? "");
              setNotice(undefined);
            }}>
              <option value="">Choose a server</option>
              {servers?.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
            </SelectField>
            {server && server.https_origins.length > 1 && (
              <SelectField label="Server connection" disabled={busy} value={origin}
                onChange={(event) => { setOrigin(event.target.value); setNotice(undefined); }}>
                {server.https_origins.map((url) => <option key={url} value={url}>{url}</option>)}
              </SelectField>
            )}
            <div><Button type="submit" disabled={busy || !server || !origin}>Find libraries</Button></div>
          </form>
        )}
        {libraries && (
          <form className="grid gap-4" onSubmit={save}>
            <fieldset>
              <legend>Libraries to sync</legend>
              {libraries.map((item) => <CheckboxField key={item.id} label={item.name}
                hint={item.kind === "film" ? "Films" : "Series"}
                checked={selected.includes(item.id)} disabled={busy} onChange={(event) => {
                  setSelected(event.target.checked ? [...selected, item.id] : selected.filter((id) => id !== item.id));
                }} />)}
            </fieldset>
            <div className="ui-page-actions">
              <Button type="submit" disabled={busy || !selected.length}>Save Plex settings</Button>
              <Button variant="secondary" disabled={busy} onClick={() => { setLibraries(undefined); setNotice(undefined); }}>Change server</Button>
            </div>
          </form>
        )}
      </div>
      {(mode === "token" || attempt || stage > 0) && (
        <div><Button variant="quiet" disabled={busy} onClick={cancel}>Cancel setup</Button></div>
      )}
      {busy && <Loading label="Working on Plex setup" />}
      {notice && <Feedback tone={notice.tone}>{notice.text}</Feedback>}
    </>
  );
}

export function PlexWizard({ request = fetch, onSaved }: { request?: typeof fetch; onSaved?: () => void }) {
  const title = useId();
  const [initial, setInitial] = useState<Configuration>();
  const [failed, setFailed] = useState(false);
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    makeTransport(request)<Configuration>(endpoint, { signal: controller.signal }).then((result) => {
      if (!controller.signal.aborted) setInitial(result);
    }).catch(() => {
      if (!controller.signal.aborted) setFailed(true);
    });
    return () => controller.abort();
  }, [request, retry]);

  return (
    <section className="ui-panel" aria-labelledby={title}>
      <h2 id={title}>Plex setup</h2>
      {failed ? <>
        <Feedback tone="error">Could not load Plex settings.</Feedback>
        <div><Button onClick={() => { setFailed(false); setRetry((count) => count + 1); }}>Retry Plex settings</Button></div>
      </> : initial ? <PlexSetup initial={initial} send={makeTransport(request)} onSaved={onSaved} /> : <Loading label="Loading Plex settings" />}
    </section>
  );
}
