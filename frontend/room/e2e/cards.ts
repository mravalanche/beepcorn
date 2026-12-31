// SPDX-License-Identifier: AGPL-3.0-only
import { readFile } from "node:fs/promises";
import { expect, type Page } from "@playwright/test";
import { test } from "./fixtures";
import { film, navigate, series } from "./onboarding";

async function createCards(page: Page) {
  const filters = page.getByRole("button", { name: /^Filters/, expanded: false });
  if (await filters.isVisible()) await filters.click();
  for (const [kind, title, count] of [
    ["film", film, 1], ["series", series, 1], ["film", "Beyond the Sound", 2],
  ] as const) {
    await page.getByLabel("Media type").selectOption(kind);
    await page.getByLabel("Search library").fill(title);
    const choices = page.getByRole("checkbox", { name: "Select " + title, exact: true });
    await expect(choices).toHaveCount(count);
    for (const item of await choices.all()) await item.check();
    await page.getByRole("button", { name: "Create cards" }).click();
    await expect(page.getByText(count === 1 ? "Created 1 card." : "Created 2 cards.")).toBeVisible();
    await expect(page.getByRole("button", { name: "Create cards" })).toHaveCount(0);
  }
  await navigate(page, "Cards");
  await expect(page.getByRole("article").getByText("Needs pairing", { exact: true })).toHaveCount(4);
  await expect(page.getByRole("article").getByText("Not printed", { exact: true })).toHaveCount(4);
}

async function upload(page: Page) {
  // Generate a small, original two-colour PNG in the browser, independent of external assets.
  const png = await page.evaluate(() => {
    const canvas = document.createElement("canvas");
    canvas.width = 120;
    canvas.height = 180;
    const drawing = canvas.getContext("2d")!;
    drawing.fillStyle = "teal";
    drawing.fillRect(0, 0, 120, 180);
    drawing.fillStyle = "gold";
    drawing.fillRect(20, 20, 80, 80);
    return canvas.toDataURL().split(",")[1];
  });
  await page.getByLabel("Artwork file").setInputFiles({
    name: "lantern.png", mimeType: "image/png", buffer: Buffer.from(png, "base64"),
  });
}

