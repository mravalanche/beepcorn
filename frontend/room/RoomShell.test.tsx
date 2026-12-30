// SPDX-License-Identifier: AGPL-3.0-only
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { ThemeProvider } from "../src/theme";
import { Access } from "./Access";
import { RoomShell } from "./RoomShell";

beforeEach(() => {
  vi.stubGlobal("matchMedia", () => Object.assign(new EventTarget(), { matches: false }));
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

test("keeps simulation, theme and public source visible without household navigation", () => {
  render(
    <ThemeProvider initialPreference="dark">
      <RoomShell connection="offline">No connection</RoomShell>
    </ThemeProvider>,
  );
  expect(screen.getByRole("heading", { name: "Virtual Living Room" })).toBeTruthy();
  expect(screen.getByText("Simulation")).toBeTruthy();
  expect(screen.getByText("Disconnected")).toBeTruthy();
  expect(screen.getByRole("link", { name: "Source code" }).getAttribute("href")).toBe("/source");
  expect(screen.queryByRole("navigation")).toBeNull();
  expect(document.documentElement.dataset.theme).toBe("dark");
  fireEvent.change(screen.getByLabelText("Theme"), { target: { value: "light" } });
  expect(document.documentElement.dataset.theme).toBe("light");
});

test("access uses a masked, single-use code and never displays a raw error", async () => {
  const unlock = vi.fn().mockRejectedValue(new Error("canary"));
  render(<Access onUnlock={unlock} />);
  const field = screen.getByLabelText<HTMLInputElement>("Room code");
  expect(field.type).toBe("password");
  const submit = screen.getByRole("button", { name: "Unlock room" });
  fireEvent.click(submit);
  expect(unlock).not.toHaveBeenCalled();
  fireEvent.change(field, { target: { value: "  canary  " } });
  fireEvent.click(submit);
  fireEvent.click(submit);
  expect(unlock).toHaveBeenCalledTimes(1);
  expect(unlock).toHaveBeenCalledWith("canary");
  expect(field.value).toBe("");
  const alert = await screen.findByRole("alert");
  expect(alert.textContent).not.toContain("canary");
  expect(document.activeElement).toBe(field);
});

test("restores the session first and exchanges a code only over a local guarded POST", async () => {
  const { RoomApp } = await import("./RoomApp");
  const fetch = vi.fn()
    .mockResolvedValueOnce(new Response("{}", { status: 401 }))
    .mockResolvedValueOnce(Response.json({ csrf: "csrf-canary" }));
  vi.stubGlobal("fetch", fetch);
  render(<ThemeProvider><RoomApp /></ThemeProvider>);
  const field = await screen.findByLabelText("Room code");
  expect(fetch).toHaveBeenCalledWith("/room/api/v1/session", expect.objectContaining({ redirect: "error" }));
  fireEvent.change(field, { target: { value: "code-canary" } });
  fireEvent.click(screen.getByRole("button", { name: "Unlock room" }));
  await screen.findByText(/Room unlocked/);
  expect(fetch).toHaveBeenCalledWith("/room/api/v1/access", expect.objectContaining({
    method: "POST", credentials: "same-origin", redirect: "error", cache: "no-store",
    headers: { "Content-Type": "application/json", "X-Beepcorn-Request": "1" },
    body: JSON.stringify({ code: "code-canary" }),
  }));
  expect(document.body.innerHTML).not.toContain("canary");
});
