// SPDX-License-Identifier: AGPL-3.0-only
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { Workbench } from "./Workbench";
import { scenarioRequest, type ScenarioStatus } from "./service";

const preset = {
  name: "film-night", fixture: "family@1", seed: 2, steps: 5, duration_ms: 5000, household: 1,
  faults: 0, assertions: 1, restart: false, reset: true,
} as const;
const status: ScenarioStatus = {
  revision: 4, presets: [preset], selected: preset, complete: false, failure: null, divergence: null,
  recording: { active: false, name: null, steps: 0, incomplete: null },
  index: 0, replaying: false,
};
const model = { status, busy: false, notice: "", run: vi.fn() };

afterEach(() => {
  cleanup();
  vi.resetAllMocks();
  vi.unstubAllGlobals();
  Reflect.deleteProperty(HTMLDialogElement.prototype, "showModal");
  Reflect.deleteProperty(HTMLDialogElement.prototype, "close");
});

test("passes exact bytes to server validation with local mutation guards and caps imports before transmission", async () => {
  const fetch = vi.fn().mockResolvedValueOnce(new Response("sensitive-error", { status: 422 }));
  vi.stubGlobal("fetch", fetch);
  const signal = new AbortController().signal;
  const file = new File(['{"version":1,"version":2}'], "unsafe.json");
  await expect(scenarioRequest("csrf-demo", signal, { op: "import", file })).rejects.toMatchObject({ status: 422 });
  expect(fetch).toHaveBeenCalledWith("/room/api/v1/scenarios/import", expect.objectContaining({
    method: "POST", body: file, credentials: "same-origin", redirect: "error",
    headers: { "X-Room-CSRF": "csrf-demo", "X-Beepcorn-Request": "1", "Content-Type": "application/json" },
  }));
  await expect(scenarioRequest("csrf-demo", signal, {
    op: "import", file: new File([new Uint8Array(1048577)], "big.json"),
  })).rejects.toMatchObject({ status: 413 });
  expect(fetch).toHaveBeenCalledTimes(1);
});

test("requires preview and explicit destructive confirmation before beginning replay", () => {
  // jsdom implements the element but lacks the native methods.
  Object.assign(HTMLDialogElement.prototype, {
    showModal(this: HTMLDialogElement) { this.open = true; },
    close(this: HTMLDialogElement) { this.open = false; },
  });
  const view = render(<Workbench model={model} disabled={false} />);
  fireEvent.click(screen.getByText("Scenarios and recordings"));
  expect(screen.getByText("family@1 · Seed 2")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Replay from start…" }));
  expect(model.run).not.toHaveBeenCalled();
  const next = { ...status, revision: 5, selected: { ...preset, name: "replacement" } };
  view.rerender(<Workbench model={{ ...model, status: next }} disabled={false} />);
  const dialog = screen.getByRole("dialog");
  expect(dialog.textContent).toContain("film-night");
  expect(dialog.textContent).not.toContain("replacement");
  expect(screen.getByRole("alert").textContent).toContain("selection changed");
  const reset = () => screen.getByRole("button", { name: "Reset for replay" });
  expect(reset().hasAttribute("disabled")).toBe(true);
  fireEvent.click(reset());
  expect(model.run).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Close" }));
  fireEvent.click(screen.getByRole("button", { name: "Replay from start…" }));
  fireEvent.click(reset());
  expect(model.run).toHaveBeenCalledWith({ op: "begin", confirm: true, revision: 5 });
});

test("keeps expectations typed and offers no download for an active incomplete recording", () => {
  const recording = { active: true, steps: 3, name: "night", incomplete: "Interrupted." };
  render(<Workbench model={{ ...model, status: { ...status, recording } }} disabled={false} />);
  fireEvent.click(screen.getByText("Scenarios and recordings"));
  expect(screen.getByRole("alert").textContent).toContain("Incomplete recording");
  expect(screen.queryByRole("button", { name: "Download scenario" })).toBeNull();
  fireEvent.change(screen.getByLabelText("Expectation"), { target: { value: "starts" } });
  fireEvent.click(screen.getByRole("button", { name: "Add expectation" }));
  expect(model.run).toHaveBeenCalledWith({ op: "expect", metric: "lounge.starts", equals: 0 });
});

test("shows the first replay divergence and does not report success", () => {
  const failed = {
    ...status, failure: "Expectation failed.",
    divergence: { step: 2, seed: 2, expected: "idle", actual: "playing", command: "./scripts/living-room run film-night --seed 2" },
  };
  render(<Workbench model={{ ...model, status: failed }} disabled={false} />);
  fireEvent.click(screen.getByText("Scenarios and recordings"));
  expect(screen.getByRole("region", { name: "First divergence" }).textContent).toContain("Observed playing");
  expect(screen.queryByText("Replay complete.")).toBeNull();
});

test("downloads only the previewed revision and rejects stale exports without retry", async () => {
  render(<Workbench model={model} disabled={false} />);
  fireEvent.click(screen.getByText("Scenarios and recordings"));
  fireEvent.click(screen.getByRole("button", { name: "Download scenario" }));
  expect(model.run).toHaveBeenCalledWith({ op: "export", revision: 4 });
  const fetch = vi.fn().mockResolvedValueOnce(new Response(null, { status: 409 }));
  vi.stubGlobal("fetch", fetch);
  await expect(scenarioRequest("csrf-demo", new AbortController().signal, model.run.mock.calls[0][0]))
    .rejects.toMatchObject({ status: 409 });
  expect(fetch).toHaveBeenCalledTimes(1);
  expect(fetch).toHaveBeenCalledWith("/room/api/v1/scenarios/export?revision=4", expect.objectContaining({
    credentials: "same-origin", cache: "no-store", redirect: "error",
  }));
});
