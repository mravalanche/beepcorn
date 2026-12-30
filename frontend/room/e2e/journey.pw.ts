// SPDX-License-Identifier: AGPL-3.0-only
import { expect, type Page } from "@playwright/test";
import type { Snapshot } from "../client";
import { createAndPrint } from "./cards";
import { test, type Tabs } from "./fixtures";
import { film, firstInstallation, navigate, series } from "./onboarding";
import { advance, configurePlayback, saveWriter, verifyAndLift, writeCard } from "./pairing";
import { chooseReader, readRoom } from "./room";

const lounge = (view: Snapshot) => view.projection.rooms.find(item => item.alias === "lounge")!;
const desk = (view: Snapshot) => view.projection.readers.find(item => item.alias === "desk")!;
const clientHistory = (view: Snapshot, alias: string) => view.projection.history.filter(item => item.profile === alias);
const starts = (view: Snapshot) => view.events.filter(event => event.action === "playing" && event.outcome === "applied");

async function setup(tabs: Tabs, title: string) {
  await firstInstallation(tabs);
  await createAndPrint(tabs.household);
  await saveWriter(tabs);
  await writeCard(tabs, title);
  await verifyAndLift(tabs);
  if (title === series) await test.step("print after pairing", async () => {
    await navigate(tabs.household, "Print");
    await tabs.household.getByRole("button", { name: /^Mark printed · 8\./ }).click();
    await expect(tabs.household.getByText("Print status updated.")).toBeVisible();
  });
  await configurePlayback(tabs);
}

async function activity(household: Page) {
  await navigate(household, "Activity");
  const history = household.getByRole("region", { name: "Activity history" });
  await history.getByLabel("Event type").selectOption("playback_outcome");
  await history.getByLabel("Reader", { exact: true }).selectOption({ label: "Desk" });
  await expect(history.getByRole("listitem").filter({ hasText: "Playback result" }).first()).toContainText("Succeeded");
}

async function begin({ household, room }: Tabs, isSeries: boolean) {
  const before = await readRoom(room);
  const other = clientHistory(before, "sam");
  expect(lounge(before).powered).toBe(false);
  expect(lounge(before).shield.awake).toBe(false);
  expect(lounge(before).input).not.toBe(lounge(before).shield.input);
  const card = before.projection.cards.find(entry => entry.alias === "blank");
  expect(card).toMatchObject({ binding: "verified", design: { title: isSeries ? series : film, revision: 3, printed: true } });
  await room.getByRole("button", { name: "Present", exact: true }).click();
  const screen = room.getByRole("group", { name: "Lounge TV" });
  await expect(screen.getByText("Playing · Alex")).toBeVisible();
  await room.getByRole("button", { name: "Report again" }).click();
  await expect.poll(async () => (await readRoom(room)).events.filter(event =>
    event.sequence > before.sequence && event.source === "app" && event.action === "scan"
  ).map(event => event.outcome)).toEqual(["success", "ignored"]);
  const playing = await readRoom(room);
  const chain = playing.events.filter(event => event.sequence > before.sequence);
  expect(chain.filter(event => ["tv", "shield"].includes(event.source) && event.outcome === "applied")
    .map(event => event.action)).toEqual(["wake_player", "wake_tv", "select_input", "launch_plex"]);
  expect(starts(playing)).toHaveLength(1);
  const offset = isSeries ? 330000 : 355000;
  expect(lounge(playing)).toMatchObject({
    powered: true, shield: { awake: true, ready: true, plexOpen: true }, input: "HDMI 1", ownedBy: "desk",
    verified: true, observedProfile: "alex", observedItem: isSeries ? "series-1-3" : "film",
    stream: { profile: "Alex", positionMs: offset, state: "playing", source: "beepcorn" },
  });
  expect(playing.projection.rooms.filter(item => item.stream)).toHaveLength(1);
  expect(desk(playing).cues.filter(cue => cue.outcome === "delivered").map(cue => cue.kind)).toEqual(["read", "success"]);
  await room.getByText("Reader, sticker and cues", { exact: true }).click();
  const cues = room.getByRole("list", { name: "Recent cues" });
  await expect(cues).toContainText("Read acknowledged · delivered");
  await expect(cues).toContainText("Playback verified · delivered");
  await activity(household);
  await advance(room, 3333);
  const progressed = await readRoom(room);
  expect(lounge(progressed).stream?.positionMs).toBe(offset + 3333);
  expect(clientHistory(progressed, "sam")).toEqual(other);
  return other;
}

