// SPDX-License-Identifier: AGPL-3.0-only
import { PlaybackPreferences } from "../playback/Preferences";
import { type FormEvent, type ReactNode, useEffect, useId, useState } from "react";
import { Button, CheckboxField, Feedback, Loading, Page, SelectField, TextField } from "../ui";
import { Readiness } from "./Readiness";
import { PlexWizard } from "./PlexWizard";
import { makeTransport, write, type Send } from "../api";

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
  remote_entity_id: string | null;
  plex_entity_id: string | null;
  scan_entity_id: string | null;
};

type Reader = {
  id: string;
  name: string;
  ha_device_id: string;
  apollo_verified: boolean;
  role: "programming" | "playback" | "both";
  destination_id: string | null;
  plex_profile_id: string | null;
};

type Configuration = { home: HomeAssistant; destinations: Destination[]; readers: Reader[] };
type Discovery = { devices: { id: string; name: string }[]; entity_ids: string[] };
type Notice = { text: string; error?: boolean };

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

  const needsToken = addressChanged && saved.home_assistant_token_configured && !clearToken && !token;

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
          hint={urlLock ? `Locked by ${urlLock}` : needsToken
            ? tokenLock ? "Set the URL alongside the token in the environment." : "Enter or remove the token before changing the URL."
            : undefined} />
        <TextField label="Home Assistant token" type="password" autoComplete="new-password" value={token}
          disabled={busy || Boolean(tokenLock) || clearToken} onChange={(event) => setToken(event.target.value)}
          hint={tokenLock ? `Locked by ${tokenLock}` : saved.home_assistant_token_configured ? "A token is saved." : "No token is saved."} />
        {saved.home_assistant_token_configured && !tokenLock && (
          <CheckboxField label="Remove saved token" checked={clearToken} disabled={busy}
            onChange={(event) => setClearToken(event.target.checked)} />
        )}
        <div className="ui-page-actions">
          <Button type="submit" disabled={busy || needsToken || !(addressChanged || (!tokenLock && (token || clearToken)))}>Save connection settings</Button>
          <Button variant="secondary" disabled={busy || !saved.home_assistant_url || !saved.home_assistant_token_configured}
            onClick={check}>Check saved connection</Button>
        </div>
      </form>
      <Message notice={notice} />
      <p>Check the saved connection for device and entity suggestions. Choose each role explicitly.
        A connection alone cannot confirm playback control.</p>
    </Panel>
  );
}

const destinationFields = [
  ["name", "Destination name", undefined],
  ["tv_entity_id", "Television entity ID", "The entity that switches the TV on and off."],
  ["input_entity_id", "Input entity ID", "Use the TV entity again if it also selects the source."],
  ["input_source", "Input source", "Match the source name in Home Assistant exactly."],
  ["player_entity_id", "Player entity ID", "The Android TV Remote media_player for the Shield or Google TV."],
  ["remote_entity_id", "Android TV remote entity ID", "Optional. Returning home needs the remote from the same Android TV device."],
  ["plex_entity_id", "Plex client entity ID", "The Plex integration’s media_player for this device. Only this entity receives titles."],
  ["scan_entity_id", "Scan clients button ID (optional)", "The Plex server’s button to discover clients after launch."],
] as const;

const roleDomains = {
  remote_entity_id: "remote",
  plex_entity_id: "media_player",
  scan_entity_id: "button",
} as const;

function DestinationForm({ value, busy, onSave, entityIds = [] }: {
  value?: Destination; busy: boolean; onSave: (body: object) => void; entityIds?: string[];
}) {
  const suggestions = useId();
  const [issue, setIssue] = useState<{ name: string; text: string }>();
  const groups = {
    media: entityIds.filter((id) => /^(media_player|select|switch)\./.test(id)),
    remote: entityIds.filter((id) => id.startsWith("remote.")),
    button: entityIds.filter((id) => id.startsWith("button.")),
  };
  return (
    <form className="grid gap-4" onChange={() => setIssue(undefined)} onSubmit={(event) => {
      event.preventDefault();
      const data = new FormData(event.currentTarget);
      const body = Object.fromEntries(Array.from(data, ([name, raw]) => [name, String(raw).trim() || null]));
      for (const [name, domain] of Object.entries(roleDomains)) {
        const entity = body[name];
        if (entity && !entity.startsWith(domain + ".")) {
          setIssue({ name, text: `Choose an entity beginning with ${domain}.` });
          return;
        }
      }
      if (body.plex_entity_id && [body.player_entity_id, body.input_entity_id, body.tv_entity_id].includes(body.plex_entity_id)) {
        setIssue({ name: "plex_entity_id", text: "Choose a separate Plex client for this player." });
        return;
      }
      onSave(body);
    }}>
      <p>Choose a separate Plex client for playback. You can save a partial setup and add missing IDs later.</p>
      {destinationFields.map(([name, label, hint]) => {
        const group = name === "remote_entity_id" ? "remote" : name === "scan_entity_id" ? "button" : "media";
        return <TextField key={name} name={name} label={label} hint={hint} defaultValue={value?.[name] ?? ""}
          required={!(name in roleDomains)} disabled={busy} autoCapitalize="none" spellCheck={false}
          error={issue?.name === name ? issue.text : undefined}
          list={name.endsWith("_entity_id") && groups[group].length ? suggestions + group : undefined} />;
      })}
      {Object.entries(groups).map(([group, ids]) => ids.length > 0 && (
        <datalist key={group} id={suggestions + group}>
          {ids.map((entity) => <option key={entity} value={entity} />)}
        </datalist>
      ))}
      <div><Button type="submit" disabled={busy}>Save destination</Button></div>
      {value && !value.plex_entity_id &&
        <Feedback tone="pending">This saved destination still needs a Plex client for Home Assistant playback.</Feedback>}
    </form>
  );
}

