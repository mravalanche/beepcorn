// SPDX-License-Identifier: AGPL-3.0-only
import { defaults } from "../playback/fixtures";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { SettingsPage } from ".";
import { Readiness } from "./Readiness";

afterEach(cleanup);

const home = {
  home_assistant_url: "https://automation.example.test",
  home_assistant_token_configured: true,
  locked: {},
};

function fixture(locked: Record<string, string> = {}, checkStatus = 200, discovery?: object) {
  return vi.fn<typeof fetch>(async (input, options) => {
    switch (String(input)) {
      case "/api/v1/settings/playback":
        return Response.json(defaults);
      case "/api/v1/settings/plex":
        return Response.json({ token_configured: false, locked: {}, selection: null });
      case "/api/v1/settings":
        return Response.json({ ...home, locked });
      case "/api/v1/playback-destinations":
        return Response.json([{
          id: "room", name: "Living room", tv_entity_id: "media_player.tv", input_entity_id: "media_player.tv",
          input_source: "HDMI 2", player_entity_id: "media_player.shield",
        }]);
      case "/api/v1/playback-destinations/room":
      case "/api/v1/readers/reader":
        return Response.json({ id: String(input).split("/").at(-1), ...JSON.parse(String(options?.body)) });
      case "/api/v1/settings/home-assistant/readiness":
        return Response.json({ connected: true, destinations: { room: ["Check the Plex client."] }, readers: {} });
      case "/api/v1/readers":
        return options?.method === "POST"
          ? Response.json({ id: "reader", ...JSON.parse(String(options.body)) })
          : Response.json([]);
      case "/api/v1/settings/home-assistant/check":
        return Response.json({ status: "connected", detail: "sensitive-server-detail", ...discovery }, { status: checkStatus });
    }
    return new Response(null, { status: 404 });
  });
}

