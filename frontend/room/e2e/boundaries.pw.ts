// SPDX-License-Identifier: AGPL-3.0-only
import { expect, type Page } from "@playwright/test";
import { test, type Tabs } from "./fixtures";
import { film, navigate, series } from "./onboarding";
import { advance } from "./pairing";
import { chooseCard, chooseReader, manualFilm, readRoom } from "./room";

test.use({ signIn: "family" });
const button = (page: Page, name: string) => page.getByRole("button", { name, exact: true });
const rooms = async (room: Page) => (await readRoom(room)).projection.rooms;

async function place(room: Page, alias: string, label: string) {
  await chooseCard(room, alias, label);
  await button(room, "Present").click();
  await expect(button(room, "Lift")).toBeEnabled();
}

async function lift(room: Page) {
  await button(room, "Lift").click();
  await expect(button(room, "Present")).toBeEnabled();
}

async function invalid(room: Page) {
  const before = await readRoom(room);
  await chooseReader(room, "desk", "Desk");
  for (const [alias, label] of [
    ["blank", "Blank sticker"], ["disabled", "Inactive card"],
    ["unknown", "Mystery card"], ["unreadable", "Damaged sticker"],
  ]) {
    await place(room, alias, label);
    expect((await readRoom(room)).projection.readers[0].card).toBe(alias);
    await button(room, "Report again").click();
    await lift(room);
  }
  const after = await readRoom(room);
  expect(after.projection.rooms).toEqual(before.projection.rooms);
  expect(after.projection.history).toEqual(before.projection.history);
  expect(after.events.some(event => event.sequence > before.sequence
    && ["start", "playing", "wake_tv", "wake_player"].includes(event.action))).toBe(false);
  expect(after.projection.readers[0].cues.some(cue => cue.kind === "success")).toBe(false);
}

async function scopedConfirmation(room: Page) {
  await manualFilm(room);
  const manual = await readRoom(room);
  const lounge = manual.projection.rooms[0];
  expect(lounge.stream).toMatchObject({ item: "film", source: "manual", profile: "Alex" });
  for (const [reader, name] of [["desk", "Desk"], ["hall", "Hall"], ["desk", "Desk"]]) {
    await chooseReader(room, reader, name);
    await place(room, "series", series);
    await expect.poll(async () => (await rooms(room))[0].pending[0]).toMatchObject({ reader, action: "confirm" });
    expect((await rooms(room))[0].stream).toEqual(lounge.stream);
    await lift(room);
  }
  await place(room, "series", series);
  await expect.poll(async () => (await rooms(room))[0]).toMatchObject({
    ownedBy: "desk", verified: true, pending: [],
    stream: { item: "series-1-3", positionMs: 330000, profile: "Alex" },
  });
  await lift(room);
  const after = await readRoom(room);
  expect(after.events.filter(e => e.sequence > manual.sequence && e.action === "start")
    .map(e => e.outcome)).toEqual(["attempt", "accepted"]);
  const other = (view: typeof after) => view.projection.history.filter(item => item.profile === "sam");
  expect(other(after)).toEqual(other(manual));
}

async function twoRooms(room: Page) {
  await chooseReader(room, "den", "Den");
  await place(room, "film", film);
  const study = room.getByRole("group", { name: "Study TV" });
  await expect(study.getByText("Playing · Alex")).toBeVisible();
  await advance(room, 1234);
  const [lounge, den] = await rooms(room);
  expect(lounge).toMatchObject({ ownedBy: "desk", stream: { item: "series-1-3", positionMs: 331234 } });
  expect(den).toMatchObject({ ownedBy: "den", stream: { item: "film", profile: "Alex", positionMs: 1234 } });
  await button(room, "Pause").click();
  await expect(study.getByText("Paused · Alex")).toBeVisible();
  await advance(room, 5000);
  const [progressed, paused] = await rooms(room);
  expect(progressed.stream).toMatchObject({ state: "playing", positionMs: 336234 });
  expect(paused.stream).toMatchObject({ state: "paused", positionMs: 1234 });
  await lift(room);
  for (const [index, reader, name] of [[1, "den", "Den"], [0, "desk", "Desk"]] as const) {
    await chooseReader(room, reader, name);
    await button(room, "Stop").click();
    await expect.poll(async () => (await rooms(room))[index].stream).toBeNull();
  }
}

async function phone({ household, room }: Tabs) {
  const before = await readRoom(room);
  await navigate(household, "Pair cards");
  await household.getByLabel("Pairing reader").selectOption({ label: "Hall" });
  await household.getByLabel("Write tags with").selectOption("phone");
  await button(household, "Choose cards").click();
  await household.getByRole("checkbox", { name: new RegExp("^" + series + " ·") }).check();
  await button(household, "Start pairing").click();
  await chooseReader(room, "hall", "Hall");
  for (const attempt of [1, 2]) {
    await expect(household.getByText(/Place the tag on the reader/)).toBeVisible();
    await place(room, "film", film);
    await button(household, "Replace pairing").click();
    await expect(household.getByText(/Use an NFC writer/)).toBeVisible();
    await lift(room);
    expect((await readRoom(room)).projection.cards).toEqual(before.projection.cards);
    if (attempt === 1) {
      await place(room, "unknown", "Mystery card");
      await expect(button(household, "Retry card")).toBeEnabled();
      await lift(room);
      await button(household, "Retry card").click();
    }
  }
  await button(room, "Copy phone write").click();
  await expect(button(room, "Present")).toBeEnabled();
  await button(room, "Present").click();
  await expect(household.getByText(/Pairing complete/)).toBeVisible();
  await button(room, "Report again").click();
  await advance(room, 1000);
  const after = await readRoom(room);
  for (const alias of ["film", "series"]) {
    expect(after.projection.cards.find(card => card.alias === alias)).toMatchObject({
      binding: "verified", design: { title: series },
    });
  }
  expect(after.events.some(event => event.sequence > before.sequence && event.action === "start")).toBe(false);
  expect(after.projection.rooms.every(scene => !scene.stream)).toBe(true);
  await button(room, "Lift and rescan").click();
  await expect.poll(async () => (await rooms(room))[0]).toMatchObject({
    ownedBy: "hall", verified: true, stream: { profile: "Sam", positionMs: 105000, item: "series-1-1" },
  });
}

test("@boundaries invalid scans, reader confirmation, two TVs and phone retry", async ({ tabs }) => {
  await test.step("reader rejects", () => invalid(tabs.room));
  await test.step("reader confirmation", () => scopedConfirmation(tabs.room));
  await test.step("two destinations", () => twoRooms(tabs.room));
  await test.step("phone pairing", () => phone(tabs));
});
