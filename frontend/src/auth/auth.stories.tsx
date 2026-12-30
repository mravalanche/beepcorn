// SPDX-License-Identifier: AGPL-3.0-only
import type { Decorator, Meta, StoryObj } from "@storybook/react-vite";
import { ThemePicker, ThemeProvider, type Theme } from "../theme";
import { AppShell } from "../ui";
import { LoginForm, SetupForm } from "./AuthGate";

const meta = {
  title: "First run/Authentication",
  component: SetupForm,
  args: { pending: false, error: null, send: () => {} },
} satisfies Meta<typeof SetupForm>;

export default meta;
type Story = StoryObj<typeof meta>;

function themed(theme: Theme): Decorator {
  return (Story) => (
    <ThemeProvider initialPreference={theme}>
      <AppShell showNavigation={false} tools={<ThemePicker />}><Story /></AppShell>
    </ThemeProvider>
  );
}

export const SetupLight: Story = { decorators: [themed("light")] };
export const SetupDark: Story = { decorators: [themed("dark")] };
export const LoginLight: Story = {
  decorators: [themed("light")],
  render: (args) => <LoginForm {...args} />,
};
export const LoginDark: Story = {
  decorators: [themed("dark")],
  args: { error: "That password was not accepted." },
  render: (args) => <LoginForm {...args} />,
};