test("locked settings are labelled and explicit connection checks send no credentials", async () => {
  const request = fixture({ home_assistant_url: "BEEPCORN_HA_URL", home_assistant_token: "BEEPCORN_HA_TOKEN" });
  render(<SettingsPage request={request} />);
  const address = await screen.findByLabelText<HTMLInputElement>("Home Assistant URL");
  const token = screen.getByLabelText<HTMLInputElement>("Home Assistant token");
  expect(address.readOnly).toBe(true);
  expect(token.disabled).toBe(true);
  expect(token.value).toBe("");
  expect(screen.getByText("Locked by BEEPCORN_HA_URL")).toBeTruthy();
  expect(screen.getByText("Locked by BEEPCORN_HA_TOKEN")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Check saved connection" }));
  expect(await screen.findByText("Connected to Home Assistant.")).toBeTruthy();
  expect(request).toHaveBeenCalledWith("/api/v1/settings/home-assistant/check", expect.objectContaining({
    method: "POST", headers: { "X-Beepcorn-Request": "1" }, body: undefined,
  }));
});

test("server failure details never appear to the user", async () => {
  render(<SettingsPage request={fixture({}, 502)} />);
  fireEvent.click(await screen.findByRole("button", { name: "Check saved connection" }));
  expect(await screen.findByRole("alert")).toHaveProperty("textContent", "Could not connect to Home Assistant using the saved settings.");
  expect(screen.queryByText("sensitive-server-detail")).toBeNull();
});

test("connection check supplies suggestions without replacing manually entered IDs", async () => {
  const request = fixture({}, 200, {
    devices: [{ id: "candidate-reader", name: "Candidate reader" }],
    entity_ids: ["media_player.fixture"],
  });
  render(<SettingsPage request={request} />);
  const device = await screen.findByLabelText<HTMLInputElement>("Home Assistant device ID");
  const entity = screen.getByLabelText<HTMLInputElement>("Player entity ID");
  fireEvent.change(device, { target: { value: "manual-reader" } });
  fireEvent.click(screen.getByRole("button", { name: "Check saved connection" }));
  expect(await screen.findByText("Connected to Home Assistant.")).toBeTruthy();
  expect(device.value).toBe("manual-reader");
  expect(device.list?.options[0].value).toBe("candidate-reader");
  expect(device.list?.options[0].label).toBe("Candidate reader");
  expect(entity.value).toBe("");
  expect(entity.list?.options[0].value).toBe("media_player.fixture");
});

test.each(["programming", "both"] as const)("saves a %s reader with only applicable fields", async (role) => {
  const request = fixture();
  render(<SettingsPage request={request} />);
  const panel = within(await screen.findByRole("region", { name: "Readers" }));
  fireEvent.change(panel.getByLabelText("Reader name"), { target: { value: "Hallway reader" } });
  fireEvent.change(panel.getByLabelText("Home Assistant device ID"), { target: { value: "hallway" } });
  expect(panel.queryByLabelText("Plex profile ID")).toBeNull();
  const body: Record<string, string> = { name: "Hallway reader", ha_device_id: "hallway", role };
  if (role === "both") {
    fireEvent.change(panel.getByLabelText("Reader role"), { target: { value: role } });
    fireEvent.change(panel.getByLabelText("Playback destination"), { target: { value: "room" } });
    fireEvent.change(panel.getByLabelText("Plex profile ID"), { target: { value: "profile" } });
    Object.assign(body, { destination_id: "room", plex_profile_id: "profile" });
  }
  fireEvent.click(panel.getByRole("button", { name: "Save reader" }));
  expect(await panel.findByText("Reader saved.")).toBeTruthy();
  const sent = request.mock.calls.find(([path, options]) => path === "/api/v1/readers" && options?.method === "POST");
  expect(JSON.parse(String(sent?.[1]?.body))).toEqual(body);
});

test("assigns explicit Android TV and Plex roles to a saved destination and invalidates an earlier readiness report", async () => {
  const request = fixture({}, 200, {
    entity_ids: ["remote.android", "button.scan", "media_player.plex", "media_player.shield"],
  });
  render(<SettingsPage request={request} />);
  fireEvent.click(await screen.findByRole("button", { name: "Check saved connection" }));
  await screen.findByText("Connected to Home Assistant.");
  fireEvent.change(screen.getByLabelText("Saved destination"), { target: { value: "room" } });
  expect(screen.getByText(/still needs a Plex client/)).toBeTruthy();
  fireEvent.click(screen.getByText("Check readiness"));
  expect(await screen.findByText("Check the Plex client.")).toBeTruthy();
  const check = request.mock.calls.find(([path]) => String(path).endsWith("/readiness"));
  expect(check?.[1]?.method ?? "GET").toBe("GET");
  expect(check?.[1]?.body).toBeUndefined();
  const remote = screen.getByLabelText<HTMLInputElement>("Android TV remote entity ID");
  const plex = screen.getByLabelText<HTMLInputElement>("Plex client entity ID");
  const scan = screen.getByLabelText<HTMLInputElement>(/Scan clients button/);
  expect(remote.value).toBe("");
  expect(plex.value).toBe("");
  expect(Array.from(remote.list!.options).map((option) => option.value)).toEqual(["remote.android"]);
  expect(Array.from(scan.list!.options).map((option) => option.value)).toEqual(["button.scan"]);
  fireEvent.change(remote, { target: { value: "media_player.shield" } });
  fireEvent.click(screen.getByText("Save destination"));
  expect(screen.getByRole("alert").textContent).toContain("remote.");
  fireEvent.change(remote, { target: { value: "remote.android" } });
  fireEvent.change(plex, { target: { value: "media_player.shield" } });
  fireEvent.click(screen.getByText("Save destination"));
  expect(screen.getByRole("alert").textContent).toContain("separate Plex client");
  expect(request.mock.calls.some(([, options]) => options?.method === "PUT")).toBe(false);
  fireEvent.change(plex, { target: { value: "media_player.plex" } });
  fireEvent.change(scan, { target: { value: "button.scan" } });
  fireEvent.click(screen.getByText("Save destination"));
  await screen.findByText("Destination saved.");
  expect(screen.queryByText("Check the Plex client.")).toBeNull();
  expect(screen.queryByText(/saved destination still needs/)).toBeNull();
  const [path, options] = request.mock.lastCall!;
  expect(path).toBe("/api/v1/playback-destinations/room");
  expect(options?.method).toBe("PUT");
  expect(JSON.parse(String(options?.body))).toEqual({
    name: "Living room", tv_entity_id: "media_player.tv", input_entity_id: "media_player.tv",
    input_source: "HDMI 2", player_entity_id: "media_player.shield", remote_entity_id: "remote.android",
    plex_entity_id: "media_player.plex", scan_entity_id: "button.scan",
  });
  fireEvent.change(screen.getByLabelText(/Scan clients button/), { target: { value: "" } });
  fireEvent.click(screen.getByText("Save destination"));
  await screen.findByText("Destination saved.");
  expect(JSON.parse(String(request.mock.lastCall![1]?.body)).scan_entity_id).toBeNull();
});

test("Apollo verification never transfers to a different scanner", async () => {
  const request = fixture();
  render(<SettingsPage request={request} />);
  fireEvent.change(await screen.findByLabelText("Reader name"), { target: { value: "Desk" } });
  fireEvent.change(screen.getByLabelText("Home Assistant device ID"), { target: { value: "first" } });
  const verified = () => screen.getByLabelText<HTMLInputElement>(/verified this Apollo/);
  expect(verified().checked).toBe(false);
  fireEvent.click(verified());
  fireEvent.click(screen.getByText("Save reader"));
  await screen.findByText("Reader saved.");
  expect(JSON.parse(String(request.mock.lastCall![1]?.body)).apollo_verified).toBe(true);
  expect(verified().checked).toBe(true);
  fireEvent.change(screen.getByLabelText("Home Assistant device ID"), { target: { value: "phone" } });
  expect(verified().checked).toBe(false);
  fireEvent.click(screen.getByText("Save reader"));
  await screen.findByText("Reader saved.");
  expect(JSON.parse(String(request.mock.lastCall![1]?.body)).apollo_verified).toBe(false);
});

test("readiness handles unknown devices, a lost connection and redacted failures", async () => {
  const report = { readers: { desk: [] }, destinations: {} };
  const send = vi.fn().mockResolvedValueOnce({ ...report, connected: true })
    .mockResolvedValueOnce({ ...report, connected: false, readers: { desk: ["Home Assistant rejected the token."] } })
    .mockRejectedValueOnce(new Error("sensitive-server-detail"));
  render(<Readiness send={send} destinations={[{ id: "new", name: "Annexe" }]}
    readers={[{ id: "desk", name: "Desk" }]} />);
  const check = screen.getByText("Check readiness");
  fireEvent.click(check);
  expect(await screen.findByText("Checks passed")).toBeTruthy();
  expect(screen.getByText(/again after Home Assistant reconnects/)).toBeTruthy();
  fireEvent.click(check);
  expect(await screen.findByText(/Home Assistant rejected the token/)).toBeTruthy();
  expect(screen.queryByText("Checks passed")).toBeNull();
  fireEvent.click(check);
  expect((await screen.findByRole("alert")).textContent).toBe("Could not check readiness. Try again.");
  expect(screen.queryByText(/sensitive-server-detail/)).toBeNull();
});

test("changing the HA address requires replacing or clearing the token", async () => {
  render(<SettingsPage request={fixture()} />);
  fireEvent.change(await screen.findByLabelText("Home Assistant URL"), { target: { value: "https://new.test" } });
  const save = screen.getByRole<HTMLButtonElement>("button", { name: "Save connection settings" });
  expect(save.disabled).toBe(true);
  expect(screen.getByText(/Enter or remove the token/)).toBeTruthy();
  fireEvent.click(screen.getByLabelText("Remove saved token"));
  expect(save.disabled).toBe(false);
});
