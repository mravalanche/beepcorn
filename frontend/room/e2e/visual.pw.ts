// SPDX-License-Identifier: AGPL-3.0-only
import { writeFile } from "node:fs/promises";
import { expect, type Page } from "@playwright/test";
import { createAndPrint } from "./cards";
import { test } from "./fixtures";
import { firstInstallation, series } from "./onboarding";
import { saveWriter, verifyAndLift, writeCard } from "./pairing";
import { chooseCard, manualFilm, readRoom } from "./room";

const desktop = { width: 1440, height: 1000 };
const phone = { width: 390, height: 844 };
const landscape = { width: 844, height: 390 };
const sizes = {
  desktop, phone, narrow: { width: 320, height: 640 }, tablet: { width: 768, height: 1024 },
  landscape, zoom: desktop,
};

type State = "idle" | "held" | "writing" | "playing" | "failure" | "inspector" | "modal" | "reset";

async function capture(room: Page, browser: string, state: State) {
  const views = browser === "webkit" ? { phone, landscape } : sizes;
  const thumbnails: { label: string; image: string }[] = [];
  const frozen = (await readRoom(room)).now_ms;
  if (state === "playing") {
    const decoded = await room.getByRole("group", { name: "Lounge TV" }).locator(".room-poster").evaluate(async poster => {
      const source = getComputedStyle(poster).backgroundImage.match(/^url\(["']?([^"')]+)["']?\)$/)?.[1];
      if (!source || new URL(source).origin !== location.origin) return false;
      const image = new Image();
      image.src = source;
      await image.decode();
      return image.naturalWidth > 0 && image.naturalHeight > 0;
    });
    expect(decoded).toBe(true);
  }
  for (const theme of ["light", "dark"] as const) {
    await room.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
    await expect(room.locator("html")).toHaveAttribute("data-theme", theme);
    for (const [name, size] of Object.entries(views)) {
      await room.setViewportSize(size);
      const modal = state === "modal" || state === "reset";
      await room.evaluate(async zoom => {
        document.documentElement.style.zoom = zoom ? "2" : "";
        await document.fonts.ready;
        await new Promise<void>(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve())));
      }, name === "zoom");
      const safe = await room.evaluate(() =>
        location.pathname === "/room/" && !document.querySelector('input[type="password"]') &&
        !/room-ha-token|room-catalogue/.test(document.body.innerText));
      expect(safe).toBe(true);
      await expect(room.getByText("Connected", { exact: true })).toBeVisible();
      if (name === "phone" && !modal) {
        const sizes = await room.locator(".room-clock button, .room-reader-selection button, .room-remote button")
          .evaluateAll(controls => controls.filter(control => control.getClientRects().length)
            .map(control => control.getBoundingClientRect()).map(box => Math.min(box.height, box.width)));
        expect(sizes.length).toBeGreaterThanOrEqual(4);
        expect(Math.min(...sizes)).toBeGreaterThanOrEqual(44);
      }
      const overflow = await room.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1);
      const label = [browser, state, theme, name].join("-");
      if (overflow) console.log("Horizontal overflow", label);
      const image = await room.screenshot({
        path: "/review/" + label + ".png", fullPage: !modal, animations: "disabled", scale: "css",
      });
      thumbnails.push({ label: theme + " · " + name, image: image.toString("base64") });
      expect.soft(overflow).toBe(false);
      if (modal && name === "phone") {
        // Fixed-position WebKit dialogs can otherwise stretch to the viewport
        // and distribute all surplus height between the heading and actions.
        const bounds = await room.getByRole("dialog").evaluate(dialog => {
          const rect = dialog.getBoundingClientRect();
          return { height: rect.height / innerHeight, inside: rect.top >= 0 && rect.bottom <= innerHeight };
        });
        expect.soft(bounds.inside).toBe(true);
        expect.soft(bounds.height).toBeLessThan(state === "reset" ? 0.65 : 0.85);
      }
    }
  }
  await room.evaluate(() => { document.documentElement.style.zoom = ""; });
  await room.setViewportSize(browser === "webkit" ? phone : desktop);
  expect((await readRoom(room)).now_ms).toBe(frozen);
  const sheet = await room.evaluate(async items => {
    const columns = items.length / 2;
    const page = document.createElement("canvas");
    page.width = columns * 360;
    page.height = 2 * 900;
    const canvas = page.getContext("2d")!;
    canvas.fillStyle = "slategrey";
    canvas.fillRect(0, 0, page.width, page.height);
    canvas.fillStyle = "white";
    canvas.font = "18px sans-serif";
    for (const [i, item] of items.entries()) {
      const x = 6 + (i % columns) * 360;
      const y = Math.floor(i / columns) * 900;
      canvas.fillText(item.label, x, y + 23);
      const bytes = Uint8Array.from(atob(item.image), character => character.charCodeAt(0));
      const image = await createImageBitmap(new Blob([bytes], { type: "image/png" }));
      const ratio = Math.min(348 / image.width, 860 / image.height);
      canvas.drawImage(image, x, y + 32, image.width * ratio, image.height * ratio);
      image.close();
    }
    return page.toDataURL().split(",")[1];
  }, thumbnails);
  await writeFile("/review/" + browser + "-" + state + "-sheet.png", Buffer.from(sheet, "base64"));
}

test("@visual inspect live room layouts with frozen time", async ({ tabs, browserName }) => {
  test.setTimeout(165000);
  const { room } = tabs;
  const button = (name: string) => room.getByRole("button", { name, exact: true });
  const review = (state: State) => test.step("visual " + state, () => capture(room, browserName, state));
  await firstInstallation(tabs);
  await createAndPrint(tabs.household);
  await review("idle");
  await chooseCard(room, "blank", "Blank sticker");
  await button("Present").focus();
  await button("Present").press("Enter");
  await expect(button("Lift")).toBeEnabled();
  await expect(room.locator(".room-reader-selection [aria-live=polite]")).toContainText("Waiting for a lift");
  await review("held");
  if (browserName === "webkit") await button("Lift").tap();
  else await button("Lift").click();
  await expect(button("Present")).toBeEnabled();
  await saveWriter(tabs);
  await writeCard(tabs, series);
  await review("writing");
  await verifyAndLift(tabs);
  await manualFilm(room);
  await room.getByText("Input, seek and Shield controls", { exact: true }).click();
  await room.getByText("Client and history", { exact: true }).click();
  await review("playing");
  await room.getByText("Home Assistant", { exact: true }).click();
  await review("inspector");
  await room.getByText("Home Assistant", { exact: true }).click();
  await room.getByText("Device connections", { exact: true }).click();
  await button("Disconnect Plex").click();
  await expect(button("Connect Plex")).toBeEnabled();
  await review("failure");
  const clock = button("Clock settings");
  await clock.focus();
  await clock.press("Enter");
  await expect(room.getByRole("dialog").getByLabel("Speed")).toBeFocused();
  await room.keyboard.press("Escape");
  await expect(clock).toBeFocused();
  await clock.press("Enter");
  await review("modal");
  await button("Reset room…").click();
  await review("reset");
  await room.keyboard.press("Escape");
});
