// SPDX-License-Identifier: AGPL-3.0-only
import { expect } from "@playwright/test";
import { test } from "./fixtures";
import { chooseCard, chooseReader, readRoom } from "./room";

test("@timeline simultaneous readers, linked evidence and resumed stream", async ({ tabs }) => {
  const { room, household: other } = tabs;
  const timeline = room.getByRole("region", { name: "Evidence timeline" });
  const events = timeline.getByRole("list", { name: "Room events" });
  const present = { name: "Present", exact: true };
  const lift = { name: "Lift", exact: true };

  await test.step("two readers", async () => {
    await other.goto("/room/");
    await expect(other.getByText("Connected", { exact: true })).toBeVisible();
    await expect(room.getByRole("button", present)).toBeEnabled();
    await chooseCard(room, "unreadable", "Damaged sticker");
    await chooseReader(other, "hall", "Hall");
    await chooseCard(other, "blank", "Blank sticker");
    await Promise.all([room, other].map(tab => tab.getByRole("button", present).click()));
    await expect(room.getByRole("button", lift)).toBeEnabled();
    await expect(other.getByRole("button", lift)).toBeEnabled();
    const snapshot = await readRoom(room);
    const taps = snapshot.events.filter(event => event.action === "present" && event.source === "control" && event.outcome === "accepted");
    expect(taps.map(event => event.target).sort()).toEqual(["desk", "hall"]);
    expect(taps[0].at_ms).toBe(taps[1].at_ms);
    const id = taps.find(event => event.target === "desk")!.sequence;
    await timeline.getByRole("button", { name: "Follow chain for event " + id, exact: true }).click();
    await expect(events).toContainText("reader · desk · read");
    await expect(events).toContainText("failed");
    await expect(events).not.toContainText("hall");
    await other.getByRole("button", lift).click();
    await expect(other.getByRole("button", present)).toBeEnabled();
    await expect(events).not.toContainText("lift");
    await timeline.getByRole("button", { name: "Follow live" }).click();
    await expect(events).toContainText("reader · hall · lift");
    await timeline.getByText("Filter events", { exact: true }).click();
    await timeline.getByLabel("Reader in chain").selectOption("desk");
    await timeline.getByLabel("Outcome").selectOption("failed");
    await expect(events).toContainText("reader · desk · read");
    await expect(events).not.toContainText("hall");
    await timeline.getByRole("button", { name: "Clear filters" }).click();
  });

  await test.step("resume stream", async () => {
    const before = await readRoom(other);
    await room.getByRole("button", { name: "Clock settings" }).click();
    await room.getByRole("button", { name: "Restart Beepcorn…", exact: true }).click();
    await room.getByRole("button", { name: "Restart Beepcorn", exact: true }).click();
    await expect(other.getByText(/event stream has a gap/)).toBeVisible({ timeout: 15000 });
    await expect(other.getByText("Connected", { exact: true })).toBeVisible({ timeout: 15000 });
    await chooseReader(other, "desk", "Desk");
    await expect(other.getByRole("button", lift)).toBeEnabled({ timeout: 15000 });
    const after = await readRoom(other);
    expect(after.generation === before.generation).toBe(true);
    expect(after.epoch).toBeGreaterThan(before.epoch);
    expect(after.projection.readers.find(reader => reader.alias === "desk")?.card).toBe("unreadable");
    await other.getByRole("button", lift).click();
    await expect(events).toContainText("reader · desk · lift");
    await other.goto("/");
    await expect(other.getByText(/No cards yet/)).toBeVisible();
  });
});
