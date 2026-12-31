// SPDX-License-Identifier: AGPL-3.0-only
import { type FormEvent, useEffect, useState } from "react";
import { makeTransport, write } from "../api";
import { Button, CheckboxField, Feedback, Loading, SelectField, TextField } from "../ui";

export type Overrides = {
  film_start?: string | null;
  exhaustion?: string | null;
  episode_limit?: number | null;
};

type Preferences = {
  policy: Overrides;
  film_rescan: string;
  series_rescan: string;
  confirmation_seconds: number;
  end: { action: string; delay_seconds: number };
  feedback: boolean;
};

function PolicyFields({ kind, policy }: { kind?: "film" | "series"; policy: Overrides }) {
  const inherit = kind && <option value="">Use global setting</option>;
  return <>
    {kind !== "series" && <SelectField name="film_start" label="Start films" defaultValue={policy.film_start ?? ""}>
      {inherit}
      <option value="start">From the beginning</option>
      <option value="resume">Resume unfinished films</option>
    </SelectField>}
    {kind !== "film" && <>
      <TextField name="episode_limit" label="Episode limit" type="number" min={1} step={1}
        required={!kind} defaultValue={policy.episode_limit ?? ""}
        hint={kind ? "Leave blank to use the global limit." : "A resumed episode counts towards the limit."} />
      <SelectField name="exhaustion" label="When all episodes are watched" defaultValue={policy.exhaustion ?? ""}>
        {inherit}
        <option value="random">Choose at random</option>
        <option value="least_recently_watched">Play the least recently watched</option>
        <option value="stop">Stop</option>
      </SelectField>
    </>}
  </>;
}

function readPolicy(data: FormData, previous: Overrides) {
  return {
    film_start: data.has("film_start") ? data.get("film_start") || null : previous.film_start,
    exhaustion: data.has("exhaustion") ? data.get("exhaustion") || null : previous.exhaustion,
    episode_limit: data.has("episode_limit") ? Number(data.get("episode_limit")) || null : previous.episode_limit,
  };
}

function useSave(request: typeof fetch, path: string, method: string) {
  const [status, setStatus] = useState<"saving" | "saved" | "error">();
  async function save(body: object) {
    if (status === "saving") return;
    setStatus("saving");
    try {
      await makeTransport(request)(path, write(method, body));
      setStatus("saved");
    } catch {
      setStatus("error");
    }
  }
  const notice = status === "saved" ? <Feedback tone="ready">Playback preferences saved.</Feedback>
    : status === "error" ? <Feedback tone="error">Could not save playback preferences. Check the values and try again.</Feedback> : null;
  return { save, notice, busy: status === "saving", reset: () => setStatus(undefined) };
}

export function CardPreferences({ path, request, kind, policy }: {
  path: string; request: typeof fetch; kind: "film" | "series"; policy: Overrides;
}) {
  const { save, notice, busy, reset } = useSave(request, path, "PATCH");
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void save({ playback_overrides: readPolicy(new FormData(event.currentTarget), policy) });
  }
  return <form className="ui-panel" aria-label="Card playback" onSubmit={submit} onChange={reset}>
    <h2>Card playback</h2>
    <fieldset className="grid gap-4 min-w-0" disabled={busy}>
      <PolicyFields kind={kind} policy={policy} />
      <Button type="submit" variant="secondary">Save card playback</Button>
    </fieldset>
    {notice}
  </form>;
}

const path = "settings/playback";

export function PlaybackPreferences({ request }: { request: typeof fetch }) {
  const [prefs, setPrefs] = useState<Preferences>();
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const { save, notice, busy, reset } = useSave(request, path, "PUT");
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    makeTransport(request)<Preferences>(path, { signal }).then((value) => {
      if (!signal.aborted) setPrefs(value);
    }).catch(() => { if (!signal.aborted) setFailed(true); });
    return () => controller.abort();
  }, [request, attempt]);

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    void save({
      policy: readPolicy(data, {}),
      film_rescan: data.get("film_rescan"), series_rescan: data.get("series_rescan"),
      confirmation_seconds: Number(data.get("confirmation_seconds")),
      end: { action: data.get("action"), delay_seconds: Number(data.get("delay_seconds")) },
      feedback: data.has("feedback"),
    });
  }

  return <form className="ui-panel" aria-label="Playback defaults" onSubmit={submit} onChange={reset}>
    <h2>Playback defaults</h2>
    {failed ? <>
      <Feedback tone="error">Could not load playback preferences.</Feedback>
      <Button onClick={() => { setFailed(false); setAttempt(attempt + 1); }}>Retry playback settings</Button>
    </> : !prefs ? <Loading label="Loading playback preferences" /> :
      <fieldset className="grid gap-4 min-w-0" disabled={busy}>
        <PolicyFields policy={prefs.policy} />
        {(["film", "series"] as const).map((kind) => (
          <SelectField key={kind} label={kind === "film" ? "Tap the same film again" : "Tap the same series again"}
            name={kind + "_rescan"} defaultValue={prefs[`${kind}_rescan`]}>
            <option value="pause_resume">Pause or resume</option>
            <option value="ignore">Ignore</option>
            <option value="restart">Restart</option>
            {kind === "series" && <option value="next_episode">Next episode</option>}
          </SelectField>
        ))}
        <TextField type="number" label="Switch confirmation window (seconds)" name="confirmation_seconds"
          required min={1} max={300} defaultValue={prefs.confirmation_seconds}
          hint="Lift and tap the new card again within this time. For scan-only phones, use Play on… and confirm the switch on screen." />
        <SelectField label="After playback finishes" name="action" defaultValue={prefs.end.action}>
          <option value="leave">Leave Plex open</option>
          <option value="home">Return to the home screen</option>
          <option value="off">Switch off only if Beepcorn woke the TV</option>
        </SelectField>
        <TextField type="number" label="Delay before returning home or switching off (seconds)" name="delay_seconds"
          required min={0} max={86400} defaultValue={prefs.end.delay_seconds} />
        <CheckboxField label="Enable feedback on supported readers" name="feedback" defaultChecked={prefs.feedback} />
        <p>Saving cancels pending switches, automatic next episodes and end actions.</p>
        <Button type="submit">Save playback defaults</Button>
      </fieldset>}
    {notice}
  </form>;
}
