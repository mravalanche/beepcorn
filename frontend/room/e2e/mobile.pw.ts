// SPDX-License-Identifier: AGPL-3.0-only
import { readFile } from "node:fs/promises";
import { expect, type Page } from "@playwright/test";
import { test, type Tabs } from "./fixtures";
import { createAndPrint } from "./cards";
import { film, firstInstallation, navigate, series } from "./onboarding";
import { advance, configurePlayback, saveWriter, verifyAndLift, writeCard } from "./pairing";
import { chooseCard, readRoom } from "./room";

test.use({ hasTouch: true, isMobile: true, viewport: { width: 390, height: 844 } });

async function localArtwork(page: Page) {
  return page.evaluate(async title => {
    const cards = await (await fetch("/api/v1/cards")).json();
    const card = cards.find((entry: { target: { title: string } }) => entry.target.title === title);
    const response = await fetch("/api/v1/cards/" + card.id + "/design-revisions/3/artwork");
    if (!response.ok || response.headers.get("content-type") !== "image/png") throw new Error("Missing local artwork");
    return {
      paired: card.paired, printed: card.current_design.printed, revision: card.current_design.revision,
      pixels: Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", await response.arrayBuffer()))),
    };
  }, film);
}

async function reprint(page: Page) {
  await navigate(page, "Print");
  await expect(page.getByRole("heading", { name: "Print queue · 9" })).toBeVisible();
  const [download] = await Promise.all([
    page.waitForEvent("download", { timeout: 20000 }),
    page.getByRole("button", { name: "Download PDF", exact: true }).tap(),
  ]);
  const data = await readFile(await download.path());
  expect(data.subarray(0, 5).toString()).toBe("%PDF-");
  return data;
}

async function missingTap(room: Page) {
  const cursor = (await readRoom(room)).sequence;
  await room.getByRole("button", { name: "Present", exact: true }).tap();
  await expect.poll(async () => (await readRoom(room)).events.some(event =>
    event.sequence > cursor && event.action === "activity_result" && event.outcome === "failed")).toBe(true);
  await room.getByRole("button", { name: "Lift", exact: true }).tap();
  await expect(room.getByRole("button", { name: "Present", exact: true })).toBeEnabled();
}

async function offline({ household, room }: Tabs) {
  const device = (name: string) => room.getByRole("button", { name, exact: true });
  const refresh = household.getByRole("button", { name: "Refresh library" });
  const original = household.getByText(film, { exact: true });
  const failed = household.getByText(/Could not refresh Plex/);
  const frozen = await localArtwork(household);
  expect(frozen).toMatchObject({ paired: true, printed: true, revision: 3 });
  const pdf = await reprint(household);
  const cursor = (await readRoom(room)).sequence;
  await room.getByText("Device connections", { exact: true }).tap();
  await device("Disconnect Plex").tap();
  await expect(device("Connect Plex")).toBeEnabled();
  await navigate(household, "Library");
  await household.getByLabel("Search library").fill("midnight");
  await refresh.tap();
  await expect(failed).toBeVisible();
  await expect(original).toBeVisible();
  expect((await reprint(household)).equals(pdf)).toBe(true);
  expect(await localArtwork(household)).toEqual(frozen);
  await missingTap(room);

  await room.locator("summary").filter({ hasText: "Plex inventory" }).tap();
  const inventory = room.getByLabel("Plex inventory", { exact: true });
  await inventory.selectOption("film");
  await device("Rename").tap();
  await expect(inventory).toContainText(film + " (Revised)");
  await device("Replace artwork").tap();
  await expect(room.getByText(/Available · Artwork replaced/)).toBeVisible();
  await device("Remove").tap();
  await expect(device("Restore")).toBeEnabled();
  await device("Connect Plex").tap();
  await expect(device("Disconnect Plex")).toBeEnabled();
  await room.getByText(/Faults and delays · 0/).tap();
  await room.getByLabel("Fault target").selectOption("plex");
  await room.getByLabel("Operation", { exact: true }).selectOption("catalogue");
  await room.getByLabel("First match").fill("2");
  await device("Add fault").tap();
  await expect(device("Clear plex catalogue")).toBeEnabled();
  await navigate(household, "Library");
  await household.getByLabel("Search library").fill("midnight");
  await refresh.tap();
  await expect(failed).toBeVisible();
  await expect(original).toBeVisible();
  await expect(device("Clear plex catalogue")).toHaveCount(0);
  await missingTap(room);

  await refresh.tap();
  await expect(household.getByText("Library refreshed.")).toBeVisible();
  await expect(household.getByText(/No titles match/)).toBeVisible();
  await household.getByRole("button", { name: /^Filters/, expanded: false }).tap();
  await household.getByLabel("Show unavailable").check();
  await expect(original).toBeVisible();
  await expect(household.getByText("Unavailable", { exact: true })).toBeVisible();
  await expect(household.getByRole("checkbox", { name: "Select " + film })).toHaveCount(0);
  await missingTap(room);
  await device("Restore").tap();
  await expect(device("Remove")).toBeEnabled();
  await missingTap(room);
  await advance(room, 50001);
  const view = await readRoom(room);
  expect(view.events.some(event => event.sequence > cursor && ["start", "playing", "wake_player"].includes(event.action))).toBe(false);
  expect(view.projection.readers[0].cues.some(cue => cue.kind === "success")).toBe(false);
  await refresh.tap();
  await expect(household.getByText(film + " (Revised)", { exact: true })).toBeVisible();
  expect(await localArtwork(household)).toEqual(frozen);
  expect((await reprint(household)).equals(pdf)).toBe(true);
}

