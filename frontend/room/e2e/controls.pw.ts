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
    await expect(tv.getByRole("progressbar")).toHaveAttribute("value", "5000");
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
