// SPDX-License-Identifier: AGPL-3.0-only
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { ActivityPage } from "./ActivityPage";
import type { ActivityEntry } from "./activityApi";

const activityPath = "/api/v1/activity";
const reader = { id: "00000000-0000-0000-0000-000000000001", name: "Hall reader" };

function event(id: number, kind: ActivityEntry["kind"]): ActivityEntry {
  return {
    id,
    kind,
    occurred_at_ms: Date.UTC(2026, 0, 1) + id,
    outcome: "success",
    reader_id: reader.id,
    card_id: null,
    request_id: null,
    destination_id: null,
    details: { operation: null, reason: null, integration: null, season: null, episode: null },
  };
}

class EventSourceFixture extends EventTarget {
  static readonly CLOSED = 2;
  static opened: EventSourceFixture[] = [];
  onopen: (() => void) | null = null;
  onerror: (() => void) | null = null;
  readyState = 0;
  closed = false;

  constructor(readonly url: string) {
    super();
    EventSourceFixture.opened.push(this);
  }

  connect() {
    this.readyState = 1;
    this.onopen?.();
  }

  disconnect(terminal = false) {
    this.readyState = terminal ? EventSourceFixture.CLOSED : 0;
    this.onerror?.();
  }

  send(entry: ActivityEntry) {
    this.dispatchEvent(new MessageEvent("activity", { data: JSON.stringify(entry) }));
  }

  close() {
    this.readyState = EventSourceFixture.CLOSED;
    this.closed = true;
  }
}

const pageResponse = (entries: ActivityEntry[] = [], next = null as number | null) =>
  Response.json({ entries, next_before_id: next });

function mockApi(getHistory: (url: URL, options?: RequestInit) => Response | Promise<Response>) {
  return vi.fn(async (path: string, options?: RequestInit) => {
    const url = new URL(path, "https://beepcorn.test");
    if (url.pathname === "/api/v1/readers") return Response.json([reader]);
    if (url.pathname === `${activityPath}/retention`) {
      if (options?.method === "PUT") return Response.json({ days: 7 });
      return Response.json({ days: 30 });
    }
    if (url.pathname === activityPath) return getHistory(url, options);
    throw new Error(`Unexpected fetch path: ${url.pathname}`);
  });
}

