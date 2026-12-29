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
  await page.goto(origin + "/settings");
  await page.getByLabel("Episode limit").fill("2");
  await page.getByRole("button", { name: "Save playback defaults" }).click();
  await page.getByText("Playback preferences saved.").waitFor();
  await page.reload();
  if (await page.getByLabel("Episode limit").inputValue() !== "2") throw new Error();
  console.log("Browser smoke passed with simulated HTTPS, setup, login and saved playback defaults.");
} catch {
  // Browser call logs can contain the input being filled.
  console.error("Browser smoke failed during " + step);
  process.exitCode = 1;
} finally {
  await browser.close();
}
