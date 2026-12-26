// SPDX-License-Identifier: AGPL-3.0-only
import type { Meta, StoryObj } from "@storybook/react-vite";
import { ThemePicker, ThemeProvider } from "./theme";

const meta = { component: ThemePicker, title: "Settings/Theme" } satisfies Meta<typeof ThemePicker>;
export default meta;
type Story = StoryObj<typeof meta>;

export const Light: Story = {
  decorators: [(Story) => <ThemeProvider initialPreference="light"><Story /></ThemeProvider>],
};

export const Dark: Story = {
  decorators: [(Story) => <ThemeProvider initialPreference="dark"><Story /></ThemeProvider>],
};
