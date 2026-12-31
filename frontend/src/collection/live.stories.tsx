// SPDX-License-Identifier: AGPL-3.0-only
import type { Meta, StoryObj } from "@storybook/react-vite";
import { ThemeProvider, type Theme } from "../theme";
import { AppShell } from "../ui";
import { CardsPage } from "./CardsPage";
import { LibraryPage } from "./LibraryPage";

const catalogue = [
  { server_id: "demo", rating_key: "101", title: "Evening Express", kind: "film", year: 2025, missing: false },
  { server_id: "demo", rating_key: "204", title: "Orchard Studio", kind: "series", year: 2023, missing: false },
  { server_id: "demo", rating_key: "362", title: "Bridge of Lanterns", kind: "film", year: 2024, missing: true },
];
const cards = catalogue.slice(0, 2).map((item, index) => ({
  id: index + 1, paired: index === 1, target: { title: item.title, kind: item.kind },
  current_design: { revision: 1, printed: index === 0 },
}));

const request: typeof fetch = async (input, options) => {
  const url = new URL(String(input), "https://beepcorn.example");
  switch (url.pathname) {
    case "/api/v1/readers":
      return Response.json([{ id: "reader", name: "Desk", role: "both", plex_profile_id: "Alex", destination_id: "room" }]);
    case "/api/v1/playback-destinations":
      return Response.json([{ id: "room", name: "Living room" }]);
    case "/api/v1/play": {
      const body = JSON.parse(String(options?.body));
      return Response.json(body.action === "stop" || body.confirmation === "fixture"
        ? { outcome: "submitted" } : { outcome: "confirm", confirmation: "fixture" });
    }
    case "/api/v1/cards": {
      const printed = url.searchParams.get("printed");
      const paired = url.searchParams.get("paired");
      return Response.json(cards.filter((card) => (printed === null || String(card.current_design.printed) === printed)
        && (paired === null || String(card.paired) === paired)));
    }
    case "/api/v1/catalogue":
      return Response.json({ items: catalogue.filter((item) => !item.missing || url.searchParams.get("include_missing") === "true"), next_offset: null });
    case "/api/v1/catalogue/sync":
      return new Response(null, { status: 502 });
    case "/api/v1/cards/batch":
      return Response.json(cards, { status: 201 });
    default:
      return new Response(null, { status: 404 });
  }
};

const meta = { title: "Collection/Stored media" } satisfies Meta;
export default meta;
type Story = StoryObj<typeof meta>;

function example(theme: Theme, path: "/" | "/library"): Story {
  return {
    render: () => <ThemeProvider initialPreference={theme}>
      <AppShell activePath={path}>{path === "/" ? <CardsPage request={request} /> : <LibraryPage request={request} />}</AppShell>
    </ThemeProvider>,
  };
}

export const CardsLight = example("light", "/");
export const CardsDark = example("dark", "/");
export const LibraryLight = example("light", "/library");
export const LibraryDark = example("dark", "/library");
