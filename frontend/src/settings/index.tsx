// SPDX-License-Identifier: AGPL-3.0-only
import { type FormEvent, type ReactNode, useEffect, useId, useState } from "react";
import { Button, CheckboxField, Feedback, Loading, Page, SelectField, TextField } from "../ui";

type HomeAssistant = {
  home_assistant_url: string | null;
  home_assistant_token_configured: boolean;
  locked: Record<string, string>;
};

type Destination = {
  id: string;
  name: string;
  tv_entity_id: string;
  input_entity_id: string;
  input_source: string;
  player_entity_id: string;
};

type Reader = {
  id: string;
  name: string;
  ha_device_id: string;
  role: "programming" | "playback" | "both";
  destination_id: string | null;
  plex_profile_id: string | null;
};

type Configuration = { home: HomeAssistant; destinations: Destination[]; readers: Reader[] };
type Discovery = { devices: { id: string; name: string }[]; entity_ids: string[] };
type Send = <T>(path: string, options?: RequestInit) => Promise<T>;
type Notice = { text: string; error?: boolean };

function makeTransport(request: typeof fetch): Send {
  return async (path, options = {}) => {
    const response = await request(`/api/v1/${path}`, {
      mode: "same-origin", credentials: "same-origin", cache: "no-store", redirect: "error",
      ...options,
    });
    if (!response.ok) throw new Error("Settings request failed");
    return response.json();
  };
}

