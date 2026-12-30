// SPDX-License-Identifier: AGPL-3.0-only
import { type ReactNode } from "react";
import { ThemePicker } from "../src/theme";
import { AppShell, PageHeader, StatusLabel, type StatusTone } from "../src/ui";
import "./shell.css";

const connections = {
  locked: ["Locked", "neutral"],
  connecting: ["Connecting", "pending"],
  online: ["Connected", "ready"],
  offline: ["Disconnected", "error"],
} satisfies Record<string, [string, StatusTone]>;

export type Connection = keyof typeof connections;

export function RoomShell({ connection, actions, children }: {
  connection: Connection;
  actions?: ReactNode;
  children: ReactNode;
}) {
  const [label, tone] = connections[connection];
  return (
    <AppShell showNavigation={false} tools={<ThemePicker />}>
      <div className="room-workspace">
        <PageHeader
          title="Virtual Living Room"
          actions={(
            <>
              <span className="room-banner">Simulation</span>
              <StatusLabel tone={tone}>{label}</StatusLabel>
              {actions}
            </>
          )}
        />
        {children}
      </div>
    </AppShell>
  );
}
