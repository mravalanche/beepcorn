// SPDX-License-Identifier: AGPL-3.0-only
import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "visual",
  testMatch: "**/*.pw.ts",
  fullyParallel: true,
  forbidOnly: Boolean(process.env.CI),
  workers: 2,
  reporter: [["list"], ["html", { open: "never" }]],
  use: { baseURL: "http://127.0.0.1:4178", reducedMotion: "reduce", trace: "retain-on-failure" },
  expect: { toHaveScreenshot: { maxDiffPixelRatio: 0.001 } },
  webServer: {
    command: "node visual/serve-storybook.mjs",
    url: "http://127.0.0.1:4178/index.html",
    reuseExistingServer: false,
  },
});
