// SPDX-License-Identifier: AGPL-3.0-only
import { afterEach, expect, test, vi } from "vitest";
import { manualCommand, observe, snapshot, submit } from "./client";

const view = {
  generation: "first", sequence: 3, now_ms: 6000, speed: 0,
  actors: [{ alias: "desk", kind: "reader", version: 5 }],
  epoch: 1, fixture: "clean", events: [],
  projection: { rooms: [], readers: [], cards: [] },
};

class Stream extends EventTarget {
  static CLOSED = 2;
  static CONNECTING = 0;
  static all: Stream[] = [];
  readyState = 1;
  onerror?: () => void;
  constructor(readonly url: string) {
    super();
    Stream.all.push(this);
  }
  close() { this.readyState = Stream.CLOSED; }
}

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  Stream.all = [];
});

test("keeps manual Shield and TV controls distinct and sends exact seek milliseconds", () => {
  expect(manualCommand(true, { op: "power", on: false })).toEqual({ op: "television", control: "player", value: false });
  expect(manualCommand(false, { op: "power", on: false })).toEqual({ op: "television", control: "power", value: false });
  expect(manualCommand(true, { op: "seek", ms: 355001 })).toEqual({ op: "seek", position_ms: 355001 });
  expect(manualCommand(true, { op: "launch_plex", on: true })).toEqual({ op: "television", control: "app", value: "plex" });
});

test("binds a single guarded action to the displayed actor revision and never retries on ambiguity", async () => {
  const fetch = vi.fn().mockResolvedValueOnce(Response.json(view))
    .mockRejectedValueOnce(new TypeError("No response"))
    .mockResolvedValueOnce(new Response("withheld", { status: 409 }));
  vi.stubGlobal("fetch", fetch);
  const signal = new AbortController().signal;
  const room = await snapshot(signal);
  const action = () => submit(room, "csrf", "desk", { op: "present", card: "blank" }, signal);
  await expect(action()).rejects.toThrow("No response");
  expect(fetch).toHaveBeenCalledTimes(2);
  const [path, init] = fetch.mock.calls[1];
  expect(path).toBe("/room/api/v1/actions");
  expect(init).toMatchObject({
    method: "POST", credentials: "same-origin", redirect: "error",
    headers: { "X-Beepcorn-Request": "1", "X-Room-CSRF": "csrf" },
  });
  expect(JSON.parse(init.body)).toEqual({
    generation: "first", action_id: expect.any(String), target: "desk", version: 5,
    command: { op: "present", card: "blank" },
  });
  await expect(action()).rejects.toMatchObject({ status: 409 });
  expect(JSON.parse(fetch.mock.calls[2][1].body).action_id).not.toBe(JSON.parse(init.body).action_id);
  await expect(submit(room, "csrf", "missing", { op: "lift" }, signal)).rejects.toMatchObject({ status: 409 });
  expect(fetch).toHaveBeenCalledTimes(3);
});

test("coalesces changes, rejects cursor gaps, resynchronises and stops on session expiry", async () => {
  vi.useFakeTimers();
  const fetch = vi.fn().mockResolvedValueOnce(Response.json(view))
    .mockResolvedValueOnce(Response.json({ ...view, sequence: 5 }))
    .mockResolvedValueOnce(Response.json({ ...view, sequence: 40 }))
    .mockResolvedValueOnce(new Response(null, { status: 401 }));
  vi.stubGlobal("fetch", fetch);
  vi.stubGlobal("EventSource", Stream);
  const controller = new AbortController();
  const update = vi.fn(), offline = vi.fn(), expired = vi.fn(), gap = vi.fn();
  observe(controller.signal, update, offline, expired, gap);
  await vi.advanceTimersByTimeAsync(1);
  const stream = Stream.all[0];
  expect(stream.url).toBe("/room/api/v1/events?generation=first&cursor=3");
  for (const lastEventId of ["4", "5"]) stream.dispatchEvent(new MessageEvent("change", { lastEventId }));
  await vi.advanceTimersByTimeAsync(60);
  expect(update).toHaveBeenCalledTimes(2);
  expect(update).toHaveBeenLastCalledWith(expect.objectContaining({ sequence: 5 }));
  stream.dispatchEvent(new MessageEvent("change", { lastEventId: "40" }));
  expect(gap).toHaveBeenCalledTimes(1);
  expect(stream.readyState).toBe(Stream.CLOSED);
  await vi.advanceTimersByTimeAsync(1);
  expect(Stream.all[1].url).toMatch(/cursor=40$/);
  Stream.all[1].onerror?.();
  expect(offline).toHaveBeenCalled();
  await vi.advanceTimersByTimeAsync(30000);
  expect(expired).toHaveBeenCalledTimes(1);
  expect(fetch).toHaveBeenCalledTimes(4);
  controller.abort();
});

test("advances the playhead only from authenticated snapshots, then stops polling when paused", async () => {
  vi.useFakeTimers();
  const fetch = vi.fn().mockResolvedValueOnce(Response.json({ ...view, speed: 10 }))
    .mockResolvedValueOnce(Response.json({ ...view, now_ms: 11003 }));
  vi.stubGlobal("fetch", fetch);
  vi.stubGlobal("EventSource", Stream);
  const controller = new AbortController();
  const update = vi.fn();
  observe(controller.signal, update, vi.fn(), vi.fn(), vi.fn());
  await vi.advanceTimersByTimeAsync(5001);
  expect(update).toHaveBeenLastCalledWith(expect.objectContaining({ now_ms: 11003 }));
  expect(fetch).toHaveBeenCalledTimes(2);
  controller.abort();
  expect(Stream.all[0].readyState).toBe(Stream.CLOSED);
});
