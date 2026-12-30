// SPDX-License-Identifier: AGPL-3.0-only
import { expect, type Page } from "@playwright/test";
import { test, type Tabs } from "./fixtures";
import { film, navigate, series } from "./onboarding";
import { advance } from "./pairing";
import { chooseCard, chooseReader, manualFilm, readRoom } from "./room";

test.use({ signIn: "family" });
const button = (page: Page, name: string) => page.getByRole("button", { name, exact: true });

async function readbackFault(room: Page, effect: "duplicate" | "drop") {
  await room.getByLabel("Fault target").selectOption("desk");
  await room.getByLabel("Operation", { exact: true }).selectOption("readback");
  await room.getByLabel("Effect", { exact: true }).selectOption(effect);
  await button(room, "Add fault").click();
  await expect(button(room, "Clear desk readback")).toBeEnabled();
}

async function batch({ household, room }: Tabs, end: "cancel" | "expire") {
  const [first, firstLabel, second, secondLabel] = end === "cancel"
    ? ["blank", "Blank sticker", "spare", "Spare sticker"]
    : ["spare", "Spare sticker", "unknown", "Mystery card"];
  await navigate(household, "Pair cards");
  await household.getByLabel("Pairing reader").selectOption({ label: "Desk" });
  await household.getByLabel("Write tags with").selectOption("writer");
  await button(household, "Choose cards").click();
  for (const title of [film, series]) {
    await household.getByRole("checkbox", { name: new RegExp("^" + title + " ·") }).check();
  }
  await button(household, "Start pairing").click();
  await expect(household.getByText(/Place the tag on the reader/)).toBeVisible();
  await readbackFault(room, "duplicate");
  const start = await readRoom(room);
  await chooseCard(room, first, firstLabel);
  await button(room, "Present").click();
  await expect(room.getByText(/Checking sticker/)).toBeVisible();
  await advance(room, 999);
  expect((await readRoom(room)).projection.cards.find(card => card.alias === first)?.binding).toBe("unpaired");
  await advance(room, 1);
  await expect(household.getByText(/Tag verified. Lift it/)).toBeVisible();
  await button(room, "Report again").click();
  await expect(button(room, "Lift")).toBeEnabled();
  const partial = await readRoom(room);
  expect(partial.events.filter(e =>
    e.sequence > start.sequence && e.action === "readback" && e.outcome === "observed")).toHaveLength(2);
  expect(partial.projection.readers[0].pairing).toBe("remove");
  expect(partial.projection.cards.find(card => card.alias === first))
    .toMatchObject({ design: { title: film }, binding: "verified" });
  await button(room, "Lift").click();
  await expect(household.getByText(/Place the tag on the reader/)).toBeVisible();
  await chooseCard(room, second, secondLabel);
  await button(room, "Present").click();
  await expect(room.getByText(/Checking sticker/)).toBeVisible();
  // Wait for the household poll to receive the same session version before cancellation.
  await expect(household.getByText(/while Beepcorn checks the written ID/)).toBeVisible();
  await advance(room, 501);
  if (end === "cancel") {
    await button(household, "Cancel pairing").click();
    await expect(household.getByText(/Pairing cancelled/)).toBeVisible();
  } else await readbackFault(room, "drop");
  await advance(room, 300000);
  if (end === "expire") await expect(household.getByText(/The session expired/)).toBeVisible();
  await expect(household.getByRole("heading", { name: "1 of 2 verified" })).toBeVisible();
  await button(room, "Report again").click();
  await button(room, "Lift").click();
  await expect(button(room, "Present")).toBeEnabled();
  const after = await readRoom(room);
  const verified = (view: typeof after) => view.projection.cards.filter(card => card.binding === "verified");
  expect(verified(after)).toEqual(verified(partial));
  expect(verified(after)).toHaveLength(verified(start).length + 1);
  expect(after.projection.faults).toHaveLength(0);
  expect(after.events.some(e => e.sequence > start.sequence && e.action === "start")).toBe(false);
  await navigate(household, "View cards");
}

async function unrelated({ household, room }: Tabs) {
  await navigate(household, "Settings");
  await household.getByLabel("After playback finishes").selectOption("off");
  await household.getByLabel(/Delay before returning home/).fill("2");
  await button(household, "Save playback defaults").click();
  await expect(household.getByText("Playback preferences saved.")).toBeVisible();
  await chooseReader(room, "den", "Den");
  await manualFilm(room, "Study", 40000);
  const start = await readRoom(room);
  await chooseReader(room, "desk", "Desk");
  await chooseCard(room, "series", series);
  await button(room, "Present").click();
  await expect(room.getByRole("group", { name: "Lounge TV" }).getByText("Playing · Alex")).toBeVisible();
  await advance(room, 5001);
  await button(room, "Pause").click();
  await button(room, "Report again").click();
  await advance(room, 3000);
  const [lounge, study] = (await readRoom(room)).projection.rooms;
  expect(lounge.stream).toMatchObject({ item: "series-1-3", positionMs: 335001, state: "paused" });
  expect(study).toMatchObject({ verified: false, stream: { source: "manual", positionMs: 48001 } });
  await button(room, "Resume").click();
  await expect(button(room, "Pause")).toBeEnabled();
  await advance(room, 870000);
  const after = await readRoom(room);
  expect(after.projection.rooms[0].stream).toBeNull();
  expect(after.projection.rooms[1].stream).toMatchObject({
    item: "film", profile: "Alex", state: "playing", source: "manual", positionMs: 918001,
  });
  const actions = after.events.filter(e => e.sequence > start.sequence);
  expect(actions.some(e => ["home", "off"].includes(e.action))).toBe(false);
  expect(actions.filter(e => e.action === "start").map(e => e.target)).toEqual(["lounge", "lounge"]);
}

test("@recovery partial batches and unrelated manual session", async ({ tabs }) => {
  await chooseReader(tabs.room, "desk", "Desk");
  await tabs.room.getByText(/Faults and delays · 0/).click();
  await test.step("partial batch", () => batch(tabs, "cancel"));
  await test.step("partial batch", () => batch(tabs, "expire"));
  await test.step("unrelated stream", () => unrelated(tabs));
});
