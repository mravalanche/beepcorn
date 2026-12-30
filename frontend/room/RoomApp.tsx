// SPDX-License-Identifier: AGPL-3.0-only
import { useCallback, useEffect, useState } from "react";
import { Loading } from "../src/ui";
import { Dashboard } from "./Dashboard";
import { Access } from "./Access";
import { RoomShell } from "./RoomShell";
import { roomSession } from "./session";

export function RoomApp() {
  const [csrf, setCsrf] = useState<string | null>();
  useEffect(() => {
    const controller = new AbortController();
    roomSession(AbortSignal.any([controller.signal, AbortSignal.timeout(10000)])).then(
      (token) => { if (!controller.signal.aborted) setCsrf(token); },
      () => { if (!controller.signal.aborted) setCsrf(null); },
    );
    return () => controller.abort();
  }, []);

  async function unlock(code: string) {
    setCsrf(await roomSession(AbortSignal.timeout(10000), code));
  }

  const lock = useCallback(() => setCsrf(null), []);
  if (csrf) return <Dashboard csrf={csrf} lock={lock} />;
  return (
    <RoomShell connection={csrf === undefined ? "connecting" : "locked"}>
      {csrf === undefined ? <Loading label="Checking room access" /> : <Access onUnlock={unlock} />}
    </RoomShell>
  );
}
