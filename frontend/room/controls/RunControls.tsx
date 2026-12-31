// SPDX-License-Identifier: AGPL-3.0-only
import { useState } from "react";
import { Button, Dialog, SelectField, TextField } from "../../src/ui";
import { type Controls, type Snapshot } from "../client";
import { duration } from "../scene/model";

const rates = [0, 1, 10, 60, 600] as const;

export function timestamp(ms: number) {
  return duration(ms) + "." + String(ms % 1000).padStart(3, "0");
}

export function RunControls({ view, disabled, send }: Controls & { view: Snapshot }) {
  const [dialog, setDialog] = useState<"time" | "reset" | "restart">();
  const [fixture, setFixture] = useState<Snapshot["fixture"]>("clean");
  function close() { setDialog(undefined); }
  return (
    <>
      <div role="group" aria-label="Virtual clock" className="room-clock">
        <Button variant="secondary" onClick={() => setDialog("time")} aria-label="Clock settings">
          <span>{timestamp(view.now_ms)}</span>
          <strong>{view.speed ? view.speed + "×" : "Paused"}</strong>
        </Button>
        <Button variant="secondary" disabled={disabled}
          onClick={() => send("clock", { op: "speed", value: view.speed ? 0 : 1 })}>
          {view.speed ? "Pause time" : "Run time"}
        </Button>
        <Button variant="secondary" disabled={disabled}
          onClick={() => send("clock", { op: "advance", ms: 5000 })}>+5 s</Button>
      </div>
      <Dialog title="Virtual clock" open={dialog === "time"} onClose={close}>
        <div className="room-group">
          <p className="room-timestamp">{timestamp(view.now_ms)} · {view.speed ? view.speed + "×" : "Paused"}</p>
          <SelectField label="Speed" value={view.speed} disabled={disabled} onChange={event => {
            const value = rates.find(rate => String(rate) === event.target.value);
            if (value !== undefined) send("clock", { op: "speed", value });
          }}>
            {rates.map(rate => <option value={rate} key={rate}>{rate ? rate + "×" : "Paused"}</option>)}
          </SelectField>
          <form className="room-group" onSubmit={event => {
            event.preventDefault();
            send("clock", { op: "advance", ms: Number(new FormData(event.currentTarget).get("ms")) });
          }}>
            <TextField label="Advance by (ms)" type="number" name="ms" min={1} max={604800000}
              required defaultValue={1000} disabled={disabled} />
            <div className="ui-page-actions">
              <Button disabled={disabled} type="submit">Advance</Button>
              <Button disabled={disabled} variant="secondary" onClick={() => send("clock", { op: "step" })}>Next event</Button>
            </div>
          </form>
          <p>Virtual time controls devices, playback and deadlines. Access expiry runs in real time.</p>
          <div className="ui-page-actions">
            <Button variant="secondary" disabled={disabled} onClick={() => setDialog("restart")}>Restart Beepcorn…</Button>
            <Button variant="secondary" disabled={disabled} onClick={() => setDialog("reset")}>Reset room…</Button>
          </div>
        </div>
      </Dialog>
      <Dialog title="Reset the simulation?" open={dialog === "reset"} onClose={close}
        actions={<Button variant="danger" disabled={disabled} onClick={() => {
          close();
          send("app", { op: "reset", fixture });
        }}>Reset room</Button>}>
        <div className="room-group">
          <p>This permanently erases the simulated household, cards, history and faults. All tabs need fresh access.</p>
          <SelectField label="Start again with" value={fixture}
            onChange={event => setFixture(event.target.value === "clean" ? "clean" : "family")}>
            <option value="clean">Clean installation</option>
            <option value="family">Fictional family</option>
          </SelectField>
        </div>
      </Dialog>
      <Dialog title="Restart Beepcorn?" open={dialog === "restart"} onClose={close}
        actions={<Button disabled={disabled} onClick={() => {
          close();
          send("app", { op: "restart_app" });
        }}>Restart Beepcorn</Button>}>
        <p>Saved settings and the room stay in place. Pending actions and control over playback end.
          Lift held cards before using them again.</p>
      </Dialog>
    </>
  );
}
