// SPDX-License-Identifier: AGPL-3.0-only
import { expect, test } from "@playwright/test";

for (const width of [390, 1440]) {
  for (const theme of ["light", "dark"]) {
    test(`playback controls · ${theme} at ${width}px`, async ({ page }) => {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 1000 });
      await page.goto(`/iframe.html?id=collection-stored-media--cards-${theme}&viewMode=story`);
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      const open = page.getByRole("button", { name: /Play on… Orchard Studio/ });
      await open.focus();
      await page.keyboard.press("Enter");
      const dialog = page.getByRole("dialog");
      await expect(dialog).toBeVisible();
      await dialog.getByLabel(/Reader, destination/).selectOption("reader");
      await dialog.getByRole("button", { name: "Play", exact: true }).click();
      await expect(dialog.getByText(/Another title/)).toBeVisible();
      expect(await dialog.evaluate((node) => node.scrollWidth <= node.clientWidth)).toBe(true);
      const confirm = dialog.getByRole("button", { name: "Confirm switch" });
      await confirm.focus();
      await page.keyboard.press("Enter");
      await expect(dialog.getByText("Playback action verified.")).toBeVisible();
      await page.keyboard.press("Escape");
      await expect(dialog).toHaveCount(0);
      await expect(open).toBeFocused();

      await page.goto(`/iframe.html?id=settings-devices--${theme}&viewMode=story`);
      await page.getByLabel("Tap the same series again").selectOption("next_episode");
      await page.getByLabel("After playback finishes").selectOption("off");
      await page.getByRole("button", { name: "Save playback defaults" }).click();
      await expect(page.getByText("Playback preferences saved.")).toBeVisible();
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);

      await page.goto(`/iframe.html?id=cards-designer--${theme}&viewMode=story`);
      await page.getByLabel("Start films").selectOption("resume");
      await page.getByRole("button", { name: "Save card playback" }).click();
      await expect(page.getByText("Playback preferences saved.")).toBeVisible();
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
    });
  }
}
