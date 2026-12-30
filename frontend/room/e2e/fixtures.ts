// SPDX-License-Identifier: AGPL-3.0-only
import { lstatSync, readFileSync, unlinkSync } from "node:fs";
import { randomUUID } from "node:crypto";
import { test as base, expect, type BrowserContext, type Page } from "@playwright/test";

const origin = "https://localhost:8443";
const codeFile = "/tmp/vlr-codes";

export type Tabs = {
  household: Page;
  room: Page;
};

function privateInputs() {
  const file = lstatSync(codeFile);
  if (!file.isFile() || (file.mode & 0o077) || file.size > 128) {
    throw new Error("Expected a private container input file");
  }
  const raw = readFileSync(codeFile, "ascii");
  unlinkSync(codeFile);
  const [access, bootstrap, ...extra] = raw.trimEnd().split("\n");
  if (extra.length || ![access, bootstrap].every(value => /^[a-zA-Z0-9_-]{43}$/.test(value)) || access === bootstrap) {
    throw new Error("Missing disposable room inputs");
  }
  return { access, bootstrap };
}

async function cookie(context: BrowserContext, name: string) {
  const entry = (await context.cookies(origin)).find(item => item.name === name);
  // Assert only attributes, keeping the credential out of assertion diagnostics.
  expect(!!entry && entry.secure && entry.httpOnly && entry.sameSite === "Strict"
    && entry.domain === "localhost" && entry.path === "/").toBe(true);
}

export const test = base.extend<{ tabs: Tabs; signIn: boolean | "unclaimed" | "family" }>({
  signIn: [true, { option: true }],
  tabs: async ({ context, page: household, signIn }, use) => {
    const { access, bootstrap } = await base.step("private inputs", privateInputs);
    const family = signIn === "family";
    const room = await context.newPage();
    let local = true;
    let extraTab = false;
    let pageError = false;
    context.on("request", request => {
      if (new URL(request.url()).origin !== origin) local = false;
    });
    context.on("page", () => { extraTab = true; });
    for (const tab of [household, room]) {
      tab.on("pageerror", () => { pageError = true; });
      tab.on("websocket", () => { local = false; });
    }

    await base.step("two tabs", async () => {
      await household.goto("/");
      await expect(household.getByRole("heading", { name: family ? "Sign in to Beepcorn" : "Set up Beepcorn" })).toBeVisible();
      await room.goto("/room/");
      await expect(room.getByRole("heading", { name: "Virtual Living Room" })).toBeVisible();
      await expect(room.getByText("Simulation", { exact: true })).toBeVisible();
      for (const tab of [household, room]) {
        expect(new URL(tab.url()).origin === origin).toBe(true);
        expect(await tab.evaluate(() => window.isSecureContext)).toBe(true);
        await expect(tab.getByRole("link", { name: "Source code" })).toHaveAttribute("href", "/source");
      }
    });

    await base.step("room access", async () => {
      const field = room.getByLabel("Room code");
      await expect(field).toHaveAttribute("type", "password");
      await field.fill(access);
      const [exchange] = await Promise.all([
        room.waitForResponse("**/room/api/v1/access", { timeout: 10000 }),
        room.getByRole("button", { name: "Unlock room" }).click(),
      ]);
      expect(exchange.ok()).toBe(true);
      await exchange.finished();
      await cookie(context, "__Host-beepcorn-room");
      await expect(room.getByRole("button", { name: "Clock settings" })).toBeVisible();
      await expect(room.getByText("Connected", { exact: true })).toBeVisible({ timeout: 15000 });
      await room.reload();
      await expect(room.getByText("Connected", { exact: true })).toBeVisible({ timeout: 15000 });
      await expect(household.getByLabel(family ? "Password" : "Setup secret", { exact: true })).toBeVisible();
      const status = await household.evaluate(async () => (await fetch("/api/v1/cards")).status);
      expect(status).toBe(family ? 401 : 403);
    });

    const password = family ? bootstrap : randomUUID();
    if (!family && signIn !== "unclaimed") await base.step("claim", async () => {
      const field = household.getByLabel("Setup secret");
      await expect(field).toHaveAttribute("type", "password");
      await field.fill(bootstrap);
      if (!signIn) {
        await household.getByLabel("Disable sign-in").check();
        const submit = household.getByRole("button", { name: "Complete setup" });
        await expect(submit).toBeDisabled();
        await household.getByLabel(/I understand that anyone/).check();
        await submit.click();
        await expect(household.getByText(/No cards yet/)).toBeVisible();
        return;
      }
      await household.getByLabel("Require a password").check();
      await household.getByLabel("New password").fill(password);
      const [setup] = await Promise.all([
        household.waitForResponse("**/api/v1/auth/setup", { timeout: 15000 }),
        household.getByRole("button", { name: "Complete setup" }).click(),
      ]);
      const headers = setup.request().headers();
      expect(!headers.origin || headers.origin === origin).toBe(true);
      expect(headers["x-beepcorn-request"]).toBe("1");
      expect(setup.status()).toBe(204);
      await expect(household.getByRole("heading", { name: "Sign in to Beepcorn" })).toBeVisible({ timeout: 15000 });
    });

    if (family || signIn === true) await base.step("login", async () => {
      const field = household.getByLabel("Password", { exact: true });
      await expect(field).toHaveAttribute("type", "password");
      await field.fill(randomUUID());
      const submit = household.getByRole("button", { name: "Sign in", exact: true });
      await submit.click();
      await expect(household.getByRole("alert")).toContainText("That password was not accepted.");
      await field.fill(password);
      await submit.click();
      if (family) {
        await expect(household.getByRole("article").getByText("Paired", { exact: true })).toHaveCount(2);
      } else await expect(household.getByText(/No cards yet/)).toBeVisible();
      await cookie(context, "__Host-beepcorn-session");
      await cookie(context, "__Host-beepcorn-room");
    });

    await base.step("mutation guard", async () => {
      const rejected = await household.evaluate(async () =>
        (await fetch("/api/v1/settings", {
          method: "PATCH", headers: { "Content-Type": "application/json" }, body: "{}",
        })).status);
      expect(rejected).toBe(403);
    });
    await use({ household, room });
    await base.step("isolation", async () => {
      expect(local && !extraTab && !pageError).toBe(true);
      expect(context.pages().length).toBe(2);
      for (const tab of [household, room]) {
        expect(new URL(tab.url()).origin === origin).toBe(true);
      }
    });
  },
});
