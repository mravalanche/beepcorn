// SPDX-License-Identifier: AGPL-3.0-only
import { useEffect, useState } from "react";
import { Feedback, Loading } from "../src/ui";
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

  return (
    <RoomShell connection={csrf === undefined ? "connecting" : csrf ? "online" : "locked"}>
      {csrf === undefined ? <Loading label="Checking room access" /> : csrf ? (
        <Feedback tone="ready">Room unlocked. Open Beepcorn in a second tab to set up the household.</Feedback>
      ) : <Access onUnlock={unlock} />}
    </RoomShell>
  );
}
