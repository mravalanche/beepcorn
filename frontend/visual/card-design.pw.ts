// SPDX-License-Identifier: AGPL-3.0-only
import { expect, test } from "@playwright/test";

for (const width of [390, 1440]) {
  for (const theme of ["light", "dark"]) {
    test(`card designer · ${theme} at ${width}px`, async ({ page }) => {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 1000 });
      await page.route(/\/api\/v1\/cards\/12\/(?:plex-artwork\/[^/]+|design-revisions\/3\/artwork)$/, (route) =>
        route.fulfill({ contentType: "image/png", body: Buffer.from(
          "iVBORw0KGgoAAAANSUhEUgAAABQAAAAeCAIAAACjcKk8AAAAIUlEQVR4nGPU6w5nIBcwka1zVPOo5lHNo5pHNY9qHgKaAXQpAUxGiz+bAAAAAElFTkSuQmCC",
          "base64",
        ) }));
      await page.goto(`/iframe.html?id=cards-designer--${theme}&viewMode=story`);
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      await expect(page.getByRole("heading", { name: "Card designer" })).toBeVisible();
      const template = page.getByLabel("Template");
      await template.focus();
      await expect(template).toBeFocused();
      await template.selectOption("branded");
      await page.getByLabel("Artwork crop").selectOption("fit");
      const preview = page.getByRole("figure", { name: "Card preview" });
      await expect(preview).toHaveAttribute("data-template", "branded");
      await expect(preview).toHaveAttribute("data-crop", "fit");
      await page.getByRole("button", { name: "Save design" }).click();
      await expect(page.getByText("Design saved.")).toBeVisible();
      await page.getByRole("button", { name: "Load Plex posters" }).click();
      await expect(page.getByLabel("Plex poster")).toHaveValue("a".repeat(64));
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
      await page.getByRole("button", { name: "Save artwork" }).click();
      await expect(page.getByText("Artwork saved.")).toBeVisible();
      await expect(preview.locator("img[src$='/design-revisions/3/artwork']")).toBeVisible();
    });
  }
}
