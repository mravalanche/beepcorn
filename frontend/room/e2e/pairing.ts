// SPDX-License-Identifier: AGPL-3.0-only
import { expect, type Page } from "@playwright/test";
import { test, type Tabs } from "./fixtures";
import { film, navigate } from "./onboarding";
import { chooseCard, chooseReader, readRoom } from "./room";

export async function advance(room: Page, milliseconds: number) {
  const before = await readRoom(room);
  expect(before.speed).toBe(0);
  await room.getByRole("button", { name: "Clock settings" }).click();
  const clock = room.getByRole("dialog", { name: "Virtual clock" });
  await clock.getByLabel("Advance by (ms)").fill(String(milliseconds));
  await clock.getByRole("button", { name: "Advance", exact: true }).click();
  await expect.poll(async () => (await readRoom(room)).now_ms).toBe(before.now_ms + milliseconds);
  await clock.getByRole("button", { name: "Close", exact: true }).click();
}

export async function saveWriter({ household, room }: Tabs) {
  await test.step("writer setup", async () => {
    await navigate(household, "Settings");
    await household.getByLabel("Reader name").fill("Desk");
    await household.getByLabel("Home Assistant device ID").fill("desk");
    await household.getByLabel("Reader role").selectOption("programming");
    await household.getByRole("button", { name: "Save reader" }).click();
    await expect(household.getByText("Reader saved.")).toBeVisible();
    await expect(room.getByText(/Desk · Programming only · Empty/)).toBeVisible();
    const state = await readRoom(room);
    expect(state.projection.ha).toMatchObject({ ready: true, entitySubscriptions: 1, tagSubscriptions: 1 });
    expect(state.projection.readers.find(reader => reader.alias === "desk")?.role).toBe("programming");
  });
}

export async function writeCard({ household, room }: Tabs, title: string, prop = "blank") {
  await test.step("writing", async () => {
    await navigate(household, "Cards");
    await navigate(household, "Pair cards");
    await household.getByLabel("Pairing reader").selectOption({ label: "Desk" });
    await household.getByLabel("Write tags with").selectOption("writer");
    await household.getByRole("button", { name: "Choose cards" }).click();
    const choice = household.getByRole("checkbox", { name: new RegExp("^" + title + " ·") });
    await expect(choice).toHaveAccessibleName(title === film ? /Needs pairing · Printed$/ : /Needs pairing · Not printed$/);
    await choice.check();
    await household.getByRole("button", { name: "Start pairing" }).click();
    await expect(household.getByText(/Place the tag on the reader/)).toBeVisible();
    await expect(room.getByText(/Pairing in Beepcorn/)).toBeVisible();
    await chooseReader(room, "desk", "Desk");
    await chooseCard(room, prop, prop === "blank" ? "Blank sticker" : "Spare sticker");
    await room.getByRole("button", { name: "Present", exact: true }).click();
    await expect(room.getByText(/Checking sticker/)).toBeVisible();
    await expect(household.getByText(/while Beepcorn checks the written ID/)).toBeVisible();
    await advance(room, 500);
    await expect(room.getByText("Sticker written.", { exact: true })).toBeVisible();
    const pending = await readRoom(room);
    expect(pending.projection.cards.find(card => card.alias === prop)).toMatchObject({
      label: prop === "blank" ? "Sticker 1" : "Sticker 2", sticker: "written", binding: "unpaired",
    });
    expect(pending.projection.readers.find(reader => reader.alias === "desk")?.pairing).toBe("verify");
  });
}

export async function verifyAndLift({ household, room }: Tabs, prop = "blank") {
  await test.step("verification", async () => {
    await advance(room, 500);
    await expect(household.getByText(/Pairing complete/)).toBeVisible();
    await expect(room.getByText(/Pairing verified/)).toBeVisible();
    const confirmed = await readRoom(room);
    expect(confirmed.projection.cards.find(card => card.alias === prop)?.binding).toBe("verified");
    expect(confirmed.projection.rooms.every(destination => !destination.stream)).toBe(true);
    expect(confirmed.events.some(event => event.action === "start")).toBe(false);
    await room.getByRole("button", { name: "Lift", exact: true }).click();
    await expect(room.getByRole("button", { name: "Present", exact: true })).toBeEnabled();
  });
}

export async function configurePlayback({ household, room }: Tabs) {
  await test.step("destinations", async () => {
    await navigate(household, "Settings");
    await household.getByLabel("Destination name").fill("Lounge");
    await household.getByLabel("Television entity ID").fill("media_player.lounge_tv");
    await household.getByLabel("Input entity ID").fill("select.lounge_input");
    await household.getByLabel("Input source").fill("HDMI 1");
    await household.getByLabel("Player entity ID").fill("media_player.shield");
    await household.getByRole("button", { name: "Save destination" }).click();
    await expect(household.getByText("Destination saved.")).toBeVisible();
    const reader = household.getByLabel("Saved reader");
    await reader.selectOption({ label: "Desk" });
    for (const name of ["Desk", "Hall"]) {
      if (name === "Hall") {
        await reader.selectOption("");
        await household.getByLabel("Reader name").fill(name);
        await household.getByLabel("Home Assistant device ID").fill("hall");
      }
      await household.getByLabel("Reader role").selectOption(name === "Desk" ? "both" : "playback");
      await household.getByLabel("Playback destination", { exact: true }).selectOption({ label: "Lounge" });
      await household.getByLabel("Plex profile ID").fill(name === "Desk" ? "701" : "702");
      await household.getByRole("button", { name: "Save reader" }).click();
      await expect(household.getByText("Reader saved.")).toBeVisible();
    }
    await expect(room.getByText(/Desk · Alex · Lounge · Empty/)).toBeVisible();
    const view = await readRoom(room);
    expect(view.projection.readers.find(item => item.alias === "desk")).toMatchObject({
      role: "both", profile: "Alex", destination: "Lounge",
    });
    expect(view.projection.readers.find(item => item.alias === "hall")).toMatchObject({
      role: "playback", profile: "Sam", destination: "Lounge",
    });
  });
}
