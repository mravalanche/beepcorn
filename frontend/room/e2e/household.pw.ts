// SPDX-License-Identifier: AGPL-3.0-only
import { expect } from "@playwright/test";
import { test } from "./fixtures";

test("@smoke clean household through the simulation gateway", async ({ tabs }) => {
  const { household, room } = tabs;
  await test.step("settings", async () => {
    await household.getByRole("link", { name: "Settings", exact: true }).click();
    const limit = household.getByLabel("Episode limit");
    await expect(limit).toHaveValue("1");
    await limit.fill("2");
    await household.getByRole("button", { name: "Save playback defaults" }).click();
    await expect(household.getByText("Playback preferences saved.")).toBeVisible();
    await household.reload();
    await expect(limit).toHaveValue("2");
  });

  await test.step("navigation", async () => {
    await household.getByRole("button", { name: "Guided sign-in" }).click();
    await expect(household.getByText("Could not start Plex sign-in. Try again.")).toBeVisible();
    await expect(household.getByRole("link", { name: "Open Plex sign-in" })).toHaveCount(0);
    await room.reload();
    await expect(room.getByText("Connected", { exact: true })).toBeVisible();
  });
});
