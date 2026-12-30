// SPDX-License-Identifier: AGPL-3.0-only
import { expect, test, type Page } from "@playwright/test";

async function story(page: Page, id: string) {
  await page.goto(`/iframe.html?id=${id}&viewMode=story`);
  await expect(page.locator(".ui-shell")).toBeVisible();
  await page.evaluate(() => document.fonts.ready);
}

test("mobile menu is modal, restores focus and keeps nested Cards selected", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 667 });
  await story(page, "cards-designer--dark");
  const trigger = page.getByRole("button", { name: "Open menu" });
  const menu = page.getByRole("dialog", { name: "Menu" });
  await trigger.focus();
  await page.keyboard.press("Enter");
  await expect(menu.getByRole("button", { name: "Close" })).toBeFocused();
  await expect(menu.getByRole("link")).toHaveCount(5);
  expect(await menu.evaluate((node) => node.clientHeight)).toBeLessThan(500);
  const cards = menu.getByRole("link", { name: "Cards" });
  await expect(cards).toHaveAttribute("aria-current", "page");
  await page.keyboard.press("Tab");
  await expect(cards).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(menu).toBeHidden();
  await expect(trigger).toBeFocused();
  await trigger.click();
  await page.mouse.click(5, 5);
  await expect(menu).toBeHidden();
  await expect(trigger).toBeFocused();
  await trigger.click();
  await menu.getByRole("button", { name: "Close" }).click();
  await expect(trigger).toBeFocused();
  await trigger.click();
  await page.route("**/library", (route) => route.fulfill({ body: "Library destination" }));
  await menu.getByRole("link", { name: "Library" }).click();
  await expect(page).toHaveURL(/\/library$/);
});

test("locked menu exposes theme only", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 568 });
  for (const state of ["setup-light", "login-dark"]) {
    await story(page, "first-run-authentication--" + state);
    await page.getByRole("button", { name: "Open menu" }).click();
    await expect(page.getByRole("navigation")).toHaveCount(0);
    const menu = page.getByRole("dialog");
    await expect(menu.getByRole("link")).toHaveCount(0);
    await expect(menu.getByRole("button", { name: "Sign out" })).toHaveCount(0);
    await menu.getByLabel("Theme").selectOption("dark");
    await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  }
});

test("header, controls and poster grid fit through breakpoint changes", async ({ page }) => {
  await story(page, "shared-patterns--light-collection");
  for (const width of [320, 375, 390, 430, 687, 688, 768, 844, 959, 960, 991, 992, 1024, 1440]) {
    await page.setViewportSize({ width, height: width === 844 ? 390 : 844 });
    const compact = width < 992;
    const trigger = page.getByRole("button", { name: "Open menu" });
    await expect(page.locator(".ui-shell-bar")).toHaveAttribute("data-compact", String(compact));
    await expect(trigger).toHaveCount(compact ? 1 : 0);
    await expect(page.getByRole("navigation")).toHaveCount(compact ? 0 : 1);
    await expect(page.locator(".ui-shell-bar")).toHaveCSS("height", compact ? "60px" : "72px");
    await expect(page.getByLabel("Status")).toBeVisible({ visible: width >= 688 });
    expect(await page.locator(".ui-media-grid").evaluate((grid) =>
      getComputedStyle(grid).gridTemplateColumns.split(" ").length,
    )).toBe(width < 688 ? 2 : width < 960 ? 3 : 4);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
    if (width === 991) await trigger.click();
  }
});

for (const id of [
  "collection-stored-media--cards-dark", "collection-stored-media--library-light",
  "cards-designer--light", "cards-pairing--dark", "print-queue--light",
  "activity-history--dark", "settings-devices--light", "settings-plex-setup--dark",
  "first-run-authentication--setup-dark", "first-run-authentication--login-light",
]) {
  test(`small screen controls and overflow · ${id}`, async ({ page }) => {
    await page.setViewportSize({ width: 320, height: 568 });
    await story(page, id);
    await expect(page.locator("main h1").first()).toBeVisible();
    if (id === "print-queue--light") await expect(page.getByLabel("Design revision")).toBeVisible();
    for (const width of [320, 390, 430, 768, 844, 1024]) {
      await page.setViewportSize({ width, height: width === 844 ? 390 : 844 });
      await expect(page.locator(".ui-shell-bar")).toHaveAttribute("data-compact", String(width < 992));
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
      const undersized = await page.locator("button:visible, select:visible, input:visible, main a:visible").evaluateAll(
        (controls) => controls.filter((control) => {
          const check = control.matches('[type="checkbox"], [type="radio"]');
          const target = check ? control.closest("label")! : control;
          const rect = target.getBoundingClientRect();
          return rect.height < 44 || rect.width < 44 ||
            (!check && control.matches("input, select") && parseFloat(getComputedStyle(control).fontSize) < 16);
        }).map((control) => control.outerHTML),
      );
      expect(undersized).toEqual([]);
    }
  });
}

test("short and unbroken titles keep usable links within two columns", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 568 });
  await story(page, "collection-stored-media--cards-light");
  const titles = page.getByRole("article").getByRole("link");
  await expect(titles).toHaveCount(2);
  await titles.evaluateAll(([short, long]) => {
    short.textContent = "X";
    long.textContent = "VeryLongTitle".repeat(8);
  });
  expect(await titles.first().evaluate((link) => link.getBoundingClientRect().width)).toBeGreaterThanOrEqual(44);
  expect(await titles.last().evaluate((link) => link.getBoundingClientRect().right)).toBeLessThanOrEqual(320);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(320);
});
