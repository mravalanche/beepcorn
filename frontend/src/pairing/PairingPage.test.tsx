// SPDX-License-Identifier: AGPL-3.0-only
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { cards, initial, readers, url } from "./fixtures";
import { PairingPage } from "./PairingPage";
import { SessionStep, type Session } from "./SessionStep";

afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

function button(name: string) {
  return screen.getByRole<HTMLButtonElement>("button", { name });
}

test("a saved reader without verified capabilities cannot begin a session", async () => {
  const request = vi.fn<typeof fetch>().mockResolvedValueOnce(Response.json([{ ...readers[0], methods: [] }]));
  render(<PairingPage request={request} />);
  expect(await screen.findByText(/scan-only phone cannot do this alone/)).toBeTruthy();
  expect(screen.getByText(/report its removal/)).toBeTruthy();
  expect(screen.getByRole("link", { name: "Open settings" }).getAttribute("href")).toBe("/settings");
  expect(screen.queryByRole("button", { name: "Choose cards" })).toBeNull();
  expect(request).toHaveBeenCalledTimes(1);
});

test("keeps ordered choices across searches and requires confirmation before showing the phone URL", async () => {
  const posts: unknown[] = [];
  const request: typeof fetch = async (input, options) => {
    const path = new URL(String(input), "https://beepcorn.example");
    if (path.pathname.endsWith("/readers")) return Response.json(readers);
    if (path.pathname.endsWith("/cards")) {
      const query = path.searchParams.get("q") ?? "";
      return Response.json(cards.filter((card) => card.target.title.includes(query)));
    }
    expect(options?.method).toBe("POST");
    expect(new Headers(options?.headers).get("X-Beepcorn-Request")).toBe("1");
    posts.push([path.pathname, JSON.parse(String(options?.body))]);
    const batch = { ...initial, card_ids: [2, 1], reader_id: "hall", method: "phone" };
    if (path.pathname.endsWith("/sessions")) return Response.json({
      ...batch, status: "confirm", replace_title: "Old Film",
    });
    if (path.pathname.endsWith("/confirm")) return Response.json({ ...batch, version: 2, status: "phone", tag_url: url });
    return Response.json({ ...batch, version: 3, status: "cancelled" });
  };
  render(<PairingPage request={request} />);
  fireEvent.change(await screen.findByLabelText("Pairing reader"), { target: { value: "hall" } });
  fireEvent.click(button("Choose cards"));
  expect(button("Start pairing").disabled).toBe(true);
  fireEvent.click(await screen.findByRole("checkbox", { name: /Bridge/ }));
  fireEvent.change(screen.getByLabelText("Search cards"), { target: { value: "Winter" } });
  fireEvent.click(await screen.findByRole("checkbox", { name: /Winter/ }));
  expect(screen.getByText("1. Bridge of Lanterns · #2")).toBeTruthy();
  fireEvent.click(button("Start pairing"));
  expect(await screen.findByText(/already paired with Old Film/)).toBeTruthy();
  expect(screen.queryByLabelText("Tag URL")).toBeNull();
  fireEvent.click(button("Replace pairing"));
  expect((await screen.findByLabelText<HTMLInputElement>("Tag URL")).value).toBe(url);
  expect(screen.getByText(/another NDEF writer/).textContent).toContain("tap the NFC notification");
  fireEvent.click(button("Cancel pairing"));
  expect(await screen.findByText(/Pairing cancelled/)).toBeTruthy();
  expect(screen.queryByLabelText("Tag URL")).toBeNull();
  expect(posts).toEqual([
    ["/api/v1/pairing/sessions", { reader_id: "hall", card_ids: [2, 1], method: "phone" }],
    ["/api/v1/pairing/sessions/sample/confirm", { version: 1 }],
    ["/api/v1/pairing/sessions/sample/cancel", { version: 2 }],
  ]);
});

