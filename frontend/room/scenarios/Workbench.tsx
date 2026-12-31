// SPDX-License-Identifier: AGPL-3.0-only
import { useState } from "react";
import { Button, Dialog, Feedback, Loading, SelectField, TextField } from "../../src/ui";
import { timestamp } from "../controls/RunControls";
import type { Preview, WorkbenchModel } from "./service";

function Summary({ scenario }: { scenario: Preview }) {
  return (
    <div className="room-group">
      <h3>{scenario.name}</h3>
      <dl className="room-facts">
        <dt>Fixture</dt><dd>{scenario.fixture} · Seed {scenario.seed}</dd>
        <dt>Duration</dt><dd>{timestamp(scenario.duration_ms)}</dd>
        <dt>Steps</dt><dd>{scenario.steps} · {scenario.household} household actions</dd>
        <dt>Checks</dt><dd>{scenario.assertions} · {scenario.faults} faults</dd>
        <dt>Restart</dt><dd>{scenario.restart ? "Yes" : "No"}</dd>
      </dl>
    </div>
  );
}

const checks = {
  owned: "Beepcorn controls playback",
  power: "TV is on",
  single_item: "Player supports single items",
  starts: "Total starts",
  start_attempts: "Start attempts",
  position_ms: "Position (ms)",
};

function Expectation({ model, disabled }: { model: WorkbenchModel; disabled: boolean }) {
  const [metric, setMetric] = useState("owned");
  const numeric = ["starts", "start_attempts", "position_ms"].includes(metric);
  return (
    <form className="room-group" onSubmit={event => {
      event.preventDefault();
      const values = new FormData(event.currentTarget);
      const value = values.get("value");
      void model.run({
        op: "expect", metric: values.get("room") + "." + metric,
        equals: numeric ? Number(value) : value === "true",
      });
    }}>
      <SelectField label="Check room" name="room">
        <option value="lounge">Lounge</option><option value="study">Study</option>
      </SelectField>
      <SelectField label="Expectation" value={metric} onChange={event => setMetric(event.target.value)}>
        {Object.entries(checks).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
      </SelectField>
      {numeric ?
        <TextField label="Expected value" name="value" type="number" required defaultValue={0} min={0} max={604800000} /> :
        <SelectField label="Expected value" name="value"><option value="true">Yes</option><option value="false">No</option></SelectField>}
      <Button variant="secondary" type="submit" disabled={disabled}>Add expectation</Button>
    </form>
  );
}

export function Workbench({ model, disabled }: { model: WorkbenchModel; disabled: boolean }) {
  const [confirm, setConfirm] = useState<{ revision: number; scenario: Preview }>();
  const { status, run, busy, notice } = model;
  const blocked = busy || disabled;
  const recorded = status?.recording;
  const selected = status?.selected;
  const divergence = status?.divergence;
  return (
    <details open={status?.replaying || status?.complete || !!status?.failure || undefined}>
      <summary>Scenarios and recordings</summary>
      <div className="room-group">
        {notice && <Feedback tone="error">{notice}</Feedback>}
        {busy && <Loading label="Updating scenario…" />}
        {!status && !notice && <Loading label="Checking scenarios…" />}
        <Button variant="quiet" disabled={blocked} onClick={() => void run()}>Refresh scenarios</Button>
        {status && !status.replaying && !recorded?.active && <>
          <form className="room-group" onSubmit={event => {
            event.preventDefault();
            void run({ op: "select", name: String(new FormData(event.currentTarget).get("preset")) });
          }}>
            <SelectField label="Scenario preset" name="preset" required>
              {status.presets.map(item => <option key={item.name} value={item.name}>{item.name}</option>)}
            </SelectField>
            <Button variant="secondary" disabled={blocked || !status.presets.length} type="submit">Preview preset</Button>
          </form>
          <TextField type="file" accept=".json,application/json" label="Import scenario" disabled={blocked}
            hint="Version 1 JSON up to 1 MiB. Review the impact before replay."
            onChange={event => {
              const file = event.target.files?.[0];
              event.target.value = "";
              if (file) void run({ op: "import", file });
            }} />
          <form className="room-group" onSubmit={event => {
            event.preventDefault();
            void run({ op: "record", name: String(new FormData(event.currentTarget).get("name")) });
          }}>
            <TextField label="Recording name" name="name" required pattern="[a-z][a-z0-9\-]{0,31}"
              defaultValue="movie-night" maxLength={32}
              hint="Use a fresh paused fixture. Start with a lower-case letter, then use letters, digits or hyphens." />
            <Button variant="secondary" disabled={blocked} type="submit">Record scenario</Button>
          </form>
        </>}
        {recorded?.name && <p>{recorded.active ? "Recording" : "Recorded"} · {recorded.name} · {recorded.steps} steps</p>}
        {recorded?.incomplete && <Feedback tone="error">
          Incomplete recording. {recorded.incomplete} Try the family fixture and its local posters.
        </Feedback>}
        {recorded?.active && <>
          <Expectation model={model} disabled={blocked} />
          <Button disabled={blocked} onClick={() => void run({ op: "stop" })}>Stop recording</Button>
        </>}
        {selected && !recorded?.active && <>
          <Summary scenario={selected} />
          {status?.complete && !divergence && !status.failure && <Feedback tone="ready">Replay complete.</Feedback>}
          {status?.failure && <Feedback tone="error">Replay failed. {status.failure}</Feedback>}
          {divergence && <section className="room-group" aria-label="First divergence">
            <h3>First divergence · Step {divergence.step}</h3>
            <p>Seed {divergence.seed}</p>
            <p>Expected {divergence.expected}</p>
            <p>Observed {divergence.actual}</p>
            <code>{divergence.command}</code>
          </section>}
          {status?.replaying ? <>
            <p>Step {status.index} of {selected.steps}</p>
            <div className="ui-page-actions">
              <Button variant="secondary" disabled={blocked} onClick={() => void run({ op: "step" })}>Step once</Button>
              <Button disabled={blocked} onClick={() => void run({ op: "run" })}>Run remaining steps</Button>
              <Button variant="quiet" disabled={blocked} onClick={() => void run({ op: "abort" })}>Abort replay</Button>
            </div>
          </> : <>
            <Button variant="secondary" disabled={blocked} onClick={() => void run({ op: "export", revision: status.revision })}>Download scenario</Button>
            <Button disabled={blocked} onClick={() => setConfirm({ revision: status.revision, scenario: selected })}>Replay from start…</Button>
            {confirm && <Dialog title="Reset and replay?" open onClose={() => setConfirm(undefined)}
              actions={<Button variant="danger" disabled={blocked || confirm.revision !== status.revision} onClick={() => {
                setConfirm(undefined);
                void run({ op: "begin", confirm: true, revision: confirm.revision });
              }}>Reset for replay</Button>}>
              <p>Replace the simulated household with {confirm.scenario.fixture} and erase its current state.
                Get a fresh room code after reset, then step through the scenario or run it.</p>
              <Summary scenario={confirm.scenario} />
              {confirm.revision !== status.revision && <Feedback tone="error">
                The selection changed. Close this dialog and review the new scenario.
              </Feedback>}
            </Dialog>}
          </>}
        </>}
      </div>
    </details>
  );
}
