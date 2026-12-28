// SPDX-License-Identifier: AGPL-3.0-only
import type { Meta, StoryObj } from "@storybook/react-vite";
import { ThemeProvider, type Theme } from "../theme";
import { AppShell } from "../ui";
import { CardDesignPage } from "./CardDesignPage";

const cardId = "12";
const base = `/api/v1/cards/${cardId}`;
const design = { template: "borderless", template_version: 1, crop: "fill", font: "fredoka" };

const request: typeof fetch = async (input, options) => {
  switch (String(input)) {
    case base:
      return Response.json({
        target: { title: "The Long Road Home", kind: "film" },
        current_design: { revision: 1, design, has_artwork: false, printed: false },
      });
    case `${base}/design-revisions`:
      return Response.json({ revision: 2, design: JSON.parse(String(options?.body)),
        has_artwork: false, printed: false }, { status: 201 });
    case `${base}/plex-artwork`:
      return Response.json([{ id: "a".repeat(64), selected: true }, { id: "b".repeat(64), selected: false }]);
    case `${base}/plex-artwork/${"a".repeat(64)}`:
      return Response.json({ revision: 3, design: { ...design, template: "branded", crop: "fit" },
        has_artwork: true, printed: false }, { status: 201 });
    default:
      return new Response(null, { status: 404 });
  }
};

const meta = { title: "Cards/Designer", component: CardDesignPage } satisfies Meta<typeof CardDesignPage>;
export default meta;
type Story = StoryObj<typeof meta>;

function example(theme: Theme): Story {
  return {
    args: { cardId, request },
    decorators: [(Story) => <ThemeProvider initialPreference={theme}>
      <AppShell activePath={`/cards/${cardId}/design`}><Story /></AppShell>
    </ThemeProvider>],
  };
}

export const Light = example("light");
export const Dark = example("dark");
