// SPDX-License-Identifier: AGPL-3.0-only
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { cards, initial, layout, sheet } from "./fixtures";
import { PrintPage } from "./PrintPage";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function setup(preview = () => Response.json(layout), queue = initial) {
  const posts: { path: string; method: string; data: unknown }[] = [];
  const request: typeof fetch = async (url, options) => {
    const path = String(url).replace("/api/v1/", "");
    if (path.startsWith("cards?")) return Response.json(cards);
    if (path.endsWith("/design-revisions")) {
      const card = cards[Number(path.split("/")[1]) - 1];
      return Response.json([1, 2, 3].map((revision) => ({ ...card.current_design, revision })));
    }
    if (!options?.method) return Response.json(queue);
    if (new Headers(options.headers).get("X-Beepcorn-Request") !== "1") return new Response(null, { status: 403 });
    const data = JSON.parse(String(options.body));
    posts.push({ path, method: options.method, data });
    if (path === "print/preview") return preview();
    if (path === "print/queue") return Response.json({ ...data, items: queue.items });
    if (path === "print/printed") return new Response(null, { status: 204 });
    return new Response("fixture", { headers: { "Content-Type": "application/pdf" } });
  };
  render(<PrintPage request={request} />);
  return posts;
}

function button(name: string | RegExp) {
  return screen.getByRole<HTMLButtonElement>("button", { name });
}

function change(label: string, value: string) {
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
}

test("shows frozen artwork with server rotation, cut marks and page boundaries", async () => {
  const posts = setup(() => Response.json({ ...layout, count: 2, rotated: true, placements: [
    { x_mm: 4.5, y_mm: 7, width_mm: 87, height_mm: 58 },
    { x_mm: 93.5, y_mm: 7, width_mm: 87, height_mm: 58 },
  ] }), { ...initial, items: initial.items.map((item) => ({ ...item, has_artwork: true })) });
  const svg = await screen.findByRole("img", { name: "Sheet 1 of 2" });
  expect(svg.getAttribute("viewBox")).toBe("0 0 210 297");
  expect(svg.querySelector("g[transform]")?.getAttribute("transform")).toBe("translate(4.5 65) rotate(-90)");
  expect(svg.querySelector("line")?.getAttribute("x1")).toBe("2");
  expect(svg.querySelector("image")?.getAttribute("href")).toBe("/api/v1/cards/1/design-revisions/2/artwork");
  expect(posts[0]).toEqual({ path: "print/preview", method: "POST", data: { cards: initial.cards, sheet } });
  fireEvent.click(button("Next sheet"));
  expect(screen.getByRole("img", { name: "Sheet 2 of 2" }).querySelectorAll("g[transform]")).toHaveLength(1);
  expect(button("Next sheet").disabled).toBe(true);
});

test("adds a new revision beside a saved one, removes by position and saves exact lengths", async () => {
  const posts = setup();
  await screen.findByLabelText("Card to add");
  fireEvent.click(button("Add card"));
  fireEvent.click(button(/^Remove 2\./));
  change("Units", "in");
  change("Paper", "custom");
  change("Paper width (in)", "8.5");
  change("Paper height (in)", "11");
  change("Shift right (in)", "-0.125");
  fireEvent.click(button("Save queue and settings"));
  await screen.findByText("Queue and settings saved.");
  expect(posts.find((entry) => entry.path === "print/queue")).toEqual({
    path: "print/queue", method: "PUT",
    data: { unit: "in", cards: [initial.cards[0], initial.cards[2], { card_id: 1, revision: 3 }],
      sheet: { ...sheet, paper: { width_mm: 215.9, height_mm: 279.4 }, offset_x_mm: -3.175 } },
  });
});

test.each([true, false])("explicitly marks revisions independently of PDF download (mark first %s)", async (first) => {
  const posts = setup();
  const filenames: string[] = [];
  vi.stubGlobal("URL", { createObjectURL: () => "blob:pdf", revokeObjectURL: vi.fn() });
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
    filenames.push(this.download);
  });
  await screen.findByRole("img", { name: "Sheet 1 of 1" });
  async function mark() {
    fireEvent.click(button("Mark all printed"));
    await screen.findByText("Print status updated.");
    expect(screen.getAllByText("Printed")).toHaveLength(3);
  }
  if (first) await mark();
  fireEvent.click(button("Download PDF"));
  await screen.findByText(/PDF download started\. Print status/);
  if (!first) {
    expect(screen.getAllByText("Not printed")).toHaveLength(3);
    await mark();
  }
  fireEvent.click(button("Download calibration PDF"));
  await waitFor(() => expect(filenames).toEqual(["beepcorn-cards.pdf", "beepcorn-calibration.pdf"]));
  const markPost = { path: "print/printed", method: "POST", data: { cards: initial.cards, printed: true } };
  const pdfPost = { path: "print/pdf", method: "POST", data: { cards: initial.cards, sheet } };
  expect(posts.slice(1)).toEqual([...(first ? [markPost, pdfPost] : [pdfPost, markPost]),
    { path: "print/calibration", method: "POST", data: sheet }]);
});

test("an impossible fit prevents download, and clearing the queue leaves settings usable", async () => {
  const posts = setup(() => new Response(null, { status: 422 }));
  expect((await screen.findByRole("alert")).textContent).toContain("must fit");
  expect(button("Download PDF").disabled).toBe(true);
  fireEvent.click(button("Clear queue"));
  expect(screen.getByText("Add a card to preview your sheet.")).toBeTruthy();
  expect(button("Download PDF").disabled).toBe(true);
  expect(button("Download calibration PDF").disabled).toBe(false);
  expect(posts).toHaveLength(1);
});

test("reprints an older design and resets the selection when changing cards", async () => {
  const posts = setup(undefined, { ...initial, cards: [], items: [] });
  await screen.findByRole("option", { name: /^Revision 1/ });
  change("Design revision", "1");
  fireEvent.click(button("Add card"));
  change("Card to add", "1");
  expect(screen.getByLabelText<HTMLSelectElement>("Design revision").value).toBe("3");
  fireEvent.click(button("Add card"));
  await screen.findByRole("img", { name: "Sheet 1 of 1" });
  expect(posts.at(-1)?.data).toEqual({
    cards: [{ card_id: 1, revision: 1 }, { card_id: 2, revision: 3 }], sheet,
  });
});
