// SPDX-License-Identifier: AGPL-3.0-only
import { lstat, readFile, unlink, writeFile } from "node:fs/promises";
import { setTimeout as delay } from "node:timers/promises";
import { expect, type Page } from "@playwright/test";
import { test } from "./fixtures";
import { chooseCard, readRoom } from "./room";

test.use({ signIn: "unclaimed" });

// This one-use handoff lives exclusively on the private exchange mount. The
// host creates the code file atomically only after reset has revoked access.
async function rotatedAccess(room: Page) {
  const field = room.getByLabel("Room code");
  await expect(field).toBeVisible({ timeout: 15000 });
  await writeFile("/exchange/request", "", { flag: "wx", mode: 0o600 });
  const path = "/exchange/code";
  const deadline = performance.now() + 15000;
  for (;;) {
    try {
      const stat = await lstat(path);
      if (!stat.isFile() || stat.mode & 0o077 || stat.size > 64) throw new Error("Invalid exchange file");
      break;
    } catch (error) {
      if ((error as NodeJS.ErrnoException).code !== "ENOENT" || performance.now() >= deadline) throw error;
      await delay(100);
    }
  }
  const value = (await readFile(path, "ascii")).trimEnd();
  await unlink(path);
  if (!/^[a-zA-Z0-9_-]{43}$/.test(value)) throw new Error("Invalid rotated access");
  await field.fill(value);
  await room.getByRole("button", { name: "Unlock room" }).click();
  await expect(room.getByText("Connected", { exact: true })).toBeVisible();
}

test("@workbench record a reader fault, validate imports and replay a failed expectation", async ({ tabs }) => {
  const { room } = tabs;
  const button = (name: string) => room.getByRole("button", { name, exact: true });
  const exported = await test.step("record", async () => {
    await room.getByText("Scenarios and recordings", { exact: true }).click();
    await room.getByLabel("Recording name").fill("broken-reader");
    await button("Record scenario").click();
    await expect(button("Stop recording")).toBeEnabled();
    await room.getByText(/Faults and delays · 0/).click();
    await room.getByLabel("Fault target").selectOption("desk");
    await room.getByLabel("Operation", { exact: true }).selectOption("read");
    await room.getByLabel("Effect", { exact: true }).selectOption("fail");
    await room.getByLabel("Hits", { exact: true }).fill("2");
    await button("Add fault").click();
    await expect(button("Clear desk read")).toBeEnabled();
    await chooseCard(room, "blank", "Blank sticker");
    await button("Present").click();
    await expect(room.getByText(/1 hit left/)).toBeVisible();
    await button("Clear desk read").click();
    await expect(room.getByText(/Faults and delays · 0/)).toBeVisible();
    expect((await readRoom(room)).projection.faults).toHaveLength(0);
    await room.getByLabel("Expectation", { exact: true }).selectOption("owned");
    await room.getByLabel("Expected value").selectOption("true");
    await button("Add expectation").click();
    await expect(room.getByText("Recording · broken-reader · 4 steps", { exact: true })).toBeVisible();
    await button("Stop recording").click();
    await expect(room.getByText("Recorded · broken-reader · 4 steps", { exact: true })).toBeVisible();
    const [download] = await Promise.all([room.waitForEvent("download"), button("Download scenario").click()]);
    const bytes = await readFile(await download.path());
    const scenario = JSON.parse(bytes.toString("utf8"));
    expect(scenario.steps.map((step: { op: string }) => step.op)).toEqual(["fault", "present", "clear", "expect"]);
    return bytes;
  });
  await test.step("import", async () => {
    await room.getByLabel("Scenario preset").selectOption("film-night");
    await button("Preview preset").click();
    await expect(room.getByRole("heading", { name: "film-night" })).toBeVisible();
    const input = room.getByLabel("Import scenario");
    await input.setInputFiles({ name: "invalid.json", mimeType: "application/json",
      buffer: Buffer.from('{"version":1,"version":2,"path":"unsafe-canary"}') });
    await expect(room.getByText(/Import rejected/)).toBeVisible();
    await expect(room.getByText(/unsafe-canary/)).toHaveCount(0);
    await expect(room.getByRole("heading", { name: "film-night" })).toBeVisible();
    await input.setInputFiles({ name: "saved.json", mimeType: "application/json", buffer: exported });
    await expect(room.getByRole("heading", { name: "broken-reader" })).toBeVisible();
    await button("Replay from start…").click();
    await button("Reset for replay").click();
  });

  await test.step("rotated access", () => rotatedAccess(room));

  await test.step("replay", async () => {
    await button("Step once").click();
    await expect(room.getByText("Step 1 of 4", { exact: true })).toBeVisible();
    await button("Run remaining steps").click();
    await expect(room.getByText(/Replay failed\. broken-reader step 4, seed \d+: lounge\.owned expected True, observed False\./)).toBeVisible();
    const replay = await readRoom(room);
    expect(replay.events.some(event => event.target === "desk" && event.action === "read" && event.outcome === "failed")).toBe(true);
    expect(replay.projection.faults).toHaveLength(0);
    expect(replay.projection.rooms.every(entry => !entry.verified && !entry.stream)).toBe(true);
  });
});
