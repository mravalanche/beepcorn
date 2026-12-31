// SPDX-License-Identifier: AGPL-3.0-only
import { useState } from "react";
import type { Send } from "../api";
import { Button, Feedback, Loading, StatusLabel } from "../ui";

type Mapping = { id: string; name: string };
type Report = {
  connected: boolean;
  destinations: Record<string, string[]>;
  readers: Record<string, string[]>;
};

function Results({ label, items, reasons }: {
  label: string; items: Mapping[]; reasons: Record<string, string[]>;
}) {
  if (!items.length) return null;
  return <ul aria-label={label} className="grid gap-3">
    {items.map(({ id, name }) => {
      const issues = reasons[id] ?? ["Check this saved configuration again after Home Assistant reconnects."];
      return <li key={id}>
        <strong>{name}</strong> <StatusLabel tone={issues.length ? "pending" : "ready"}>
          {issues.length ? "Check settings" : "Checks passed"}
        </StatusLabel>
        {issues.map((issue) => <p key={issue}>{issue}</p>)}
      </li>;
    })}
  </ul>;
}

export function Readiness({ send, destinations, readers }: {
  send: Send; destinations: Mapping[]; readers: Mapping[];
}) {
  const [state, setState] = useState<Report | "loading" | "error">();
  async function check() {
    setState("loading");
    try {
      setState(await send<Report>("settings/home-assistant/readiness"));
    } catch {
      setState("error");
    }
  }

  return <>
    <p>Check saved destinations and readers without waking a device or playing anything.</p>
    {destinations.length > 0 && <Feedback tone="pending">
      Home Assistant playback needs a matching Plex session to verify the active profile.
      An idle client cannot currently provide that evidence. Series playback is blocked until the player’s autoplay limits are verified.
    </Feedback>}
    <div><Button variant="secondary" disabled={state === "loading"} onClick={check}>Check readiness</Button></div>
    {state === "loading" ? <Loading label="Checking saved devices" />
      : state === "error" ? <Feedback tone="error">Could not check readiness. Try again.</Feedback>
        : state && (state.connected ? <div role="status" className="grid gap-3">
          <Results label="Destination checks" items={destinations} reasons={state.destinations} />
          <Results label="Reader checks" items={readers} reasons={state.readers} />
        </div> : <Feedback tone="pending">
          {Object.values({ ...state.destinations, ...state.readers }).flat()[0]
            ?? "Device readiness is unavailable. Check the saved connection and try again."}
        </Feedback>)}
  </>;
}
