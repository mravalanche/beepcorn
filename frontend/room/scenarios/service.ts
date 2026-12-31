// SPDX-License-Identifier: AGPL-3.0-only
import { useCallback, useEffect, useRef, useState } from "react";
import { RoomError } from "../client";

export type Preview = {
  name: string;
  fixture: string;
  seed: number;
  steps: number;
  duration_ms: number;
  household: number;
  faults: number;
  assertions: number;
  restart: boolean;
  reset: true;
};

export type ScenarioStatus = {
  revision: number;
  presets: readonly Preview[];
  recording: { active: boolean; name: string | null; steps: number; incomplete: string | null };
  selected: Preview | null;
  index: number;
  replaying: boolean;
  complete: boolean;
  failure: string | null;
  divergence: { step: number; seed: number; command: string; expected: string; actual: string } | null;
};

export type Change =
  | { op: "import"; file: File }
  | { op: "select" | "record"; name: string }
  | { op: "expect"; metric: string; equals: boolean | number | string | null }
  | { op: "begin"; confirm: true; revision: number }
  | { op: "export"; revision: number }
  | { op: "stop" | "step" | "run" | "abort" };

const base = "/room/api/v1/scenarios";
const maximum = 1 << 20;

export async function scenarioRequest(csrf: string, signal: AbortSignal, action?: Change): Promise<ScenarioStatus | undefined> {
  const url = action?.op === "export" ? base + "/export?revision=" + action.revision
    : action ? base + "/" + action.op : base;
  const init: RequestInit = {
    credentials: "same-origin", cache: "no-store", redirect: "error",
    signal: AbortSignal.any([signal, AbortSignal.timeout(45000)]),
  };
  if (action && action.op !== "export") {
    if (action.op === "import" && (action.file.size > maximum || !action.file.size)) throw new RoomError(413);
    const { op, ...payload } = action;
    init.method = "POST";
    init.headers = { "Content-Type": "application/json", "X-Beepcorn-Request": "1", "X-Room-CSRF": csrf };
    // Preserve duplicate keys for the strict server-side parser to reject.
    init.body = op === "import" ? action.file : JSON.stringify(payload);
  }
  const response = await fetch(url, init);
  if (!response.ok) throw new RoomError(response.status);
  if (action?.op !== "export") return response.json();
  const blob = await response.blob();
  if (blob.size > maximum || !blob.size || !blob.type.startsWith("application/json")) throw new RoomError(502);
  const link = document.createElement("a");
  link.download = "beepcorn-scenario.json";
  link.href = URL.createObjectURL(blob);
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 60000);
}

function guidance(change?: Change) {
  switch (change?.op) {
    case "begin": return "Replay could not begin. Refresh scenarios and review the current selection before confirming.";
    case "record": return "Recording needs a fresh, paused fixture. Reset the room before making a new recording.";
    case "import": return "Import rejected. Use a version 1 scenario up to 1 MiB with unique keys and supported actions.";
    case "expect": return "Check that the expectation matches this fixture and recording is active.";
    case "export": return "The scenario could not be downloaded. Refresh scenarios and check the selected recording is complete.";
    default: return "The scenario status could not be confirmed. Refresh before doing anything else.";
  }
}

export function useScenarios(csrf: string, lock: () => void, sequence?: number) {
  const [status, setStatus] = useState<ScenarioStatus>();
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const active = useRef<{ controller: AbortController; mutation: boolean } | undefined>(undefined);

  const run = useCallback(async (action?: Change) => {
    if (active.current?.mutation) return;
    active.current?.controller.abort();
    const controller = new AbortController();
    active.current = { controller, mutation: !!action };
    if (action) setBusy(true);
    setNotice("");
    try {
      const next = await scenarioRequest(csrf, controller.signal, action);
      if (next && !controller.signal.aborted) setStatus(next);
    } catch (error) {
      if (controller.signal.aborted) return;
      if (error instanceof RoomError && [401, 403].includes(error.status)) lock();
      else setNotice(guidance(action));
    } finally {
      if (active.current?.controller === controller) {
        active.current = undefined;
        setBusy(false);
      }
    }
  }, [csrf, lock]);
  useEffect(() => {
    void run();
    return () => {
      active.current?.controller.abort();
      active.current = undefined;
    };
  }, [run]);
  useEffect(() => {
    if (!status?.recording.active || notice) return;
    const refresh = setTimeout(() => void run(), 200);
    return () => clearTimeout(refresh);
  }, [status?.recording.active, sequence, notice, run]);
  return { status, busy, notice, run };
}

export type WorkbenchModel = ReturnType<typeof useScenarios>;
