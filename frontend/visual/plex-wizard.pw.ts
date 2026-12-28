// SPDX-License-Identifier: AGPL-3.0-only
import { expect, test } from "@playwright/test";

for (const width of [390, 1440]) {
  for (const theme of ["light", "dark"]) {
    test(`Plex setup · ${theme} at ${width}px`, async ({ page }) => {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 1000 });
      await page.goto(`/iframe.html?id=settings-plex-setup--${theme}&viewMode=story`);
      const wizard = page.getByRole("region", { name: "Plex setup" });
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      await expect(wizard.getByText("Sign in", { exact: true })).toHaveAttribute("aria-current", "step");
      const useToken = wizard.getByRole("button", { name: "Use Plex token" });
      await useToken.focus();
      await page.keyboard.press("Enter");
      await page.keyboard.press("Tab");
      const token = wizard.getByLabel("Plex token", { exact: true });
      await expect(token).toBeFocused();
      await expect(token).toHaveAttribute("type", "password");
      await page.keyboard.type("fixture-token");
      await page.keyboard.press("Enter");
      await expect(wizard.getByText("Server", { exact: true })).toHaveAttribute("aria-current", "step");
      await wizard.getByRole("button", { name: "Find libraries" }).click();
      await expect(wizard.getByText("Libraries", { exact: true })).toHaveAttribute("aria-current", "step");
      const library = wizard.getByRole("checkbox", { name: "Film library" });
      await library.focus();
      await page.keyboard.press("Space");
      await expect(library).toBeChecked();
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
      await wizard.getByRole("button", { name: "Save Plex settings" }).click();
      await expect(wizard.getByText("Plex settings saved.")).toBeVisible();
    });
  }
}