async function switchAndRestart({ room, household }: Tabs) {
  const button = (name: string) => room.getByRole("button", { name, exact: true });
  const tv = room.getByRole("group", { name: "Lounge TV" });
  await navigate(household, "Activity");
  await expect(household.getByText("Live", { exact: true })).toBeVisible();
  await button("Present").tap();
  await expect(tv.getByRole("heading", { name: film })).toBeVisible();
  await button("Lift").tap();
  await expect(button("Present")).toBeEnabled();
  await chooseCard(room, "blank", series);
  await button("Present").tap();
  await expect(room.getByText(/confirm due at/)).toBeVisible();
  const pending = (await readRoom(room)).projection.rooms[0];
  expect(pending.stream?.item).toBe("film");
  expect(pending.pending[0]).toMatchObject({ reader: "desk", action: "confirm" });
  await button("Lift and rescan").tap();
  await expect(tv.getByRole("heading", { name: series })).toBeVisible();
  const playing = await readRoom(room);
  expect(playing.projection.rooms[0]).toMatchObject({
    verified: true, ownedBy: "desk", pending: [], stream: { item: "series-1-3", profile: "Alex", positionMs: 330000 },
  });
  await button("Clock settings").tap();
  await button("Restart Beepcorn…").tap();
  await button("Restart Beepcorn").tap();
  await expect(room.getByText(/event stream has a gap/)).toBeVisible({ timeout: 15000 });
  await expect(button("Report again")).toBeEnabled({ timeout: 15000 });
  await expect(household.getByText("Live", { exact: true })).toBeVisible({ timeout: 15000 });
  await household.reload();
  await room.reload();
  await expect(household.getByText("Live", { exact: true })).toBeVisible();
  await expect(button("Report again")).toBeEnabled();
  const restarted = await readRoom(room);
  expect(restarted.epoch).toBeGreaterThan(playing.epoch);
  expect(restarted.projection.rooms[0]).toMatchObject({
    verified: false, ownedBy: null, pending: [], stream: { item: "series-1-3", positionMs: 330000 },
  });
  expect(restarted.projection.cards).toEqual(playing.projection.cards);
  await button("Report again").tap();
  await advance(room, 1000);
  const held = await readRoom(room);
  expect(held.events.some(event => event.sequence > restarted.sequence && ["playing", "start", "pause"].includes(event.action))).toBe(false);
  for (const page of [room, household]) {
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true);
  }
}

test("@mobile tap, offline library, confirmation and reconnect", async ({ tabs }) => {
  await firstInstallation(tabs);
  await createAndPrint(tabs.household);
  await saveWriter(tabs);
  await writeCard(tabs, series);
  await verifyAndLift(tabs);
  await writeCard(tabs, film, "spare");
  await verifyAndLift(tabs, "spare");
  await configurePlayback(tabs);
  await test.step("offline cache", () => offline(tabs));
  await test.step("mobile switch", () => switchAndRestart(tabs));
});
