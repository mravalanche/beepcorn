// SPDX-License-Identifier: AGPL-3.0-only
import { defaults } from "../playback/fixtures";
import type { Meta, StoryObj } from "@storybook/react-vite";
import { ThemeProvider, type Theme } from "../theme";
import { AppShell } from "../ui";
import { SettingsPage } from ".";

const demoRequest: typeof fetch = async (input, options) => {
  if (options?.method === "PUT" && String(input).endsWith("/destination")) {
    return Response.json({ id: "destination", ...JSON.parse(String(options.body)) });
  }
  switch (String(input)) {
    case "/api/v1/settings/playback":
      return Response.json(defaults);
    case "/api/v1/settings/plex":
      return Response.json({ token_configured: false, locked: {}, selection: null });
    case "/api/v1/settings":
      return Response.json({
        home_assistant_url: "https://automation.example.test",
        home_assistant_token_configured: true,
        locked: { home_assistant_url: "BEEPCORN_HA_URL" },
      });
    case "/api/v1/playback-destinations":
      return Response.json([{
        id: "destination", name: "Living room", tv_entity_id: "media_player.television",
        input_entity_id: "select.tv_source", input_source: "HDMI 1", player_entity_id: "media_player.player",
      }]);
    case "/api/v1/readers":
      return Response.json([{
        id: "reader", name: "Hallway reader", role: "both", ha_device_id: "hallway_reader",
        plex_profile_id: "701", destination_id: "destination", apollo_verified: false,
      }]);
    case "/api/v1/settings/home-assistant/check":
      return Response.json({
        status: "connected",
        devices: [{ id: "hallway_reader", name: "Hallway reader" }],
        entity_ids: ["media_player.television", "select.tv_source", "media_player.player",
          "remote.android_tv", "media_player.plex", "button.scan_clients"],
      });
    case "/api/v1/settings/home-assistant/readiness":
      return Response.json({
        connected: true,
        destinations: { destination: ["Open Plex and check the active profile."] },
        readers: { reader: [] },
      });
  }
  return new Response(null, { status: 404 });
};

const meta = { title: "Settings/Devices", component: SettingsPage } satisfies Meta<typeof SettingsPage>;
export default meta;
type Story = StoryObj<typeof meta>;

function settings(theme: Theme): Story {
  return {
    args: { request: demoRequest },
    decorators: [(Story) => <ThemeProvider initialPreference={theme}><AppShell activePath="/settings"><Story /></AppShell></ThemeProvider>],
  };
}

export const Light = settings("light");
export const Dark = settings("dark");
