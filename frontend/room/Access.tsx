// SPDX-License-Identifier: AGPL-3.0-only
import { useState, type FormEvent } from "react";
import { Button, Feedback, TextField } from "../src/ui";

export function Access({ onUnlock }: { onUnlock: (code: string) => Promise<void> }) {
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const code = String(new FormData(form).get("code") ?? "").trim();
    if (!code || busy) return;
    form.reset();
    setFailed(false);
    setBusy(true);
    try {
      await onUnlock(code);
    } catch {
      setFailed(true);
      form.querySelector("input")?.focus();
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="room-access">
      <form className="ui-panel" onSubmit={submit}>
        <h2>Unlock the controls</h2>
        <p>Use fictional cards and devices here. Get a one-time room code from the project directory.</p>
        <code>./scripts/living-room access</code>
        <TextField
          label="Room code" type="password" name="code" required maxLength={256}
          autoComplete="off" pattern=".*\S.*" readOnly={busy}
          hint="Keep your Beepcorn setup secret and household passwords out of this field."
        />
        {failed && <Feedback tone="error">Couldn’t unlock the room. Check the local service and get a fresh code.</Feedback>}
        <Button type="submit" disabled={busy}>{busy ? "Unlocking…" : "Unlock room"}</Button>
      </form>
      <a className="room-household" href="/" target="_blank" rel="noopener noreferrer">
        Open Beepcorn in a new tab
      </a>
    </div>
  );
}
