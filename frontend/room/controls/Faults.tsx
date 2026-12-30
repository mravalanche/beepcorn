// SPDX-License-Identifier: AGPL-3.0-only
import { useState } from "react";
import { Button, SelectField, StatusLabel, TextField } from "../../src/ui";
import type { Command, Controls, Snapshot } from "../client";

type Rule = Extract<Command, { op: "fault" }>;

// Keep target capabilities aligned with scenario._allowed, including the
// distinction between physical reader faults and HA delivery faults.
const operations: Record<string, string[]> = {
  reader: ["scan", "read", "report", "removed", "write", "readback", "cue", "feedback", "connect"],
  shield: ["wake_player", "launch_plex", "network", "ready", "home", "observe", "state"],
  tv: ["wake_tv", "select_input", "off", "observe", "snapshot", "start", "end", "autoplay", "state", "profile", "progress", "visibility"],
  ha: ["connect", "subscribe", "snapshot", "state", "service", "scan", "removed", "cue"],
  plex: ["discover", "identity", "pin", "libraries", "catalogue", "poster", "refresh", "profile", "visibility", "progress", "start", "observe", "end"],
};

function conflicts(kind: string, on: string, phase: Rule["phase"]): NonNullable<Rule["conflict"]>[] {
  if (["select_input", "state", "ready"].includes(on)) return ["wrong_input"];
  if (kind !== "shield" && (on === "observe" || (on === "start" && phase === "observation"))) {
    return ["wrong_player", "wrong_profile", "wrong_item"];
  }
  return [];
}

function effects(kind: string, on: string, phase: Rule["phase"]) {
  if (on === "autoplay") return ["fail"] as const;
  if (kind === "reader" && ["read", "connect"].includes(on)) return ["fail", "drop", "corrupt"] as const;
  const options: Rule["effect"][] = ["fail", "delay", "drop", "disconnect", "stale", "corrupt", "reorder", "barrier"];
  if (["scan", "report", "removed", "readback", "end"].includes(on)
    || (kind === "ha" && on === "state") || (kind !== "shield" && on === "observe")
    || (on === "start" && phase === "observation") || (on === "write" && phase !== "before")) {
    options.push("duplicate");
  }
  if (conflicts(kind, on, phase).length) options.push("conflict");
  return options;
}

export function words(value: string) {
  return value.replaceAll("_", " ");
}

export function Faults({ view, disabled, send }: Controls & { view: Snapshot }) {
  const actors = view.actors.filter(actor => operations[actor.kind]);
  const [subject, setSubject] = useState("ha");
  const [operation, setOperation] = useState("");
  const [phase, setPhase] = useState<Rule["phase"]>("before");
  const [choice, setChoice] = useState<Rule["effect"]>("fail");
  const [barrier, setBarrier] = useState("gate");
  const actor = actors.find(item => item.alias === subject) ?? actors[0];
  if (!actor) return <p>No fault controls available.</p>;
  const { kind, alias } = actor;
  const actions = operations[kind];
  const on = actions.includes(operation) ? operation : actions[0];
  const options: readonly Rule["effect"][] = effects(kind, on, phase);
  const effect = options.includes(choice) ? choice : options[0];

  return (
    <div className="room-group">
      <p>Rules affect future matching operations. Clear removes all rules for that device and operation.</p>
      <ul className="room-group">
        {view.projection.faults.map((fault, index) => <li className="room-line" key={index}>
          <span>{fault.target} · {fault.phase} {words(fault.on)} · {fault.effect}
            {fault.ms !== null && " " + fault.ms + " ms"} {fault.conflict && words(fault.conflict)}
            {fault.waiting ? <>
              <StatusLabel tone="pending">Waiting at barrier</StatusLabel>
              <small>Clear cancels the waiting command and removes all rules for {fault.target} · {words(fault.on)}.
                To continue the command, release the barrier by name instead.</small>
            </> : <small>From match {fault.occurrence} · {fault.seen} seen · {fault.remaining} {fault.remaining === 1 ? "hit" : "hits"} left</small>}
          </span>
          <Button variant={fault.waiting ? "danger" : "secondary"}
            aria-label={(fault.waiting ? "Cancel and clear " : "Clear ") + fault.target + " " + words(fault.on)}
            disabled={disabled} onClick={() => send(fault.target, { op: "clear", on: fault.on })}>
            {fault.waiting ? "Cancel and clear" : "Clear"}
          </Button>
        </li>)}
      </ul>
      <form className="room-group" onSubmit={event => {
        event.preventDefault();
        const values = new FormData(event.currentTarget);
        send(alias, {
          op: "fault", on, effect, phase, hits: effect === "barrier" ? 1 : Number(values.get("hits")),
          occurrence: Number(values.get("occurrence")),
          ...(values.get("ms") && { ms: Number(values.get("ms")) }),
          ...(values.get("ttl") && { ttl_ms: Number(values.get("ttl")) }),
          ...(effect === "barrier" && { barrier }),
          ...(effect === "conflict" && { conflict: values.get("conflict") as Rule["conflict"] }),
        });
      }}>
        <SelectField label="Fault target" value={alias} onChange={event => setSubject(event.target.value)}>
          {actors.map(item => <option key={item.alias}>{item.alias}</option>)}
        </SelectField>
        <div className="room-pair">
          <SelectField label="Operation" value={on} onChange={event => setOperation(event.target.value)}>
            {actions.map(action => <option key={action} value={action}>{words(action)}</option>)}
          </SelectField>
          <SelectField label="Phase" value={phase} onChange={event => setPhase(event.target.value as Rule["phase"])}>
            <option value="before">Before</option>
            <option value="after">After</option>
            <option value="observation">Observation</option>
          </SelectField>
        </div>
        <SelectField label="Effect" value={effect} onChange={event => setChoice(event.target.value as Rule["effect"])}>
          {options.map(value => <option key={value}>{value}</option>)}
        </SelectField>
        {effect === "conflict" && <SelectField label="Conflict" name="conflict">
          {conflicts(kind, on, phase).map(value => <option key={value} value={value}>{words(value)}</option>)}
        </SelectField>}
        {(effect === "delay" || effect === "reorder") &&
          <TextField label="Latency (ms)" type="number" name="ms" min={1} max={604800000} required defaultValue={1000} />}
        <div className="room-pair">
          <TextField label="First match" type="number" name="occurrence" min={1} max={50000} required defaultValue={1} />
          {effect !== "barrier" &&
            <TextField label="Hits" type="number" name="hits" min={1} max={50000} required defaultValue={1} />}
        </div>
        <TextField label="Expire after (ms, optional)" type="number" name="ttl" min={1} max={604800000} />
        {effect === "barrier" && <TextField label="Barrier name" required pattern="[a-z][a-z0-9\-]{0,31}"
          value={barrier} onChange={event => setBarrier(event.target.value)} />}
        <Button disabled={disabled} type="submit">Add fault</Button>
      </form>
      <form className="room-group" onSubmit={event => {
        event.preventDefault();
        send("app", { op: "release", barrier });
      }}>
        <TextField label="Barrier to release" required pattern="[a-z][a-z0-9\-]{0,31}"
          value={barrier} onChange={event => setBarrier(event.target.value)} />
        <Button disabled={disabled} type="submit" variant="secondary">Release barrier</Button>
      </form>
    </div>
  );
}
