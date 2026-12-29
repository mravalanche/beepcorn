// SPDX-License-Identifier: AGPL-3.0-only
import type { Meta, StoryObj } from "@storybook/react-vite";
import { ThemeProvider, type Theme } from "../theme";
import { AppShell } from "../ui";
import { cards, initial, readers, url } from "./fixtures";
import { PairingPage } from "./PairingPage";
import type { Session } from "./SessionStep";

function fixture(): typeof fetch {
  let state = initial;
  function move(status: Session["status"]) {
    state = { ...state, status, version: state.version + 1,
      tag_url: status === "phone" ? url : null,
      replace_title: status === "confirm" ? "Greenhouse Orbit" : null };
  }
  return async (input, options) => {
    const path = new URL(String(input), "https://beepcorn.example");
    const action = path.pathname.split("/").at(-1);
    if (action === "readers") return Response.json(readers);
    if (action === "cards") {
      const search = path.searchParams.get("q")?.toLowerCase() ?? "";
      return Response.json(cards.filter((item) => item.target.title.toLowerCase().includes(search)));
    }
    if (action === "sessions") {
      state = { ...initial, ...JSON.parse(String(options?.body)) };
    } else if (action === "cancel") move("cancelled");
    else if (action === "confirm") move(state.method === "writer" ? "verify" : "phone");
    else if (action === "retry") move("present");
    else if (state.status === "present") move("confirm");
    else if (state.status === "verify" || state.status === "phone") {
      state = { ...state, completed: state.completed + 1 };
      move(state.completed === state.card_ids.length ? "complete" : "remove");
    } else if (state.status === "remove") move("present");
    return Response.json(state);
  };
}

const meta = { title: "Cards/Pairing", component: PairingPage } satisfies Meta<typeof PairingPage>;
export default meta;
type Story = StoryObj<typeof meta>;

function example(theme: Theme): Story {
  return {
    args: { request: fixture() },
    decorators: [(Story) => <ThemeProvider initialPreference={theme}>
      <AppShell activePath="/pair"><Story /></AppShell>
    </ThemeProvider>],
  };
}

export const Light = example("light");
export const Dark = example("dark");