function renderSession(request: typeof fetch, session: Partial<Session> = {}) {
  render(<SessionStep request={request} initial={{ ...initial, ...session }} reader="Desk"
    batch={cards.map((card) => ({ ...card, current_design: { ...card.current_design, has_artwork: true } }))} />);
}

test("retries a mismatch with the displayed version and keeps the same card", async () => {
  const request = vi.fn<typeof fetch>().mockResolvedValueOnce(Response.json({ ...initial, version: 7 }));
  renderSession(request, { status: "mismatch", version: 6 });
  expect(screen.getByRole("alert").textContent).toContain("Lift it");
  fireEvent.click(button("Retry card"));
  expect(await screen.findByText(/Place the tag/)).toBeTruthy();
  expect(screen.getByText("0 of 2 verified")).toBeTruthy();
  expect(request.mock.calls[0][0]).toBe("/api/v1/pairing/sessions/sample/retry");
  expect(request.mock.calls[0][1]?.body).toBe('{"version":6}');
});

test("only advances after verification and removal, then stops polling on completion", async () => {
  vi.useFakeTimers();
  const request = vi.fn<typeof fetch>()
    .mockResolvedValueOnce(Response.json({ ...initial, status: "remove", completed: 1, version: 3 }))
    .mockResolvedValueOnce(Response.json({ ...initial, completed: 1, version: 4 }))
    .mockResolvedValueOnce(Response.json({ ...initial, status: "complete", completed: 2, version: 6 }));
  renderSession(request, { status: "verify", version: 2 });
  const poll = () => act(async () => { await vi.advanceTimersByTimeAsync(1000); });
  const artwork = () => screen.getByRole("figure").querySelector("img")?.getAttribute("src");
  await poll();
  expect(screen.getByText(/Tag verified/)).toBeTruthy();
  expect(artwork()).toBe("/api/v1/cards/1/design-revisions/2/artwork");
  await poll();
  expect(artwork()).toBe("/api/v1/cards/2/design-revisions/2/artwork");
  await poll();
  expect(screen.getByText("2 of 2 verified")).toBeTruthy();
  expect(screen.queryByRole("figure")).toBeNull();
  await poll();
  expect(request).toHaveBeenCalledTimes(3);
});

test("a stale confirmation cannot be replayed and refresh discovers disconnection", async () => {
  const request = vi.fn<typeof fetch>().mockResolvedValueOnce(new Response(null, { status: 409 }))
    .mockResolvedValueOnce(Response.json({ ...initial, status: "disconnected" }));
  renderSession(request, { status: "confirm", replace_title: "Old title" });
  fireEvent.click(button("Replace pairing"));
  expect(await screen.findByRole("alert")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Replace pairing" })).toBeNull();
  fireEvent.click(button("Refresh progress"));
  expect(await screen.findByText(/reader disconnected/)).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Cancel pairing" })).toBeNull();
  expect(request.mock.calls[1][1]?.method).toBeUndefined();
});

test.each(["expired", "failed"] as const)("stops without claiming success when the session is %s", (status) => {
  renderSession(vi.fn(), { status, completed: 1 });
  expect(screen.getByRole("alert")).toBeTruthy();
  expect(screen.getByText("1 of 2 verified")).toBeTruthy();
  expect(screen.queryByText(/Pairing complete/)).toBeNull();
  expect(screen.getByRole("link", { name: "Start again" }).getAttribute("href")).toBe("/pair");
});

test("does not keep offering a tag URL if a restart lost the session", async () => {
  vi.useFakeTimers();
  const request = vi.fn<typeof fetch>().mockResolvedValueOnce(new Response(null, { status: 404 }));
  renderSession(request, { status: "phone", tag_url: url });
  expect(screen.getByLabelText("Tag URL")).toBeTruthy();
  await act(async () => { await vi.advanceTimersByTimeAsync(1000); });
  expect(screen.getByRole("alert").textContent).toContain("check saved pairings");
  expect(screen.queryByLabelText("Tag URL")).toBeNull();
  expect(screen.queryByRole("button", { name: "Cancel pairing" })).toBeNull();
});
