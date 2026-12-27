// SPDX-License-Identifier: AGPL-3.0-only
import { expect, test } from "@playwright/test";

for (const width of [390, 1440]) {
  for (const theme of ["light", "dark"]) {
    test(`reference collection · ${theme} at ${width}px`, async ({ page }) => {
      const errors: string[] = [];
      page.on("pageerror", (error) => errors.push(error.message));
      await page.setViewportSize({ width, height: width === 390 ? 844 : 1000 });
      await page.goto(`/iframe.html?id=cards-reference-collection--${theme}&viewMode=story`);
      await expect(page.getByRole("heading", { name: "Reference collection" })).toBeVisible();
      await expect(page.getByRole("article")).toHaveCount(6);
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      await page.evaluate(async () => {
        await document.fonts.ready;
        const atlas = new Image();
        atlas.src = "/assets/fixture-posters.webp";
        await atlas.decode();
      });
      const columns = await page.locator(".ui-media-grid").evaluate((grid) =>
        getComputedStyle(grid).gridTemplateColumns.split(" ").length,
      );
      expect(columns).toBe(width === 390 ? 2 : 4);
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
      expect(errors).toEqual([]);
      await expect(page).toHaveScreenshot(`collection-${theme}-${width}.png`);

      const search = page.getByRole("searchbox", { name: "Search cards" });
      await search.focus();
      await expect(search).toBeFocused();
      await search.fill("orb");
      await expect(page.getByRole("article")).toHaveCount(1);
      await expect(page.getByText("Greenhouse Orbit")).toBeVisible();
    });
  }
}
