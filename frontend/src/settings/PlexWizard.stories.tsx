// SPDX-License-Identifier: AGPL-3.0-only
import type { Meta, StoryObj } from "@storybook/react-vite";
import { ThemeProvider, type Theme } from "../theme";
import { AppShell, Page } from "../ui";
import { PlexWizard } from "./PlexWizard";

const parts = {
  server: { server_id: "fixture-server", server_url: "https://plex.example.test" },
  library: { id: "films", name: "Film library", kind: "film" },
};

const request: typeof fetch = async (input, options) => {
  switch (String(input)) {
    case "/api/v1/settings/plex":
      return Response.json(options?.method === "PUT"
        ? { token_configured: true, locked: {}, selection: { ...parts.server, account_profile_id: "701", library_ids: [parts.library.id] } }
        : { token_configured: false, locked: {}, selection: null });
    case "/api/v1/settings/plex/discover": {
      const body = JSON.parse(String(options?.body));
      return Response.json({
        servers: [{ id: parts.server.server_id, name: "Media server", https_origins: [parts.server.server_url] }],
        libraries: body.server_id ? [parts.library, { id: "shows", name: "TV library", kind: "series" }] : null,
      });
    }
    case "/api/v1/settings/plex/sign-in":
      return Response.json({ id: "fixture-attempt", authorization_url: "https://app.plex.tv/auth#fixture" });
    case "/api/v1/settings/plex/sign-in/fixture-attempt/check":
      return Response.json({ status: "authorized" });
    case "/api/v1/settings/plex/sign-in/fixture-attempt":
      return Response.json({ status: "cancelled" });
    default:
      return new Response(null, { status: 404 });
  }
};

const meta = { title: "Settings/Plex setup", component: PlexWizard } satisfies Meta<typeof PlexWizard>;
export default meta;
type Story = StoryObj<typeof meta>;

function setup(theme: Theme): Story {
  return {
    args: { request },
    decorators: [(Story) => (
      <ThemeProvider initialPreference={theme}>
        <AppShell activePath="/settings"><Page title="Settings"><Story /></Page></AppShell>
      </ThemeProvider>
    )],
  };
}

export const Light = setup("light");
export const Dark = setup("dark");
