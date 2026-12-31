// SPDX-License-Identifier: AGPL-3.0-only
import { expect, type Page } from "@playwright/test";
import type { Snapshot } from "../client";

export async function readRoom(room: Page): Promise<Snapshot> {
  return room.evaluate(async () => {
    const response = await fetch("/room/api/v1/snapshot", { cache: "no-store" });
    if (!response.ok) throw new Error("Room snapshot unavailable");
    return response.json();
  });
}

export async function chooseCard(room: Page, alias: string, label: string) {
  const picker = room.getByLabel("Physical card", { exact: true });
  if (await picker.isVisible()) await picker.selectOption(alias);
  else await room.getByRole("button", { name: "Select " + label, exact: true }).click();
}

export async function chooseReader(room: Page, alias: string, name: string) {
  const picker = room.getByLabel("Reader", { exact: true });
  if (await picker.isVisible()) await picker.selectOption(alias);
  else await room.getByRole("button", { name: "Select " + name + " reader", exact: true }).click();
}

export async function manualFilm(room: Page, destination = "Lounge", startMs = 0) {
  const button = (name: string) => room.getByRole("button", { name, exact: true });
  const state = async () => (await readRoom(room)).projection.rooms.find(item => item.name === destination);
  await button("TV on").click();
  await expect(button("TV off")).toBeEnabled();
  await room.getByText("Input, seek and Shield controls", { exact: true }).click();
  const input = room.getByLabel("TV input");
  await input.selectOption("HDMI 1");
  await expect(input).toHaveValue("HDMI 1");
  await expect.poll(async () => (await state())?.input).toBe("HDMI 1");
  await button("Wake Shield").click();
  await expect(button("Sleep Shield")).toBeEnabled();
  await button("Launch Plex").click();
  await expect(button("Close Plex")).toBeEnabled();
  await room.getByText("Client and history", { exact: true }).click();
  const profile = room.getByLabel("Active Plex client");
  await profile.selectOption("alex");
  await expect(profile).toHaveValue("alex");
  await expect.poll(async () => (await state())?.clientProfile).toBe("alex");
  await room.getByLabel("Film or episode").selectOption("film");
  await room.getByLabel("Start at (ms)").fill(String(startMs));
  await button("Start manual playback").click();
  await expect.poll(async () => (await state())?.stream?.state).toBe("playing");
  await expect.poll(async () => (await state())?.observation).toBe("current");
  await expect.poll(async () => (await state())?.shield.plexOpen).toBe(true);
  const tv = room.getByRole("group", { name: destination + " TV" });
  await expect(tv.getByText("Playing · Alex")).toBeVisible();
  return tv;
}
