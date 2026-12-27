// SPDX-License-Identifier: AGPL-3.0-only
import type { Meta, StoryObj } from "@storybook/react-vite";
import { ThemeProvider } from "../theme";
import { AppShell } from "../ui";
import { ActivityPage } from "./ActivityPage";
import type { ActivityApi, ActivityEntry } from "./activityApi";

const reader = { id: "00000000-0000-0000-0000-000000000001", name: "Hall reader" };

function entry(id: number, kind: ActivityEntry["kind"], outcome: ActivityEntry["outcome"]): ActivityEntry {
  return {
    id, kind, outcome,
    occurred_at_ms: Date.UTC(2026, 0, 1, 18, id),
    reader_id: reader.id,
    card_id: id === 2 ? 12 : null,
    request_id: null,
    destination_id: null,
    details: {
      reason: id === 1 ? "timeout" : null,
      integration: id === 1 ? "home_assistant" : null,
      operation: null,
      season: id === 3 ? 1 : null,
      episode: id === 3 ? 4 : null,
    },
  };
}

const entries = [
  entry(3, "playback_outcome", "success"),
  entry(2, "scan", "pending"),
  entry(1, "connection", "failure"),
];

const api: ActivityApi = {
  async getHistory(filters) {
    return {
      entries: entries.filter((row) =>
        (!filters.kind || row.kind === filters.kind)
        && (!filters.outcome || row.outcome === filters.outcome)
        && (!filters.reader_id || filters.reader_id === row.reader_id)
      ),
      next_before_id: null,
    };
  },
  async getReaders() { return [reader]; },
  async getRetention() { return 30; },
  async saveRetention(days) { return days; },
  openStream(_filters, _afterId, handlers) {
    handlers.connected();
    return () => {};
  },
};

const meta = {
  component: ActivityPage,
  title: "Activity/History",
  args: { api },
  argTypes: { api: { control: false, table: { disable: true } } },
} satisfies Meta<typeof ActivityPage>;
export default meta;
type Story = StoryObj<typeof meta>;

export const Light: Story = {
  decorators: [(Story) => (
    <ThemeProvider initialPreference="light"><AppShell activePath="/activity"><Story /></AppShell></ThemeProvider>
  )],
};

export const Dark: Story = {
  decorators: [(Story) => (
    <ThemeProvider initialPreference="dark"><AppShell activePath="/activity"><Story /></AppShell></ThemeProvider>
  )],
};
