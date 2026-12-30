// SPDX-License-Identifier: AGPL-3.0-only
import type { Meta, StoryObj } from "@storybook/react-vite";
import { type Theme, ThemeProvider } from "../src/theme";
import { Access } from "./Access";
import { RoomShell } from "./RoomShell";

const meta = { title: "Virtual Living Room/Access", parameters: { layout: "fullscreen" } } satisfies Meta;
export default meta;

function locked(theme: Theme): StoryObj<typeof meta> {
  return {
    render: () => (
      <ThemeProvider initialPreference={theme}>
        <RoomShell connection="locked">
          <Access onUnlock={() => Promise.reject()} />
        </RoomShell>
      </ThemeProvider>
    ),
  };
}

export const Light = locked("light");
export const Dark = locked("dark");
