// SPDX-License-Identifier: AGPL-3.0-only
import type { Meta, StoryObj } from "@storybook/react-vite";
import { ThemeProvider, type Theme } from "../theme";
import { AppShell } from "../ui";
import { ReferenceCollection } from ".";

const meta = { title: "Cards/Reference Collection", component: ReferenceCollection } satisfies Meta<typeof ReferenceCollection>;
export default meta;
type Story = StoryObj<typeof meta>;

function collection(theme: Theme, initialSearch = ""): Story {
  return {
    args: { initialSearch },
    decorators: [(Story) => <ThemeProvider initialPreference={theme}><AppShell><Story /></AppShell></ThemeProvider>],
  };
}

export const Light = collection("light");
export const Dark = collection("dark");
export const Empty = collection("light", "No matching fixture");
