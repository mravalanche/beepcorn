// SPDX-License-Identifier: AGPL-3.0-only
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { LibraryPage } from "./LibraryPage";

afterEach(cleanup);

const film = { server_id: "server", rating_key: "9", title: "Seaside Night", kind: "film", year: 2025, missing: false };
const series = { server_id: "server", rating_key: "10", title: "Coastal Stories", kind: "series", year: null, missing: false };
const missing = { ...film, rating_key: "11", title: "Missing title", missing: true };

function fixture(send: (path: URL, options?: RequestInit) => Response | Promise<Response>) {
  return vi.fn<typeof fetch>(async (path, options) => send(new URL(String(path), "https://beepcorn.example"), options));
}

test("searches the server across filters and creates one guarded batch across pages", async () => {
  const batches: unknown[] = [];
  const request = fixture((path, options) => {
    if (path.pathname.endsWith("/cards/batch")) {
      expect(options?.method).toBe("POST");
      expect(new Headers(options?.headers).get("X-Beepcorn-Request")).toBe("1");
      expect(options?.credentials).toBe("same-origin");
      batches.push(JSON.parse(String(options?.body)));
      return Response.json([], { status: 201 });
    }
    expect(path.pathname).toBe("/api/v1/catalogue");
    if (path.searchParams.get("kind") === "series") {
      expect(path.searchParams.get("q")).toBe("coastal");
      expect(path.searchParams.get("offset")).toBe("0");
      return Response.json({ items: [series], next_offset: null });
    }
    if (path.searchParams.get("offset") === "40") return Response.json({ items: [], next_offset: null });
    return Response.json({ items: [film], next_offset: 40 });
  });
  render(<LibraryPage request={request} />);
  fireEvent.click(await screen.findByRole("checkbox", { name: "Select Seaside Night" }));
  fireEvent.click(screen.getByRole("button", { name: "Next page" }));
  expect(await screen.findByText("No more titles on this page.")).toBeTruthy();
  fireEvent.change(screen.getByRole("searchbox", { name: "Search library" }), { target: { value: " coastal " } });
  fireEvent.change(screen.getByRole("combobox", { name: "Media type" }), { target: { value: "series" } });
  fireEvent.click(await screen.findByRole("checkbox", { name: "Select Coastal Stories" }));
  fireEvent.click(screen.getByRole("button", { name: "Create cards" }));
  expect(await screen.findByText("Created 2 cards.")).toBeTruthy();
  expect(screen.getByRole("link", { name: "View Cards" }).getAttribute("href")).toBe("/");
  expect(screen.queryByRole("button", { name: "Create cards" })).toBeNull();
  expect(batches).toEqual([{ cards: [
    { target: { kind: "film", server_id: "server", media_key: "9", title: "Seaside Night" } },
    { target: { kind: "series", server_id: "server", media_key: "10", title: "Coastal Stories" } },
  ] }]);
});

test("retains cached browsing on failed refresh and retains selection on failed creation", async () => {
  const request = fixture((path) => {
    if (path.pathname.endsWith("/sync") || path.pathname.endsWith("/batch")) {
      return Response.json({ detail: "upstream diagnostic" }, { status: 502 });
    }
    return Response.json({
      items: path.searchParams.get("include_missing") ? [film, missing] : [film],
      next_offset: null,
    });
  });
  render(<LibraryPage request={request} />);
  fireEvent.click(await screen.findByRole("checkbox", { name: "Select Seaside Night" }));
  fireEvent.click(screen.getByRole("button", { name: "Refresh library" }));
  expect(await screen.findByText(/Could not refresh Plex/)).toBeTruthy();
  expect(screen.getByRole<HTMLInputElement>("checkbox", { name: "Select Seaside Night" }).checked).toBe(true);
  fireEvent.click(screen.getByRole("checkbox", { name: "Show unavailable" }));
  expect(await screen.findByRole("heading", { name: "Missing title" })).toBeTruthy();
  expect(screen.getByText("Unavailable")).toBeTruthy();
  expect(screen.queryByRole("checkbox", { name: "Select Missing title" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Create cards" }));
  expect(await screen.findByText(/Could not confirm card creation/)).toBeTruthy();
  expect(screen.getByText("1 of 100 selected")).toBeTruthy();
  expect(screen.queryByText("upstream diagnostic")).toBeNull();
});

test("offers recovery for failed catalogue reads and points empty libraries to setup", async () => {
  let reads = 0;
  const request = fixture(() => ++reads === 1
    ? Response.json({}, { status: 503 })
    : Response.json({ items: [], next_offset: null }));
  render(<LibraryPage request={request} />);
  expect(await screen.findByRole("alert")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(await screen.findByText(/Your library cache is empty/)).toBeTruthy();
  expect(screen.getAllByRole("link", { name: "Plex settings" }).every((link) => link.getAttribute("href") === "/settings")).toBe(true);
  fireEvent.change(screen.getByRole("searchbox", { name: "Search library" }), { target: { value: "absent" } });
  expect(await screen.findByText("No titles match these filters.")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
  await waitFor(() => expect(screen.getByRole<HTMLInputElement>("searchbox", { name: "Search library" }).value).toBe(""));
});

test("reloads the first page and clears the selection after a successful refresh", async () => {
  let refreshed = false;
  const request = fixture((path, options) => {
    if (path.pathname.endsWith("/sync")) {
      expect(options?.method).toBe("POST");
      expect(new Headers(options?.headers).get("X-Beepcorn-Request")).toBe("1");
      refreshed = true;
      return Response.json({ items_seen: 1 });
    }
    if (refreshed) {
      expect(path.searchParams.get("offset")).toBe("0");
      return Response.json({ items: [series], next_offset: null });
    }
    return Response.json({ items: [film], next_offset: 40 });
  });
  render(<LibraryPage request={request} />);
  fireEvent.click(await screen.findByRole("checkbox", { name: "Select Seaside Night" }));
  fireEvent.click(screen.getByRole("button", { name: "Next page" }));
  await screen.findByRole("button", { name: "Previous page" });
  fireEvent.click(screen.getByRole("button", { name: "Refresh library" }));
  expect(await screen.findByText("Library refreshed. Select titles again.")).toBeTruthy();
  expect(await screen.findByRole("checkbox", { name: "Select Coastal Stories" })).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Create cards" })).toBeNull();
});