beforeEach(() => {
  EventSourceFixture.opened = [];
  vi.stubGlobal("EventSource", EventSourceFixture);
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

test("filters history and live events, aborting stale requests and closing stale streams", async () => {
  let finishOld!: (response: Response) => void;
  const oldPage = new Promise<Response>((resolve) => { finishOld = resolve; });
  const fetch = mockApi((url) => {
    if (url.searchParams.get("kind") === "pairing") return oldPage;
    if (url.searchParams.get("kind") === "card_edit") return pageResponse([event(5, "card_edit")]);
    return pageResponse([event(1, "scan")]);
  });
  vi.stubGlobal("fetch", fetch);
  render(<ActivityPage />);
  await screen.findByRole("heading", { name: "Scan" });
  expect(EventSourceFixture.opened[0].url).toBe(`${activityPath}/stream?after_id=1`);
  const kind = screen.getByRole("combobox", { name: "Event type" });
  fireEvent.change(kind, { target: { value: "pairing" } });
  await waitFor(() => expect(fetch.mock.calls.some(([path]) => path.includes("kind=pairing"))).toBe(true));
  expect(EventSourceFixture.opened[0].closed).toBe(true);

  fireEvent.change(kind, { target: { value: "card_edit" } });
  await screen.findByRole("heading", { name: "Card edit" });
  const oldRequest = fetch.mock.calls.find(([path]) => path.includes("kind=pairing"));
  expect(oldRequest?.[1]?.signal?.aborted).toBe(true);
  await act(async () => finishOld(pageResponse([event(4, "pairing")])));
  expect(screen.queryByRole("heading", { name: "Pairing" })).toBeNull();
  act(() => EventSourceFixture.opened[0].send(event(6, "scan")));
  expect(screen.queryByRole("heading", { name: "Scan" })).toBeNull();
  expect(EventSourceFixture.opened.map((source) => source.url)).toEqual([
    `${activityPath}/stream?after_id=1`,
    `${activityPath}/stream?kind=card_edit&after_id=5`,
  ]);

  fireEvent.change(screen.getByRole("combobox", { name: "Outcome" }), { target: { value: "success" } });
  await waitFor(() => expect(EventSourceFixture.opened.at(-1)?.url).toContain("outcome=success"));
  fireEvent.change(screen.getByRole("combobox", { name: "Reader" }), { target: { value: reader.id } });
  await waitFor(() => expect(EventSourceFixture.opened.at(-1)?.url).toContain(`reader_id=${reader.id}`));
});

test("reconnects natively, deduplicates replayed events, and loads older pages", async () => {
  const fetch = mockApi((url) => (
    url.searchParams.get("before_id") === "5"
      ? pageResponse([event(2, "connection")])
      : pageResponse([event(8, "scan"), event(5, "card_edit")], 5)
  ));
  vi.stubGlobal("fetch", fetch);
  const view = render(<ActivityPage />);
  await screen.findByRole("heading", { name: "Scan" });
  const source = EventSourceFixture.opened[0];
  expect(source.url).toBe(`${activityPath}/stream?after_id=8`);
  act(() => source.connect());
  expect(screen.getByText("Live")).toBeTruthy();
  act(() => {
    source.send(event(9, "pairing"));
    source.disconnect();
  });
  expect(screen.getByText("Reconnecting")).toBeTruthy();
  expect(source.closed).toBe(false);
  act(() => {
    source.connect();
    source.send(event(9, "pairing"));
    source.send(event(10, "reader_edit"));
  });
  expect(screen.getAllByRole("heading", { name: "Pairing" })).toHaveLength(1);
  const list = screen.getByRole("list", { name: "Activity entries" });
  expect(within(list).getAllByRole("heading").map(({ textContent }) => textContent)).toEqual([
    "Reader edit", "Pairing", "Scan", "Card edit",
  ]);

  fireEvent.click(screen.getByRole("button", { name: "Load older activity" }));
  await screen.findByRole("heading", { name: "Connection" });
  expect(fetch.mock.calls.some(([path]) => path.includes("before_id=5"))).toBe(true);
  expect(EventSourceFixture.opened).toHaveLength(1);
  view.unmount();
  expect(source.closed).toBe(true);
});

test("offers a reconnect action after a terminal stream error", async () => {
  vi.stubGlobal("fetch", mockApi(() => pageResponse([event(8, "scan")])));
  render(<ActivityPage />);
  await screen.findByRole("heading", { name: "Scan" });
  act(() => EventSourceFixture.opened[0].disconnect(true));
  expect(screen.getByText("Live connection unavailable")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Reconnect" }));
  await waitFor(() => expect(EventSourceFixture.opened).toHaveLength(2));
  expect(EventSourceFixture.opened[0].closed).toBe(true);
});

test("saves retention through the protected API and refreshes the purged history", async () => {
  let pages = 0;
  const fetch = mockApi(() => ++pages === 1 ? pageResponse([event(8, "scan")]) : pageResponse());
  vi.stubGlobal("fetch", fetch);
  render(<ActivityPage />);
  await screen.findByRole("heading", { name: "Scan" });
  const days = await screen.findByRole<HTMLInputElement>("spinbutton", { name: "Keep activity for (days)" });
  expect(days.value).toBe("30");
  fireEvent.change(days, { target: { value: "7" } });
  fireEvent.click(screen.getByRole("button", { name: "Save retention" }));
  await screen.findByText("Retention saved.");
  const mutation = fetch.mock.calls.find(([, options]) => options?.method === "PUT");
  expect(mutation?.[0]).toBe(`${activityPath}/retention`);
  expect(mutation?.[1]).toMatchObject({
    method: "PUT",
    headers: { "X-Beepcorn-Request": "1", "Content-Type": "application/json" },
    body: JSON.stringify({ days: 7 }),
  });
  await screen.findByText("No activity yet.");
  expect(screen.queryByRole("heading", { name: "Scan" })).toBeNull();
  expect(EventSourceFixture.opened[0].closed).toBe(true);
});

test("announces history errors and lets the user retry", async () => {
  let requests = 0;
  vi.stubGlobal("fetch", mockApi(() => ++requests === 1 ? new Response(null, { status: 503 }) : pageResponse()));
  render(<ActivityPage />);
  expect((await screen.findByRole("alert")).textContent).toBe("Unable to load activity.");
  fireEvent.click(screen.getByRole("button", { name: "Retry history" }));
  await screen.findByText("No activity yet.");
  expect(EventSourceFixture.opened).toHaveLength(1);
});