function ReaderForm({ value, busy, destinations, onSave, devices = [] }: {
  value?: Reader; busy: boolean; destinations: Destination[]; onSave: (body: object) => void;
  devices?: Discovery["devices"];
}) {
  const [verified, setVerified] = useState(value?.apollo_verified ?? false);
  const [role, setRole] = useState<Reader["role"]>(value?.role ?? "programming");
  const suggestions = useId();
  return (
    <form className="grid gap-4" onSubmit={(event) => {
      event.preventDefault();
      onSave({
        ...Object.fromEntries(new FormData(event.currentTarget)),
        ...(verified || value?.apollo_verified ? { apollo_verified: verified } : {}),
      });
    }}>
      <TextField label="Reader name" name="name" defaultValue={value?.name} required disabled={busy} />
      <TextField label="Home Assistant device ID" name="ha_device_id" defaultValue={value?.ha_device_id} required disabled={busy}
        list={devices.length > 0 ? suggestions : undefined} onChange={() => setVerified(false)}
        hint="Use the device that sends the Home Assistant tag scan. For an iPhone, choose its Companion app device."
        autoCapitalize="none" spellCheck={false} />
      {devices.length > 0 && (
        <datalist id={suggestions}>
          {devices.map((device) => <option key={device.id} value={device.id} label={device.name} />)}
        </datalist>
      )}
      <CheckboxField label="I have verified this Apollo reader on the physical device" checked={verified}
        disabled={busy} onChange={(event) => setVerified(event.target.checked)}
        hint="Enables supported presence, writes and feedback. Leave this off for phones and untested readers." />
      <SelectField label="Reader role" name="role" value={role} disabled={busy}
        onChange={(event) => setRole(event.target.value as Reader["role"])}>
        <option value="programming">Programming only</option>
        <option value="playback">Playback only</option>
        <option value="both">Programming and playback</option>
      </SelectField>
      <p>On iPhone, tap the NFC notification to send a scan. A phone cannot report removal, pair on its own
        or interrupt playback. Starts from idle are blocked when Plex cannot verify the active profile.</p>
      {role !== "programming" && (
        <>
          <SelectField label="Playback destination" name="destination_id" defaultValue={value?.destination_id ?? ""} required disabled={busy}>
            <option value="">Choose a destination</option>
            {destinations.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
          </SelectField>
          <TextField label="Plex profile ID" name="plex_profile_id" defaultValue={value?.plex_profile_id ?? ""} required disabled={busy}
            hint="Use the signed-in account ID in Plex setup. Select the same profile on the player. Beepcorn must be able to verify it." />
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

function ConfigurationPanels({ config, request }: { config: Configuration; request: typeof fetch }) {
  const send = makeTransport(request);
  const [destinations, setDestinations] = useState(config.destinations);
  const [readers, setReaders] = useState(config.readers);
  const [discovery, setDiscovery] = useState<Discovery>();
  const [revision, setRevision] = useState(0);
  const invalidate = () => setRevision((previous) => previous + 1);
  return (
    <>
      <PlexWizard request={request} onSaved={invalidate} />
      <HomeAssistantPanel home={config.home} send={send} onDiscover={(items) => { setDiscovery(items); invalidate(); }} />
      <ResourcePanel title="Playback destinations" label="Destination" path="playback-destinations"
        items={destinations} setItems={(items) => { setDestinations(items); invalidate(); }} send={send}
        form={(value, busy, onSave) => <DestinationForm value={value} busy={busy} onSave={onSave} entityIds={discovery?.entity_ids} />} />
      <ResourcePanel title="Readers" label="Reader" path="readers"
        items={readers} setItems={(items) => { setReaders(items); invalidate(); }} send={send}
        form={(value, busy, onSave) => <ReaderForm value={value} busy={busy} onSave={onSave} destinations={destinations} devices={discovery?.devices} />} />
      {(destinations.length > 0 || readers.length > 0) && <Panel title="Device readiness">
        <Readiness key={revision} send={send} destinations={destinations} readers={readers} />
      </Panel>}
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
        <>
          <ConfigurationPanels config={configuration} request={request} />
          <PlaybackPreferences request={request} />
        </>
      ) : <Loading label="Loading settings" />}
    </Page>
  );
}
