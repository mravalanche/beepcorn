// SPDX-License-Identifier: AGPL-3.0-only
import { expect, test } from "@playwright/test";

for (const width of [390, 1440]) {
  for (const theme of ["light", "dark"]) {
    test(`print workspace · ${theme} at ${width}px`, async ({ page }) => {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 1000 });
      await page.goto(`/iframe.html?id=print-queue--${theme}&viewMode=story`);
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      const preview = page.getByRole("img", { name: "Sheet 1 of 1" });
      await expect(preview).toBeVisible();
      const add = page.getByRole("button", { name: "Add card" });
      await add.focus();
      await page.keyboard.press("Enter");
      await expect(page.getByText("Print queue · 4")).toBeVisible();
      await page.getByLabel("Shift right (mm)").fill("1");
      await expect(preview.locator("g[transform]").first()).toHaveAttribute("transform", "translate(6 5)");
      await page.getByRole("button", { name: "Save queue and settings" }).click();
      await expect(page.getByText("Queue and settings saved.")).toBeVisible();
      await page.getByRole("button", { name: "Mark all printed" }).click();
      await expect(page.getByText("Printed", { exact: true })).toHaveCount(4);
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
    });
  }
}
