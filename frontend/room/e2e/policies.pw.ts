// SPDX-License-Identifier: AGPL-3.0-only
import { expect, type Page } from "@playwright/test";
import { test, type Tabs } from "./fixtures";
import { film, navigate, series } from "./onboarding";
import { advance } from "./pairing";
import { chooseCard, chooseReader, readRoom } from "./room";

test.use({ signIn: "family" });

const empty = "Orchard in Orbit";
const watched = "Rooftop Patrol";
const rewatch = "A Pocket of Stars";
const exhaustion = "When all episodes are watched";
const button = (page: Page, name: string) => page.getByRole("button", { name, exact: true });
const lounge = async (page: Page) => (await readRoom(page)).projection.rooms[0];

async function preferences(page: Page, title: string | null, values: Record<string, string>) {
  await navigate(page, title ?? "Settings");
  const form = page.getByRole("form", { name: title ? "Card playback" : "Playback defaults" });
  for (const [label, value] of Object.entries(values)) {
    if (label === "Episode limit" || label.startsWith("Delay before")) await form.getByLabel(label).fill(value);
    else await form.getByLabel(label).selectOption(value);
  }
  await button(page, title ? "Save card playback" : "Save playback defaults").click();
  await expect(form.getByText("Playback preferences saved.")).toBeVisible();
  await navigate(page, title ? "Back to Cards" : "Cards");
}

async function createOptions(page: Page) {
  await navigate(page, "Library");
  await page.getByLabel("Media type").selectOption("series");
  for (const title of [empty, rewatch, watched]) {
    await page.getByLabel("Search library").fill(title);
    await page.getByRole("checkbox", { name: "Select " + title, exact: true }).check();
    await button(page, "Create cards").click();
    await expect(page.getByText("Created 1 card.")).toBeVisible();
    await expect(button(page, "Create cards")).toHaveCount(0);
  }
  await navigate(page, "Cards");
}

async function web({ room, household }: Tabs, title: string, outcome: "switch" | "blocked" | "play") {
  const before = await readRoom(room);
  await button(household, "Play on… " + title).click();
  const dialog = household.getByRole("dialog", { name: "Play " + title });
  await dialog.getByLabel("Reader, destination and Plex profile").selectOption({ label: "Desk · Lounge · 701" });
  await dialog.getByRole("button", { name: "Play", exact: true }).click();
  if (outcome === "switch") {
    const confirm = dialog.getByRole("button", { name: "Confirm switch" });
    await expect(confirm).toBeEnabled();
    expect((await lounge(room)).stream).toEqual(before.projection.rooms[0].stream);
    await confirm.click();
  }
  await expect(dialog.getByText(outcome === "blocked" ? /Could not verify playback/ : /Playback action verified/)).toBeVisible();
  await dialog.getByRole("button", { name: "Close" }).click();
  const after = await readRoom(room);
  const starts = after.events.filter(e => e.sequence > before.sequence && e.action === "playing" && e.outcome === "applied");
  expect(starts).toHaveLength(outcome === "blocked" ? 0 : 1);
  if (outcome === "blocked") expect(after.projection.history).toEqual(before.projection.history);
}

async function playing(room: Page, item: string, positionMs: number, remainingEpisodes?: number) {
  await expect.poll(async () => await lounge(room)).toMatchObject({
    ownedBy: "desk", verified: true, stream: { item, state: "playing", profile: "Alex", positionMs },
    ...(remainingEpisodes === undefined ? {} : { remainingEpisodes }),
  });
}

async function films({ room, household }: Tabs) {
  await chooseReader(room, "desk", "Desk");
  await chooseCard(room, "film", film);
  await button(room, "Present").click();
  await playing(room, "film", 0);
  await advance(room, 12345);
  await button(room, "Lift").click();
  await button(room, "Stop").click();
  await expect.poll(async () => (await lounge(room)).stream).toBeNull();
  await preferences(household, film, { "Start films": "resume" });
  await button(room, "Present").click();
  await playing(room, "film", 12345);
  await button(room, "Lift and rescan").click();
  await expect.poll(async () => (await lounge(room)).stream?.state).toBe("paused");
  await button(room, "Lift and rescan").click();
  await playing(room, "film", 12345);
  await button(room, "Lift").click();
}

async function missing(room: Page) {
  const before = await readRoom(room);
  await room.locator("summary").filter({ hasText: "Plex inventory" }).click();
  const inventory = room.getByLabel("Plex inventory", { exact: true });
  const items = ["series-1-1", "series-1-3", "series-2-1", "series-2-2"];
  for (const item of items) {
    await inventory.selectOption(item);
    await button(room, "Remove").click();
    await expect(button(room, "Restore")).toBeEnabled();
  }
  await chooseCard(room, "series", series);
  await button(room, "Present").click();
  await expect(button(room, "Lift")).toBeEnabled();
  await advance(room, 50001);
  const absent = await readRoom(room);
  expect(absent.projection.readers[0].cues.some(cue => cue.kind === "failure" && cue.outcome === "delivered")).toBe(true);
  for (const item of items) {
    await inventory.selectOption(item);
    await button(room, "Restore").click();
    await expect(button(room, "Remove")).toBeEnabled();
  }
  await button(room, "Report again").click();
  await expect(button(room, "Lift")).toBeEnabled();
  const held = await readRoom(room);
  expect(held.events.some(e => e.sequence > before.sequence && e.action === "start")).toBe(false);
  expect(held.projection.rooms[0].stream).toBeNull();
  expect(held.projection.history).toEqual(before.projection.history);
}

