// SPDX-License-Identifier: AGPL-3.0-only
import type { Meta, StoryObj } from "@storybook/react-vite";
import { ThemeProvider, type Theme } from "../src/theme";
import { RoomShell } from "./RoomShell";
import { Workspace } from "./Dashboard";
import { example } from "./controls/sample";
import { useState } from "react";

const meta = { title: "Virtual Living Room/Dashboard", parameters: { layout: "fullscreen" } } satisfies Meta;
export default meta;

function Showcase({ theme }: { theme: Theme }) {
  const [last, setLast] = useState("");
  return (
    <ThemeProvider initialPreference={theme}>
      <RoomShell connection="online">
        <Workspace view={example} disabled={false} send={(target, command) => setLast(target + " · " + command.op)} />
        {last && <p role="status">Example action · {last}</p>}
      </RoomShell>
    </ThemeProvider>
  );
}

export const Light: StoryObj<typeof meta> = { render: () => <Showcase theme="light" /> };
export const Dark: StoryObj<typeof meta> = { render: () => <Showcase theme="dark" /> };