async function finish(room: Page, isSeries: boolean) {
  const current = lounge(await readRoom(room));
  if (isSeries) expect(current.remainingEpisodes).toBe(1);
  await advance(room, current.stream!.durationMs - current.stream!.positionMs);
  if (isSeries) {
    await expect.poll(async () => lounge(await readRoom(room)).stream?.item).toBe("series-2-1");
    const second = lounge(await readRoom(room));
    expect(second).toMatchObject({
      remainingEpisodes: 0, verified: true, ownedBy: "desk",
      stream: { positionMs: 0, profile: "Alex", source: "beepcorn" },
    });
    await advance(room, second.stream!.durationMs);
  }
  await expect.poll(async () => lounge(await readRoom(room)).pending[0]?.action).toBe("off");
  const idle = await readRoom(room);
  expect(lounge(idle).stream).toBeNull();
  expect(lounge(idle).pending[0].deadlineMs).toBe(idle.now_ms + 10000);
  expect(starts(idle)).toHaveLength(isSeries ? 2 : 1);
  await advance(room, 9999);
  expect(lounge(await readRoom(room)).powered).toBe(true);
  await advance(room, 1);
  await expect(room.getByRole("button", { name: "TV on" })).toBeEnabled();
  const ended = await readRoom(room);
  expect(lounge(ended).powered).toBe(false);
  expect(ended.events.filter(event => event.action === "off" && event.outcome === "applied")).toHaveLength(1);
  const alex = clientHistory(ended, "alex");
  for (const alias of isSeries ? ["series-1-3", "series-2-1"] : ["film"]) {
    expect(alex.find(item => item.item === alias)?.watched).toBe(true);
  }
  if (isSeries) expect(alex.find(item => item.item === "series-2-2")?.watched).toBe(false);
  return ended;
}

async function restart({ household, room }: Tabs, before: Snapshot, title: string) {
  const button = (name: string) => room.getByRole("button", { name, exact: true });
  await button("Clock settings").click();
  await button("Restart Beepcorn…").click();
  await button("Restart Beepcorn").click();
  await expect(room.getByText(/event stream has a gap/)).toBeVisible({ timeout: 15000 });
  await expect(button("Report again")).toBeEnabled({ timeout: 15000 });
  const after = await readRoom(room);
  expect(after.epoch).toBeGreaterThan(before.epoch);
  expect(after.projection.history).toEqual(before.projection.history);
  expect(after.projection.cards).toEqual(before.projection.cards);
  expect(desk(after).pairing).toBeUndefined();
  expect(desk(after).card).toBe("blank");
  expect(lounge(after)).toMatchObject({ verified: false, ownedBy: null, pending: [], stream: null });
  await household.reload();
  await activity(household);
  await navigate(household, "Settings");
  await expect(household.getByLabel("Episode limit")).toHaveValue("2");
  await expect(household.getByLabel("After playback finishes")).toHaveValue("off");
  await expect(household.getByText("2 Plex libraries are configured.")).toBeVisible();
  await navigate(household, "Library");
  await household.getByLabel("Search library").fill(title);
  await expect(household.getByText(title, { exact: true })).toBeVisible();
  await navigate(household, "Cards");
  const saved = household.getByRole("article").filter({ hasText: title });
  await expect(saved.getByText("Paired", { exact: true })).toBeVisible();
  await expect(saved.getByText("Printed", { exact: true })).toBeVisible();
  await expect(saved.locator("img")).toHaveAttribute("src", /\/design-revisions\/3\/artwork$/);
  await navigate(household, "Print");
  await expect(household.getByRole("list", { name: "Queued revisions" }).getByRole("listitem")).toHaveCount(9);
  await chooseReader(room, "desk", "Desk");
  await button("Report again").click();
  await expect.poll(async () => (await readRoom(room)).events.some(event =>
    event.sequence > after.sequence && event.action === "report" && event.outcome === "applied")).toBe(true);
  await advance(room, 300001);
  const held = await readRoom(room);
  expect(lounge(held)).toMatchObject({ powered: false, stream: null, pending: [], verified: false });
  expect(held.events.filter(event => event.sequence > after.sequence && ["playing", "start"].includes(event.action))).toHaveLength(0);
  await button("Lift and rescan").click();
  await expect(room.getByRole("group", { name: "Lounge TV" }).getByText("Playing · Alex")).toBeVisible();
}

for (const [variant, title] of [["series", series], ["film", film]] as const) {
  test("@journey-" + variant + " clean install, playback and restart", async ({ tabs }) => {
    await setup(tabs, title);
    const other = await test.step("playback", () => begin(tabs, variant === "series"));
    const ended = await test.step("natural end", () => finish(tabs.room, variant === "series"));
    expect(clientHistory(ended, "sam")).toEqual(other);
    await test.step("restart", () => restart(tabs, ended, title));
  });
}
