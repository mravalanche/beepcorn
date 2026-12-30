// SPDX-License-Identifier: AGPL-3.0-only
import { readFileSync } from "node:fs";
import { randomUUID } from "node:crypto";
import { chromium } from "playwright";

const setup = readFileSync(0, "utf8").trim();
const password = randomUUID();
const browser = await chromium.launch();
let step = "load";
try {
  const page = await browser.newPage();
  page.setDefaultTimeout(10000);
  const origin = "https://127.0.0.1:8000";
  // Model a trusted TLS terminator over the shared, isolated loopback.
  await page.route("**/*", async (route) => {
    const request = route.request();
    if (new URL(request.url()).origin !== origin) return route.abort();
    const response = await route.fetch({
      url: request.url().replace(/^https:/, "http:"),
      headers: { ...await request.allHeaders(), "x-forwarded-proto": "https" },
      maxRedirects: 0,
    });
    await route.fulfill({ response });
  });
  await page.setViewportSize({ width: 320, height: 640 });
  await page.goto(origin);
  step = "setup";
  await page.getByLabel("Setup secret").fill(setup);
  await page.getByLabel("Require a password").check();
  await page.getByLabel("New password").fill(password);
  await page.getByRole("button", { name: "Complete setup" }).click();
  step = "sign in";
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await page.getByText(/No cards yet/).waitFor();
  step = "playback settings";
  const menu = page.getByRole("button", { name: "Open menu" });
  await menu.click();
  await page.getByLabel("Theme").selectOption("dark");
  await page.getByRole("link", { name: "Settings", exact: true }).click();
  await page.waitForURL(origin + "/settings");
  await page.locator('html[data-theme="dark"]').waitFor();
  if (await page.locator('meta[name="theme-color"]').evaluateAll((tags) =>
    tags.length !== 2 || tags.some((tag) => tag.content !== document.documentElement.style.getPropertyValue("--ui-surface"))
  )) throw new Error();
  await page.getByLabel("Episode limit").fill("2");
  await page.getByRole("button", { name: "Save playback defaults" }).click();
  await page.getByText("Playback preferences saved.").waitFor();
  await page.reload();
  if (await page.getByLabel("Episode limit").inputValue() !== "2") throw new Error();
  step = "signed-in header at the desktop breakpoint";
  await page.setViewportSize({ width: 992, height: 768 });
  await page.getByRole("navigation", { name: "Main" }).waitFor();
  await page.getByRole("button", { name: "Sign out", exact: true }).waitFor();
  if (await page.evaluate(() => document.documentElement.scrollWidth > innerWidth ||
    document.querySelector(".ui-shell-bar").offsetHeight > 72)) throw new Error();
  step = "mobile sign out";
  await page.setViewportSize({ width: 320, height: 640 });
  await menu.click();
  await page.getByRole("button", { name: "Sign out", exact: true }).click();
  await page.getByLabel("Password", { exact: true }).waitFor();
  await menu.click();
  if (await page.getByRole("navigation").count()) throw new Error();
  console.log("Browser smoke passed with simulated HTTPS, setup, login, mobile menu, playback defaults and logout.");
} catch {
  // Browser call logs can contain the input being filled.
  console.error("Browser smoke failed during " + step);
  process.exitCode = 1;
} finally {
  await browser.close();
}
