// SPDX-License-Identifier: AGPL-3.0-only
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { CardsPage } from "./CardsPage";

afterEach(cleanup);

const cards = Array.from({ length: 26 }, (_, index) => ({
  id: index + 1, paired: index === 0,
  target: { title: index === 25 ? "Last Series" : `Film ${index + 1}`, kind: index === 25 ? "series" : "film" },
  current_design: { revision: 1, printed: index === 25 },
}));

test("pages saved cards and restarts paging when filtering", async () => {
  const request = vi.fn<typeof fetch>(async (url) => {
    const params = new URL(String(url), "https://beepcorn.example").searchParams;
    const matching = cards.filter((card) => (!params.has("q") || card.target.title.toLowerCase().includes(params.get("q")!.toLowerCase()))
      && (!params.has("kind") || params.get("kind") === card.target.kind)
      && (!params.has("paired") || params.get("paired") === String(card.paired))
      && (!params.has("printed") || params.get("printed") === String(card.current_design.printed)));
    const offset = Number(params.get("offset"));
    return Response.json(matching.slice(offset, offset + Number(params.get("limit"))));
  });
  render(<CardsPage request={request} />);
  expect(await screen.findByText("Film 1")).toBeTruthy();
  expect(screen.queryByText("Last Series")).toBeNull();
  expect(screen.getByRole("link", { name: "Pair cards" }).getAttribute("href")).toBe("/pair");
  expect(screen.getByText("Paired", { selector: "span" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Next page" }));
  expect(await screen.findByText("Last Series")).toBeTruthy();
  expect(screen.getByText("Printed", { selector: "span" })).toBeTruthy();
  fireEvent.change(screen.getByRole("searchbox", { name: "Search cards" }), { target: { value: "film 2" } });
  expect(await screen.findByText("Film 2", { exact: true })).toBeTruthy();
  fireEvent.change(screen.getByLabelText("Print status"), { target: { value: "true" } });
  expect(await screen.findByText("No cards match these filters.")).toBeTruthy();
  expect(String(request.mock.lastCall?.[0])).toContain("offset=0");
  expect(String(request.mock.lastCall?.[0])).toContain("printed=true");
  fireEvent.change(screen.getByLabelText("Pairing status"), { target: { value: "false" } });
  await screen.findByText("No cards match these filters.");
  expect(String(request.mock.lastCall?.[0])).toContain("printed=true");
  expect(String(request.mock.lastCall?.[0])).toContain("paired=false");
  expect(screen.getByRole("link", { name: "Browse library" }).getAttribute("href")).toBe("/library");
});

test("retries an initial request error and gives an empty collection a next action", async () => {
  const request = vi.fn<typeof fetch>().mockResolvedValueOnce(new Response(null, { status: 503 }))
    .mockResolvedValueOnce(Response.json([]));
  render(<CardsPage request={request} />);
  expect(await screen.findByRole("alert")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(await screen.findByText(/No cards yet/)).toBeTruthy();
});
