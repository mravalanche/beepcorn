// SPDX-License-Identifier: AGPL-3.0-only
import { expect, type Page } from "@playwright/test";
import { test, type Tabs } from "./fixtures";

export const film = "The Midnight Line";
export const series = "The Lantern Trail";
const haUrl = "http://127.0.0.1:18123/";

// Public synthetic fixture values, accepted only by the simulation host.
const ha = "room-ha-token";
const catalogue = "room-catalogue";
const restricted = "room-restricted";

export async function navigate(page: Page, name: string) {
  const link = page.getByRole("link", { name, exact: true });
  if (!["Cards", "Library", "Print", "Activity", "Settings"].includes(name)) {
    await link.click();
    return;
  }
  // After a document navigation neither shell variant may have mounted yet.
  const menu = page.getByRole("button", { name: "Open menu" });
  const main = page.getByRole("navigation", { name: "Main" });
  await expect(menu.or(main)).toBeVisible();
  if (await menu.isVisible()) await menu.click();
  await main.getByRole("link", { name, exact: true }).click();
}

async function savePlex(page: Page, account: "catalogue" | "restricted", invalidFirst = false) {
  await page.getByRole("button", { name: "Use Plex token" }).click();
  const token = page.getByLabel("Plex token", { exact: true });
  const discover = page.getByRole("button", { name: "Find servers" });
  await expect(token).toHaveAttribute("type", "password");
  if (invalidFirst) {
    await token.fill("room-invalid");
    await discover.click();
    await expect(page.getByText("Could not find servers with this Plex token.")).toBeVisible();
  }
  const both = account === "catalogue";
  await token.fill(both ? catalogue : restricted);
  await discover.click();
  const server = page.getByLabel("Plex server");
  await server.selectOption({ label: "Lantern" });
  await expect(server).toHaveValue("room-server-1");
  await page.getByRole("button", { name: "Find libraries" }).click();
  await page.getByRole("checkbox", { name: "Series", exact: true }).check();
  const films = page.getByRole("checkbox", { name: "Films", exact: true });
  if (both) await films.check();
  else await expect(films).toHaveCount(0);
  await page.getByRole("button", { name: "Save Plex settings" }).click();
  await expect(page.getByText("Plex settings saved.")).toBeVisible();
  await page.reload();
  await expect(page.getByLabel("Home Assistant URL")).toHaveValue(haUrl);
  await expect(page.getByLabel("Home Assistant token")).toHaveValue("");
  const persisted = await page.evaluate(async tokens => {
    const settings = await Promise.all(["settings", "settings/plex"].map(async path =>
      (await fetch("/api/v1/" + path)).json()));
    return {
      redacted: tokens.every(value => !JSON.stringify(settings).includes(value)),
      connected: settings[0].home_assistant_token_configured && settings[1].token_configured,
      profile: settings[1].selection.account_profile_id,
      libraries: settings[1].selection.library_ids.sort(),
      server: settings[1].selection.server_id,
    };
  }, [ha, catalogue, restricted]);
  expect(persisted).toEqual({
    redacted: true, connected: true, profile: both ? "700" : "703",
    libraries: both ? ["1", "2"] : ["2"], server: "room-server-1",
  });
}

async function refresh(page: Page) {
  await page.getByRole("button", { name: "Refresh library" }).click();
  await expect(page.getByText("Library refreshed.")).toBeVisible();
}

async function connect(page: Page) {
  await test.step("home assistant", async () => {
    const url = page.getByLabel("Home Assistant URL");
    const token = page.getByLabel("Home Assistant token");
    const save = page.getByRole("button", { name: "Save connection settings" });
    await expect(token).toHaveAttribute("type", "password");
    await url.fill(haUrl);
    await token.fill("room-invalid");
    await save.click();
    await expect(page.getByText("Could not save Home Assistant settings.")).toBeVisible();
    await token.fill(ha);
    await save.click();
    await expect(page.getByText("Home Assistant settings saved.")).toBeVisible();
    await expect(token).toHaveValue("");
    await page.getByRole("button", { name: "Check saved connection" }).click();
    await expect(page.getByText("Connected to Home Assistant.")).toBeVisible();
    for (const value of ["desk", "hall", "media_player.shield", "media_player.lounge_tv"]) {
      await expect(page.locator('datalist option[value="' + value + '"]')).toHaveCount(1);
    }
  });

  await test.step("plex", async () => {
    await savePlex(page, "catalogue", true);
    await navigate(page, "Library");
    await refresh(page);
    await page.getByRole("button", { name: "Next page" }).click();
    const previous = page.getByRole("button", { name: "Previous page" });
    await expect(previous).toBeEnabled();
    await previous.click();
    await expect(previous).toBeDisabled();
    await page.getByLabel("Search library").fill(film);
    await expect(page.getByText(film, { exact: true })).toBeVisible();
  });

  await test.step("catalogue scope", async () => {
    await navigate(page, "Settings");
    await savePlex(page, "restricted");
    await navigate(page, "Library");
    await expect(page.getByText(/Your library cache is empty/)).toBeVisible();
    await refresh(page);
    await expect(page.getByText(series, { exact: true })).toBeVisible();
    await page.getByLabel("Search library").fill(film);
    await expect(page.getByText("No titles match these filters.")).toBeVisible();
    await navigate(page, "Settings");
    await savePlex(page, "catalogue");
    await navigate(page, "Library");
    await refresh(page);
  });
}

export async function firstInstallation(tabs: Tabs) {
  const { household, room } = tabs;
  await test.step("settings", async () => {
    await navigate(household, "Settings");
    const limit = household.getByLabel("Episode limit");
    await expect(limit).toHaveValue("1");
    await limit.fill("2");
    await household.getByLabel("Start films").selectOption("resume");
    await household.getByLabel("After playback finishes").selectOption("off");
    await household.getByLabel(/Delay before returning home/).fill("10");
    await household.getByLabel("Enable feedback on supported readers").check();
    await household.getByRole("button", { name: "Save playback defaults" }).click();
    await expect(household.getByText("Playback preferences saved.")).toBeVisible();
    await household.reload();
    await expect(limit).toHaveValue("2");
    await expect(household.getByLabel("Start films")).toHaveValue("resume");
    await expect(household.getByLabel("After playback finishes")).toHaveValue("off");
  });

  await test.step("navigation", async () => {
    await household.getByRole("button", { name: "Guided sign-in" }).click();
    await expect(household.getByText("Could not start Plex sign-in. Try again.")).toBeVisible();
    await expect(household.getByRole("link", { name: "Open Plex sign-in" })).toHaveCount(0);
    await room.reload();
    await expect(room.getByText("Connected", { exact: true })).toBeVisible();
  });
  await connect(household);
}
