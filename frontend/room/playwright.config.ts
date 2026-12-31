// SPDX-License-Identifier: AGPL-3.0-only
import process from "node:process";
import { defineConfig } from "@playwright/test";

// The default failure prompt can include a snapshot of credential fields.
process.env.PLAYWRIGHT_NO_COPY_PROMPT = "1";

export default defineConfig({
  testDir: "./e2e",
  testMatch: "**/*.pw.ts",
  fullyParallel: false,
  forbidOnly: true,
  workers: 1,
  retries: 0,
  timeout: 90_000,
  globalTimeout: 180_000,
  outputDir: "/tmp/vlr-browser-results",
  preserveOutput: "never",
  reporter: [["./e2e/reporter.ts"]],
  use: {
    baseURL: "https://localhost:8443",
    viewport: { width: 1440, height: 1000 },
    ignoreHTTPSErrors: false,
    contextOptions: { reducedMotion: "reduce" },
    serviceWorkers: "block",
    actionTimeout: 10_000,
    navigationTimeout: 15_000,
    trace: "off",
    screenshot: "off",
    video: "off",
  },
  projects: [
    { name: "chromium", use: { browserName: "chromium" } },
    {
      name: "webkit",
      use: { browserName: "webkit", viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true },
    },
  ],
});
