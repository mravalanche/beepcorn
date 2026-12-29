// SPDX-License-Identifier: AGPL-3.0-only
import type { Meta, StoryObj } from "@storybook/react-vite";
import { ThemeProvider, type Theme } from "../theme";
import { AppShell } from "../ui";
import { cards, initial, layout } from "./fixtures";
import { PrintPage } from "./PrintPage";

const request: typeof fetch = async (input, options) => {
  if (String(input).startsWith("/api/v1/cards?")) return Response.json(cards);
  const history = /cards\/(\d+)\/design-revisions$/.exec(String(input));
  if (history) return Response.json([1, 2, 3].map((revision) => ({
    ...cards[Number(history[1]) - 1].current_design, revision,
  })));
  const data = options?.body && JSON.parse(String(options.body));
  switch (String(input)) {
    case "/api/v1/print/queue":
      return Response.json(data ? { ...data, items: data.cards.map(({ card_id }: { card_id: number }) =>
        initial.items[card_id - 1]) } : initial);
    case "/api/v1/print/preview":
      return Response.json({ ...layout, cut_marks: data.sheet.cut_marks ? layout.cut_marks : [],
        placements: layout.placements.map((slot) => ({ ...slot,
          x_mm: slot.x_mm + data.sheet.offset_x_mm, y_mm: slot.y_mm + data.sheet.offset_y_mm })) });
    case "/api/v1/print/printed":
      return new Response(null, { status: 204 });
    default:
      return new Response(null, { status: 503 });
  }
};

const meta = { title: "Print/Queue", component: PrintPage } satisfies Meta<typeof PrintPage>;
export default meta;
type Story = StoryObj<typeof meta>;

function example(theme: Theme): Story {
  return {
    args: { request },
    decorators: [(Story) => <ThemeProvider initialPreference={theme}>
      <AppShell activePath="/print"><Story /></AppShell>
    </ThemeProvider>],
  };
}

export const Light = example("light");
export const Dark = example("dark");
