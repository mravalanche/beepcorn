// SPDX-License-Identifier: AGPL-3.0-only
import { useEffect, useRef, useState } from "react";
import { observe, RoomError, submit, type Command, type Snapshot } from "./client";
import type { Connection } from "./RoomShell";

function advice(error: unknown) {
  if (error instanceof RoomError) {
    if (error.status === 409) return "This control changed in another tab. Check the latest state before trying again.";
    if (error.status === 422) return "That action isn’t available. Check the device, settings and values.";
    if (error.status === 429) return "Too many actions are waiting. Allow the room to catch up.";
  }
  return "No receipt arrived. The action may have happened. Check the room before repeating it.";
}

export function useRoom(csrf: string, lock: () => void) {
  const [view, setView] = useState<Snapshot>();
  const [connection, setConnection] = useState<Connection>("connecting");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [gap, setGap] = useState(false);
  const session = useRef<{ signal: AbortSignal; refresh: () => void; pending: boolean } | undefined>(undefined);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    const refresh = observe(signal,
      snapshot => {
        setView(snapshot);
        setConnection("online");
      },
      () => setConnection("offline"),
      lock,
      () => {
        setView(undefined);
        setConnection("connecting");
        setGap(true);
      },
    );
    session.current = { signal, refresh, pending: false };
    return () => controller.abort();
  }, [csrf, lock]);

  const disabled = connection !== "online" || busy;
  async function send(target: string, command: Command) {
    const current = session.current;
    if (!view || disabled || !current || current.signal.aborted || current.pending) return;
    current.pending = true;
    setBusy(true);
    setNotice("");
    try {
      await submit(view, csrf, target, command, current.signal);
    } catch (error) {
      if (current.signal.aborted) return;
      if (error instanceof RoomError && [401, 403].includes(error.status)) lock();
      else setNotice(advice(error));
    } finally {
      if (!current.signal.aborted) {
        current.pending = false;
        setBusy(false);
        current.refresh();
      }
    }
  }

  return {
    view, connection, busy, notice, gap, disabled, send,
    dismiss: () => { setNotice(""); setGap(false); },
    retry: () => session.current?.refresh(),
  };
}
