// SPDX-License-Identifier: AGPL-3.0-only
import { expect } from "@playwright/test";
import type { Snapshot } from "../client";
import { test } from "./fixtures";
import { firstInstallation } from "./onboarding";
import { chooseCard, manualFilm, readRoom } from "./room";

test("@controls physical reports, manual remote and reset", async ({ tabs }) => {
  const { room, household } = tabs;
  const button = (name: string) => room.getByRole("button", { name, exact: true });
  await firstInstallation(tabs);
  await expect.poll(async () => (await readRoom(room)).projection.ha.ready).toBe(true);
  await test.step("physical reports", async () => {
    await expect(button("Present")).toBeEnabled();
    await chooseCard(room, "blank", "Blank sticker");
    await button("Present").click();
    await expect(room.getByText(/Desk · Unassigned · Waiting for a lift/)).toBeVisible();
    const held = await readRoom(room);
    expect(held.projection.readers.find(reader => reader.alias === "desk")?.card).toBe("blank");
    await button("Report again").click();
    await expect.poll(async () => (await readRoom(room)).events.some(entry =>
      entry.sequence > held.sequence && entry.action === "report" && entry.target === "desk"
        && entry.outcome === "applied")).toBe(true);
    await button("Lift").click();
    await expect(button("Present")).toBeEnabled();
  });

  await test.step("physical reports", async () => {
    await room.getByText("Faults and delays · 0").click();
    await room.getByLabel("Fault target").selectOption("desk");
    await room.getByLabel("Operation", { exact: true }).selectOption("scan");
    await room.getByLabel("Effect", { exact: true }).selectOption("barrier");
    await room.getByLabel("Barrier name").fill("private-marker");
    await button("Add fault").click();
    await expect(button("Clear desk scan")).toBeEnabled();
    await chooseCard(room, "unknown", "Mystery card");
    await button("Present").click();
    await expect(room.getByText("Waiting at barrier")).toBeVisible();
    // A fresh viewer only knows the operation, never the gate name.
    await room.reload();
    await expect(room.getByText("Connected", { exact: true })).toBeVisible();
    await room.getByText("Faults and delays · 1 · 1 waiting").click();
    await expect(room.getByLabel("Barrier to release")).not.toHaveValue("private-marker");
    const held = await readRoom(room);
    expect(JSON.stringify(held).includes("private-marker")).toBe(false);
    expect(held.projection.faults[0]).toMatchObject({ target: "desk", on: "scan", waiting: true });
    await button("Cancel and clear desk scan").click();
    await expect(room.getByText("Faults and delays · 0")).toBeVisible();
    const cleared = await readRoom(room);
    expect(cleared.events.some(entry => entry.sequence > held.sequence && entry.source === "fault"
      && entry.target === "desk" && entry.action === "clear" && entry.outcome === "cancelled")).toBe(true);
    expect(cleared.events.some(entry => entry.sequence > held.sequence && entry.action === "scan"
      && entry.source === "app")).toBe(false);
    await button("Lift").click();
    await expect(button("Present")).toBeEnabled();
    // Dropping the tag leaves a gap in the serials. The lift must trigger
    // fresh subscriptions before another device can be observed safely.
    await expect.poll(async () => (await readRoom(room)).projection.ha.ready).toBe(false);
    await button("+5 s").click();
    await expect.poll(async () => (await readRoom(room)).projection.ha.ready).toBe(true);
    expect((await readRoom(room)).events.some(entry => entry.sequence > held.sequence
      && entry.action === "scan" && entry.source === "app")).toBe(false);
  });

  await test.step("manual playback", async () => {
    const tv = await manualFilm(room);
    await button("Pause").click();
    await expect(tv.getByText("Paused · Alex")).toBeVisible();
    const paused = await readRoom(room);
    await button("+5 s").click();
    await expect.poll(async () => (await readRoom(room)).now_ms).toBe(paused.now_ms + 5000);
    const after = await readRoom(room);
    const stream = (view: Snapshot) => view.projection.rooms.find(item => item.alias === "lounge")?.stream;
    expect(stream(after)).toMatchObject({ item: "film", state: "paused", source: "manual", positionMs: stream(paused)?.positionMs });
    await button("Resume").click();
    await expect(tv.getByText("Playing · Alex")).toBeVisible();
    await button("+5 s").click();
    const progress = tv.getByRole("progressbar");
    await expect(progress).toHaveAttribute("value", "5000");
    await button("Simulate buffering").click();
    await expect(tv.getByText("Buffering · Alex")).toBeVisible();
    const buffering = await readRoom(room);
    await button("+5 s").click();
    await expect.poll(async () => (await readRoom(room)).now_ms).toBe(buffering.now_ms + 5000);
    expect(stream(await readRoom(room))).toMatchObject({ state: "buffering", positionMs: 5000 });
    await expect(progress).toHaveAttribute("value", "5000");
    await button("Resume").click();
    await expect(tv.getByText("Playing · Alex")).toBeVisible();
    await button("+5 s").click();
    await expect(progress).toHaveAttribute("value", "10000");
  });

  await test.step("device connection", async () => {
    await room.getByText("Device connections", { exact: true }).click();
    await button("Disconnect Home Assistant").click();
    await expect(button("Connect Home Assistant")).toBeEnabled();
    expect((await readRoom(room)).projection.ha.online).toBe(false);
    await button("Connect Home Assistant").click();
    await expect(button("Disconnect Home Assistant")).toBeEnabled();
  });

  await test.step("clean reset", async () => {
    await button("Clock settings").click();
    await button("Reset room…").click();
    await expect(room.getByRole("dialog", { name: "Reset the simulation?" })).toBeVisible();
    await room.keyboard.press("Escape");
    await expect(button("Clock settings")).toBeFocused();
    await button("Clock settings").click();
    await button("Reset room…").click();
    await button("Reset room").click();
    await expect(room.getByLabel("Room code")).toBeVisible({ timeout: 15000 });
    await expect.poll(async () => household.evaluate(async () => {
      const response = await fetch("/api/v1/auth/status", { cache: "no-store" });
      return response.ok ? (await response.json()).mode : "waiting";
    })).toBe("unclaimed");
    await household.reload();
    await expect(household.getByLabel("Setup secret")).toBeVisible();
  });
});
