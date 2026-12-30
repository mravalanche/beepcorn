// SPDX-License-Identifier: AGPL-3.0-only
import { expect, test } from "@playwright/test";

for (const width of [390, 1440]) {
  for (const theme of ["light", "dark"]) {
    test(`stored collection and library · ${theme} at ${width}px`, async ({ page }) => {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 1000 });
      await page.goto(`/iframe.html?id=collection-stored-media--cards-${theme}&viewMode=story`);
      await expect(page.getByRole("heading", { name: "Cards", exact: true })).toBeVisible();
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      await expect(page.getByRole("article")).toHaveCount(2);
      if (width === 390) await page.getByRole("button", { name: "Filters" }).click();
      const print = page.getByLabel("Print status");
      await print.focus();
      await expect(print).toBeFocused();
      await print.selectOption("true");
      await expect(page.getByRole("article")).toHaveCount(1);
      if (width === 390) {
        await page.getByRole("button", { name: "Filters (1)" }).click();
        await expect(print).toBeHidden();
        await expect(page.getByRole("article")).toHaveCount(1);
      }
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);

      await page.goto(`/iframe.html?id=collection-stored-media--library-${theme}&viewMode=story`);
      await expect(page.getByRole("heading", { name: "Library", exact: true })).toBeVisible();
      await page.getByRole("button", { name: "Refresh library" }).click();
      await expect(page.getByRole("alert")).toContainText("cached library");
      const film = page.getByRole("checkbox", { name: "Select Evening Express" });
      await film.focus();
      await page.keyboard.press("Space");
      await expect(film).toBeChecked();
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
      await page.getByRole("button", { name: "Create cards" }).click();
      await expect(page.getByText("Created 1 card.")).toBeVisible();
    });
  }
}