async function design(page: Page, title: string) {
  await navigate(page, title);
  const image = page.getByRole("figure", { name: "Card preview" }).locator("img").first();
  if (title === film) {
    await page.getByRole("button", { name: "Load Plex posters" }).click();
    await page.getByLabel("Plex poster").selectOption({ label: "Current Plex poster" });
    await expect(image).toHaveAttribute("src", /^\/api\/v1\/cards\/\d+\/plex-artwork\//);
  } else {
    await upload(page);
    await expect(image).toHaveAttribute("src", /^blob:/);
  }
  const pixels = () => image.evaluate(async (element: HTMLImageElement) => {
    await element.decode();
    const canvas = document.createElement("canvas");
    canvas.width = 8;
    canvas.height = 12;
    const drawing = canvas.getContext("2d")!;
    drawing.drawImage(element, 0, 0, 8, 12);
    return Array.from(drawing.getImageData(0, 0, 8, 12).data);
  });
  const preview = await pixels();
  await page.getByRole("button", { name: "Save artwork" }).click();
  await expect(page.getByText("Artwork saved.")).toBeVisible();
  await expect(image).toHaveAttribute("src", /\/design-revisions\/2\/artwork$/);
  const template = title === film ? "framed" : "branded";
  await page.getByLabel("Template").selectOption(template);
  await page.getByRole("button", { name: "Save design" }).click();
  await expect(page.getByText("Design saved.")).toBeVisible();
  await page.reload();
  await expect(page.getByLabel("Template")).toHaveValue(template);
  await expect(image).toHaveAttribute("src", /^\/api\/v1\/cards\/\d+\/design-revisions\/3\/artwork$/);
  expect(await pixels()).toEqual(preview);
  await navigate(page, "Back to Cards");
}

async function queue(page: Page) {
  await navigate(page, "Print");
  await expect(page).toHaveURL(/\/print$/);
  const search = page.getByLabel("Search cards");
  const revision = page.getByLabel("Design revision");
  const add = page.getByRole("button", { name: "Add card", exact: true });
  for (const [title, copies] of [[film, 7], [series, 1]] as const) {
    await search.fill(title);
    await expect(page.getByLabel("Card to add").locator("option")).toHaveCount(1);
    await expect(page.getByLabel("Card to add")).toContainText(title);
    await expect(revision).toHaveValue("3");
    for (let i = 0; i < copies; i++) await add.click();
  }
  await revision.selectOption("2");
  await add.click();
  await expect(page.getByRole("heading", { name: "Print queue · 9" })).toBeVisible();
  await page.getByRole("button", { name: "Save queue and settings" }).click();
  await expect(page.getByText("Queue and settings saved.")).toBeVisible();
  await page.reload();
  const list = page.getByRole("list", { name: "Queued revisions" });
  await expect(list.getByRole("listitem")).toHaveCount(9);
  await expect(list.getByText(/revision 3/)).toHaveCount(8);
  await expect(list.getByText(/revision 2/)).toHaveCount(1);
}

async function verifyQueue(page: Page, marked: boolean) {
  const saved = await page.evaluate(async () => (await (await fetch("/api/v1/print/queue")).json()).items);
  expect(saved).toHaveLength(9);
  saved.forEach((item: unknown, index: number) => {
    const isFilm = index < 7;
    expect(item).toMatchObject({
      title: isFilm ? film : series, printed: marked && isFilm, has_artwork: true,
      design: { template: isFilm ? "framed" : index === 7 ? "branded" : "borderless" },
    });
  });
}

async function exportSheet(page: Page, paper: "A4" | "Letter") {
  const [width, height] = paper === "A4" ? [210, 297] : [215.9, 279.4];
  await page.getByLabel("Paper", { exact: true }).selectOption(paper);
  await expect(page.getByText(/9 per sheet/)).toBeVisible();
  const sheet = page.getByRole("img", { name: "Sheet 1 of 1" });
  await expect(sheet).toHaveAttribute("viewBox", "0 0 " + width + " " + height);
  await expect(sheet.locator('svg[width="58"][height="87"]')).toHaveCount(9);
  const [download] = await Promise.all([
    page.waitForEvent("download", { timeout: 20_000 }),
    page.getByRole("button", { name: "Download PDF", exact: true }).click(),
  ]);
  expect(download.suggestedFilename()).toBe("beepcorn-cards.pdf");
  const bytes = await readFile(await download.path(), "latin1");
  expect(bytes.startsWith("%PDF-") && bytes.trimEnd().endsWith("%%EOF")).toBe(true);
  expect(bytes.includes("/PrintScaling /None")).toBe(true);
  const pages = [...bytes.matchAll(/\/MediaBox\s*\[\s*0\s+0\s+([\d.]+)\s+([\d.]+)\s*\]/g)];
  expect(pages).toHaveLength(1);
  expect(Number(pages[0][1]) * 25.4 / 72).toBeCloseTo(width, 2);
  expect(Number(pages[0][2]) * 25.4 / 72).toBeCloseTo(height, 2);
  await expect(page.getByText("PDF download started. Print status is unchanged.")).toBeVisible();
  await verifyQueue(page, false);
}

export async function createAndPrint(page: Page) {
  await test.step("cards", () => createCards(page));
  await test.step("poster", () => design(page, film));
  await test.step("upload", () => design(page, series));
  await test.step("queue", () => queue(page));
  await test.step("a4", () => exportSheet(page, "A4"));
  await test.step("letter", () => exportSheet(page, "Letter"));
  await test.step("print status", async () => {
    await page.getByRole("button", { name: /^Mark printed · 1\./ }).click();
    await expect(page.getByText("Print status updated.")).toBeVisible();
    await verifyQueue(page, true);
    await navigate(page, "Cards");
    await expect(page.getByRole("article").getByText("Needs pairing", { exact: true })).toHaveCount(4);
    await expect(page.getByRole("article").filter({ hasText: film }).getByText("Printed", { exact: true })).toBeVisible();
    await expect(page.getByRole("article").getByText("Not printed", { exact: true })).toHaveCount(3);
  });
}
