// SPDX-License-Identifier: AGPL-3.0-only
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { PlayDialog } from "./PlayDialog";
import { CardPreferences, PlaybackPreferences } from "./Preferences";
import { defaults } from "./fixtures";

beforeEach(() => {
  Object.defineProperty(HTMLDialogElement.prototype, "close", {
    configurable: true, value(this: HTMLDialogElement) { this.open = false; },
  });
  Object.defineProperty(HTMLDialogElement.prototype, "showModal", {
    configurable: true, value(this: HTMLDialogElement) { this.open = true; },
  });
});
afterEach(() => {
  cleanup();
  Reflect.deleteProperty(HTMLDialogElement.prototype, "showModal");
  Reflect.deleteProperty(HTMLDialogElement.prototype, "close");
});

test("saves independent repeated taps, feedback and guarded power actions", async () => {
  const request = vi.fn<typeof fetch>(async () => Response.json(defaults));
  render(<PlaybackPreferences request={request} />);
  const film = await screen.findByLabelText("Tap the same film again");
  expect(within(film).queryByText("Next episode")).toBeNull();
  fireEvent.change(film, { target: { value: "ignore" } });
  fireEvent.change(screen.getByLabelText("Tap the same series again"), { target: { value: "next_episode" } });
  fireEvent.change(screen.getByLabelText("After playback finishes"), { target: { value: "off" } });
  fireEvent.change(screen.getByLabelText(/Delay before/), { target: { value: "20" } });
  fireEvent.change(screen.getByLabelText("Episode limit"), { target: { value: "2" } });
  fireEvent.click(screen.getByLabelText(/Enable feedback/));
  fireEvent.click(screen.getByText("Save playback defaults"));
  expect(await screen.findByText("Playback preferences saved.")).toBeTruthy();
  const [url, options] = request.mock.lastCall!;
  expect(url).toBe("/api/v1/settings/playback");
  expect(options?.method).toBe("PUT");
  expect(JSON.parse(String(options?.body))).toEqual({
    ...defaults, film_rescan: "ignore", series_rescan: "next_episode", feedback: false,
    end: { action: "off", delay_seconds: 20 }, policy: { ...defaults.policy, episode_limit: 2 },
  });
});

test("clears a card limit without changing its design or unrelated overrides", async () => {
  const request = vi.fn<typeof fetch>(async () => Response.json({}));
  render(<CardPreferences path="cards/4" request={request} kind="series" policy={{ episode_limit: 3, film_start: "resume" }} />);
  expect(screen.queryByLabelText("Start films")).toBeNull();
  fireEvent.change(screen.getByLabelText("Episode limit"), { target: { value: "" } });
  fireEvent.change(screen.getByLabelText(/When all/), { target: { value: "stop" } });
  fireEvent.click(screen.getByText("Save card playback"));
  expect(await screen.findByText("Playback preferences saved.")).toBeTruthy();
  const [url, options] = request.mock.lastCall!;
  expect(url).toBe("/api/v1/cards/4");
  expect(options?.method).toBe("PATCH");
  expect(JSON.parse(String(options?.body))).toEqual({
    playback_overrides: { episode_limit: null, film_start: "resume", exhaustion: "stop" },
  });
});

function dialog(outcome: string, empty = false) {
  const calls: object[] = [];
  const request: typeof fetch = async (url, options) => {
    if (url === "/api/v1/readers") return Response.json(empty ? [] : ["one", "two", "writer"].map((id) => ({
      id, name: id, role: id === "writer" ? "programming" : "both", destination_id: "room", plex_profile_id: "guest",
    })));
    if (url === "/api/v1/playback-destinations") return Response.json([{ id: "room", name: "TV" }]);
    const body = JSON.parse(String(options?.body));
    calls.push(body);
    return Response.json(body.confirmation ? { outcome } : { outcome: "confirm", confirmation: "switch" });
  };
  render(<PlayDialog card={{ id: 5, target: { title: "Orbit" } }} request={request} onClose={vi.fn()} />);
  return calls;
}

test("switch confirmation belongs to the selected reader and requires a separate action", async () => {
  const calls = dialog("submitted");
  const picker = await screen.findByLabelText(/Reader, destination/);
  expect(screen.queryByText(/writer/)).toBeNull();
  fireEvent.change(picker, { target: { value: "one" } });
  fireEvent.click(screen.getByText("Play"));
  await screen.findByText("Confirm switch");
  fireEvent.change(picker, { target: { value: "two" } });
  fireEvent.click(screen.getByText("Play"));
  fireEvent.click(await screen.findByText("Confirm switch"));
  expect(await screen.findByText("Playback action verified.")).toBeTruthy();
  expect(calls).toEqual([
    { reader_id: "one", card_id: 5 }, { reader_id: "two", card_id: 5 },
    { reader_id: "two", card_id: 5, confirmation: "switch" },
  ]);
});

test("expired confirmation gives recovery guidance and a fresh action", async () => {
  dialog("unavailable");
  fireEvent.change(await screen.findByLabelText(/Reader, destination/), { target: { value: "one" } });
  fireEvent.click(screen.getByText("Play"));
  fireEvent.click(await screen.findByText("Confirm switch"));
  expect((await screen.findByRole("alert")).textContent).toContain("expired");
  expect(screen.getByText("Play")).toBeTruthy();
});

test("no playable readers points to setup", async () => {
  dialog("submitted", true);
  expect((await screen.findByRole("link")).getAttribute("href")).toBe("/settings");
  expect(screen.queryByText("Play")).toBeNull();
});

test.each(["submitted", "unavailable", "timeout"])("a separate stop request handles %s without replaying play", async (outcome) => {
  const calls: object[] = [];
  const request: typeof fetch = async (input, options) => {
    if (input === "/api/v1/readers") return Response.json([
      { id: "desk", name: "Desk", role: "both", destination_id: "room", plex_profile_id: "701" },
    ]);
    if (input === "/api/v1/playback-destinations") return Response.json([{ id: "room", name: "TV" }]);
    calls.push(JSON.parse(String(options?.body)));
    return Response.json({ outcome });
  };
  render(<PlayDialog card={{ id: 3, target: { title: "Orbit" } }} request={request} onClose={vi.fn()} />);
  fireEvent.change(await screen.findByLabelText(/Reader, destination/), { target: { value: "desk" } });
  fireEvent.click(screen.getByText("Stop this card"));
  if (outcome === "submitted") {
    await screen.findByText("Playback stopped.");
    expect(screen.queryByText("Stop this card")).toBeNull();
  } else {
    expect((await screen.findByRole("alert")).textContent).toContain("Could not verify a stop");
  }
  expect(calls).toEqual([{ reader_id: "desk", card_id: 3, action: "stop" }]);
});