function write(method: string, body?: object): RequestInit {
  return {
    method,
    headers: {
      "X-Beepcorn-Request": "1",
      ...(body ? { "Content-Type": "application/json" } : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
  };
}

function Panel({ title, children }: { title: string; children: ReactNode }) {
  const titleId = useId();
  return <section className="ui-panel" aria-labelledby={titleId}><h2 id={titleId}>{title}</h2>{children}</section>;
}

function Message({ notice }: { notice?: Notice }) {
  return notice ? <Feedback tone={notice.error ? "error" : "ready"}>{notice.text}</Feedback> : null;
}

function HomeAssistantPanel({ home, send, onDiscover }: {
  home: HomeAssistant; send: Send; onDiscover: (discovery?: Discovery) => void;
}) {
  const [saved, setSaved] = useState(home);
  const [address, setAddress] = useState(home.home_assistant_url ?? "");
  const [token, setToken] = useState("");
  const [clearToken, setClearToken] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<Notice>();
  const urlLock = saved.locked.home_assistant_url;
  const tokenLock = saved.locked.home_assistant_token;
  const addressChanged = !urlLock && address.trim() !== (saved.home_assistant_url ?? "");

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const update = {
      ...(addressChanged ? { home_assistant_url: address.trim() || null } : {}),
      ...(!tokenLock && (clearToken || token) ? { home_assistant_token: clearToken ? null : token } : {}),
    };
    setBusy(true);
    setNotice(undefined);
    try {
      const result = await send<HomeAssistant>("settings", write("PATCH", update));
      setSaved(result);
      setAddress(result.home_assistant_url ?? "");
      setToken("");
      setClearToken(false);
      onDiscover();
      setNotice({ text: "Home Assistant settings saved." });
    } catch {
      setNotice({ text: "Could not save Home Assistant settings.", error: true });
    } finally {
      setBusy(false);
    }
  }

  async function check() {
    setBusy(true);
    setNotice(undefined);
    try {
      const result = await send<{ status: string } & Partial<Discovery>>("settings/home-assistant/check", write("POST"));
      if (result.status !== "connected") throw new Error("Connection check failed");
      onDiscover({ devices: result.devices ?? [], entity_ids: result.entity_ids ?? [] });
      setNotice({ text: "Connected to Home Assistant." });
    } catch {
      onDiscover();
      setNotice({ text: "Could not connect to Home Assistant using the saved settings.", error: true });
    } finally {
      setBusy(false);
    }
  }

  return (
    <Panel title="Home Assistant">
      <form className="grid gap-4" onSubmit={save}>
        <TextField label="Home Assistant URL" type="url" value={address} readOnly={Boolean(urlLock)}
          onChange={(event) => setAddress(event.target.value)} disabled={busy}
          hint={urlLock ? `Locked by ${urlLock}` : undefined} />
        <TextField label="Home Assistant token" type="password" autoComplete="new-password" value={token}
          disabled={busy || Boolean(tokenLock) || clearToken} onChange={(event) => setToken(event.target.value)}
          hint={tokenLock ? `Locked by ${tokenLock}` : saved.home_assistant_token_configured ? "A token is saved." : "No token is saved."} />
        {saved.home_assistant_token_configured && !tokenLock && (
          <CheckboxField label="Remove saved token" checked={clearToken} disabled={busy}
            onChange={(event) => setClearToken(event.target.checked)} />
        )}
        <div className="ui-page-actions">
          <Button type="submit" disabled={busy || !(addressChanged || (!tokenLock && (token || clearToken)))}>Save connection settings</Button>
          <Button variant="secondary" disabled={busy || !saved.home_assistant_url || !saved.home_assistant_token_configured}
            onClick={check}>Check saved connection</Button>
        </div>
      </form>
      <Message notice={notice} />
    </Panel>
  );
}

const destinationFields = [
  ["name", "Destination name"], ["tv_entity_id", "Television entity ID"],
  ["input_entity_id", "Input entity ID"], ["input_source", "Input source"],
  ["player_entity_id", "Player entity ID"],
] as const;

function DestinationForm({ value, busy, onSave, entityIds = [] }: {
  value?: Destination; busy: boolean; onSave: (body: object) => void; entityIds?: string[];
}) {
  const suggestions = useId();
  return (
    <form className="grid gap-4" onSubmit={(event) => {
      event.preventDefault();
      onSave(Object.fromEntries(new FormData(event.currentTarget)));
    }}>
      {destinationFields.map(([name, label]) => (
        <TextField key={name} name={name} label={label} defaultValue={value?.[name]} required disabled={busy}
          list={name.endsWith("_entity_id") && entityIds.length > 0 ? suggestions : undefined} />
      ))}
      {entityIds.length > 0 && (
        <datalist id={suggestions}>{entityIds.map((entity) => <option key={entity} value={entity} />)}</datalist>
      )}
      <div><Button type="submit" disabled={busy}>Save destination</Button></div>
    </form>
  );
}

function ReaderForm({ value, busy, destinations, onSave, devices = [] }: {
  value?: Reader; busy: boolean; destinations: Destination[]; onSave: (body: object) => void;
  devices?: Discovery["devices"];
}) {
  const [role, setRole] = useState<Reader["role"]>(value?.role ?? "programming");
  const suggestions = useId();
  return (
    <form className="grid gap-4" onSubmit={(event) => {
      event.preventDefault();
      onSave(Object.fromEntries(new FormData(event.currentTarget)));
    }}>
      <TextField label="Reader name" name="name" defaultValue={value?.name} required disabled={busy} />
      <TextField label="Home Assistant device ID" name="ha_device_id" defaultValue={value?.ha_device_id} required disabled={busy}
        list={devices.length > 0 ? suggestions : undefined} />
      {devices.length > 0 && (
        <datalist id={suggestions}>
          {devices.map((device) => <option key={device.id} value={device.id} label={device.name} />)}
        </datalist>
      )}
      <SelectField label="Reader role" name="role" value={role} disabled={busy}
        onChange={(event) => setRole(event.target.value as Reader["role"])}>
        <option value="programming">Programming only</option>
        <option value="playback">Playback only</option>
        <option value="both">Programming and playback</option>
      </SelectField>
      {role !== "programming" && (
        <>
          <SelectField label="Playback destination" name="destination_id" defaultValue={value?.destination_id ?? ""} required disabled={busy}>
            <option value="">Choose a destination</option>
            {destinations.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
          </SelectField>
          <TextField label="Plex profile ID" name="plex_profile_id" defaultValue={value?.plex_profile_id ?? ""} required disabled={busy} />
          {destinations.length === 0 && <p>Add a playback destination before saving this reader.</p>}
        </>
      )}
      <div><Button type="submit" disabled={busy || (role !== "programming" && destinations.length === 0)}>Save reader</Button></div>
    </form>
  );
}

function ResourcePanel<T extends { id: string; name: string }>({
  title, label, path, items, setItems, send, form,
}: {
  title: string; label: string; path: string; items: T[]; setItems: (items: T[]) => void;
  send: Send; form: (value: T | undefined, busy: boolean, save: (body: object) => void) => ReactNode;
}) {
  const [id, setId] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<Notice>();
  const [version, setVersion] = useState(0);
  async function save(body: object) {
    setBusy(true);
    setNotice(undefined);
    try {
      const result = await send<T>(id ? `${path}/${encodeURIComponent(id)}` : path, write(id ? "PUT" : "POST", body));
      setItems(id ? items.map((item) => item.id === id ? result : item) : [...items, result]);
      setId(result.id);
      setVersion((value) => value + 1);
      setNotice({ text: `${label} saved.` });
    } catch {
      setNotice({ text: `Could not save ${label.toLowerCase()}.`, error: true });
    } finally {
      setBusy(false);
    }
  }

  return (
    <Panel title={title}>
      <SelectField label={`Saved ${label.toLowerCase()}`} value={id} disabled={busy}
        onChange={(event) => { setId(event.target.value); setNotice(undefined); }}>
        <option value="">New {label.toLowerCase()}</option>
        {items.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
      </SelectField>
      <div key={`${id}-${version}`}>{form(items.find((item) => item.id === id), busy, save)}</div>
      <Message notice={notice} />
    </Panel>
  );
}

function ConfigurationPanels({ config, send }: { config: Configuration; send: Send }) {
  const [destinations, setDestinations] = useState(config.destinations);
  const [readers, setReaders] = useState(config.readers);
  const [discovery, setDiscovery] = useState<Discovery>();
  return (
    <>
      <HomeAssistantPanel home={config.home} send={send} onDiscover={setDiscovery} />
      <ResourcePanel title="Playback destinations" label="Destination" path="playback-destinations"
        items={destinations} setItems={setDestinations} send={send}
        form={(value, busy, onSave) => <DestinationForm value={value} busy={busy} onSave={onSave} entityIds={discovery?.entity_ids} />} />
      <ResourcePanel title="Readers" label="Reader" path="readers"
        items={readers} setItems={setReaders} send={send}
        form={(value, busy, onSave) => <ReaderForm value={value} busy={busy} onSave={onSave} destinations={destinations} devices={discovery?.devices} />} />
    </>
  );
}

export function SettingsPage({ request = fetch }: { request?: typeof fetch }) {
  const [configuration, setConfiguration] = useState<Configuration>();
  const [error, setError] = useState(false);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    const send = makeTransport(request);
    const { signal } = controller;
    Promise.all([
      send<HomeAssistant>("settings", { signal }), send<Destination[]>("playback-destinations", { signal }),
      send<Reader[]>("readers", { signal }),
    ]).then(([home, destinations, readers]) => {
      if (!signal.aborted) setConfiguration({ home, destinations, readers });
    }).catch(() => {
      if (!signal.aborted) setError(true);
    });
    return () => controller.abort();
  }, [request, attempt]);

  return (
    <Page title="Settings">
      {error ? (
        <>
          <Feedback tone="error">Could not load settings.</Feedback>
          <div><Button onClick={() => { setError(false); setAttempt((value) => value + 1); }}>Retry</Button></div>
        </>
      ) : configuration ? (
        <ConfigurationPanels config={configuration} send={makeTransport(request)} />
      ) : <Loading label="Loading settings" />}
    </Page>
  );
}