async function episodeBudget({ room, household }: Tabs) {
  await preferences(household, null, { "Tap the same series again": "next_episode" });
  await preferences(household, series, { "Episode limit": "2" });
  await missing(room);
  const before = await readRoom(room);
  await button(room, "Lift and rescan").click();
  await playing(room, "series-1-3", 330000, 1);
  await advance(room, 870123);
  await playing(room, "series-2-1", 123, 0);
  await button(room, "Lift and rescan").click();
  await playing(room, "series-2-2", 0, 1);
  await advance(room, 1200001);
  expect((await lounge(room)).stream).toBeNull();
  await preferences(household, series, { "Episode limit": "" });
  await button(room, "Lift and rescan").click();
  await playing(room, "series-2-1", 123, 0);
  await advance(room, 1200000);
  expect((await lounge(room)).stream).toBeNull();
  const starts = (await readRoom(room)).events.filter(e =>
    e.sequence > before.sequence && e.action === "start").map(e => e.outcome);
  expect(starts).toEqual(Array(4).fill(["attempt", "accepted"]).flat());
  await button(room, "Lift").click();
}

async function repeatFilms({ household, room }: Tabs) {
  await preferences(household, film, { "Start films": "" });
  await chooseCard(room, "film", film);
  for (const action of ["ignore", "restart"]) {
    const home = action === "restart";
    await preferences(household, null, {
      "Tap the same film again": action, "After playback finishes": home ? "home" : "leave",
      "Delay before returning home or switching off (seconds)": "1",
    });
    const before = await readRoom(room);
    await button(room, "Present").click();
    await playing(room, "film", 0);
    await advance(room, 1701);
    await button(room, "Lift and rescan").click();
    await expect(button(room, "Lift")).toBeEnabled();
    await advance(room, 2001);
    const offset = home ? 2001 : 3702;
    await playing(room, "film", offset);
    await button(room, "Lift").click();
    await advance(room, 5400000 - offset + 1001);
    const ended = await readRoom(room);
    expect(ended.projection.rooms[0]).toMatchObject({ powered: true, stream: null, shield: { plexOpen: !home } });
    const chain = ended.events.filter(e => e.sequence > before.sequence);
    expect(chain.filter(e => e.action === "start").map(e => e.outcome)).toEqual(["attempt", "accepted"]);
    expect(chain.filter(e => e.action === "restart" && e.source === "plex")).toHaveLength(home ? 1 : 0);
    expect(chain.filter(e => e.action === "home" && e.outcome === "attempt")).toHaveLength(home ? 1 : 0);
  }
}

async function choices(tabs: Tabs) {
  const { household, room } = tabs;
  await web(tabs, empty, "blocked");
  await preferences(household, null, { [exhaustion]: "stop" });
  await web(tabs, watched, "blocked");
  await preferences(household, watched, { [exhaustion]: "least_recently_watched" });
  await web(tabs, watched, "play");
  await playing(room, "exhausted-1-2", 0, 0);
  await advance(room, 1200000);
  await preferences(household, watched, { [exhaustion]: "" });
  await web(tabs, watched, "blocked");
  await preferences(household, null, { [exhaustion]: "random" });
  let last = "exhausted-1-2";
  for (let i = 0; i < 2; i++) {
    await web(tabs, watched, "play");
    const current = (await lounge(room)).stream!;
    expect(current.item).toMatch(/^exhausted-1-[123]$/);
    expect(current.item).not.toBe(last);
    expect(current.positionMs).toBe(0);
    last = current.item!;
    await advance(room, 1200000);
    expect((await lounge(room)).stream).toBeNull();
  }
}

test("@policies household preferences, episode grants and web confirmation", async ({ tabs }) => {
  await test.step("film defaults", () => films(tabs));
  await test.step("play on", async () => {
    await createOptions(tabs.household);
    await web(tabs, rewatch, "switch");
    await playing(tabs.room, "rewatch-1-2", 90000, 0);
    await advance(tabs.room, 1001);
    await button(tabs.room, "Stop").click();
    await expect.poll(async () => (await lounge(tabs.room)).stream).toBeNull();
    const history = (await readRoom(tabs.room)).projection.history;
    expect(history.find(entry => entry.profile === "alex" && entry.item === "rewatch-1-2"))
      .toMatchObject({ positionMs: 91001, watched: true, lastWatchedAt: 1700040000 });
  });
  await test.step("episode budget", () => episodeBudget(tabs));
  await test.step("series choices", () => choices(tabs));
  await test.step("film defaults", () => repeatFilms(tabs));
});
