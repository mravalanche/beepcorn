// SPDX-License-Identifier: AGPL-3.0-only
import { expect, test } from "@playwright/test";

for (const width of [390, 1440]) {
  for (const theme of ["light", "dark"]) {
    test(`pairing wizard · ${theme} at ${width}px`, async ({ page }) => {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 1000 });
      await page.goto(`/iframe.html?id=cards-pairing--${theme}&viewMode=story`);
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      await page.getByLabel("Pairing reader").selectOption("hall");
      await page.getByRole("button", { name: "Choose cards" }).click();
      const card = page.getByRole("checkbox", { name: /Winter Express/ });
      await card.focus();
      await expect(card).toBeFocused();
      await page.keyboard.press("Space");
      await page.getByRole("button", { name: "Start pairing" }).click();
      await expect(page.getByRole("figure", { name: "Card preview" })).toBeVisible();
      await page.getByRole("button", { name: "Replace pairing" }).click();
      await expect(page.getByLabel("Tag URL")).toHaveValue(/^https:\/\/www\.home-assistant\.io\/tag\//);
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
      await expect(page.getByText(/Pairing complete/)).toBeVisible();
      await expect(page.getByRole("heading", { name: "1 of 1 verified" })).toBeVisible();
    });
  }
}
