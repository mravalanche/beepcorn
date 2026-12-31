// SPDX-License-Identifier: AGPL-3.0-only
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { Workspace } from "./Dashboard";
import { Timeline } from "./controls/Timeline";
import { empty, eventChains, filtered } from "./controls/chains";
import { example } from "./controls/sample";

afterEach(cleanup);

const button = (name: string) => screen.getByRole("button", { name });

test("uses the visible room for manual actions and follows the reader destination", () => {
  const send = vi.fn();
  render(<Workspace view={example} disabled={false} send={send} />);
  fireEvent.click(button("Pause"));
  expect(send).toHaveBeenCalledWith("lounge", { op: "pause" });
  fireEvent.click(button("Select Den reader"));
  expect(button("Study").getAttribute("aria-pressed")).toBe("true");
  fireEvent.click(button("TV on"));
  expect(send).toHaveBeenLastCalledWith("study", { op: "television", control: "power", value: true });
  fireEvent.click(button("Hide inspector"));
  expect(screen.queryByRole("complementary")).toBeNull();
  fireEvent.click(button("Show inspector"));
  expect(button("Study").getAttribute("aria-pressed")).toBe("true");
});

function inspectionControls() {
  const panel = within(screen.getByRole("complementary", { name: "Inspector" }));
  const button = (name: string) => panel.getByRole("button", { name });
  const change = (label: string, value: string) => fireEvent.change(panel.getByLabelText(label), { target: { value } });
  return { panel, button, change };
}

test("submits scoped profile and connection changes without assuming success", () => {
  const send = vi.fn();
  render(<Workspace view={example} disabled={false} send={send} />);
  const { panel, button, change } = inspectionControls();
  fireEvent.click(panel.getByText("Client and history"));
  change("Active Plex client", "sam");
  expect(send).toHaveBeenLastCalledWith("lounge", { op: "profile", profile: "sam" });
  expect(panel.getByLabelText<HTMLSelectElement>("Active Plex client").value).toBe("alex");
  fireEvent.click(panel.getByText("Device connections"));
  fireEvent.click(button("Disconnect Home Assistant"));
  expect(send).toHaveBeenLastCalledWith("ha", { op: "disconnect" });
});

test("sends inventory and fault changes only for the chosen device and operation", () => {
  const send = vi.fn();
  render(<Workspace view={example} disabled={false} send={send} />);
  const { panel, button, change } = inspectionControls();
  fireEvent.click(panel.getByText("Plex inventory", { selector: "summary" }));
  expect(panel.queryByRole("button", { name: "Rename" })).toBeNull();
  change("Plex inventory", "film");
  fireEvent.click(button("Rename"));
  expect(send).toHaveBeenLastCalledWith("plex", { op: "inventory", item: "film", change: "rename" });
  fireEvent.click(panel.getByText(/Faults and delays/));
  change("Fault target", "desk");
  change("Effect", "delay");
  change("Latency (ms)", "345");
  fireEvent.click(button("Add fault"));
  expect(send).toHaveBeenLastCalledWith("desk", {
    op: "fault", on: "scan", effect: "delay", phase: "before", hits: 1, occurrence: 1, ms: 345,
  });
});

test("keeps offline room and selection inspectable while blocking effects", () => {
  const send = vi.fn();
  render(<Workspace view={example} disabled send={send} />);
  for (const name of ["Lift", "Report again", "Pause", "TV off", "+5 s", "Run time"]) {
    expect(button(name).hasAttribute("disabled")).toBe(true);
    fireEvent.click(button(name));
  }
  fireEvent.click(button("Study"));
  expect(button("Study").getAttribute("aria-pressed")).toBe("true");
  expect(send).not.toHaveBeenCalled();
});

test("follows only explicit parent and request edges across simultaneous taps", () => {
  const events = example.events;
  const chain = filtered(events, empty, 1);
  expect(chain.map(event => event.sequence)).toEqual([1, 3, 5, 9, 10]);
  expect(filtered(events, { ...empty, destination: "lounge", reader: "hall" })).toHaveLength(0);
  expect(filtered(events, { ...empty, source: "app", outcome: "timeout", request: "6" })).toEqual([events[7]]);
  expect(filtered(events, { ...empty, start: "2000", end: "2000" })).toHaveLength(events.length);
  expect(filtered(events, { ...empty, start: "2001" })).toHaveLength(0);
  expect(eventChains(events.slice(2)).get(3)?.missing).toBe(true);
});

test("freezes the evidence window independently of playback, bounds rendering and resumes live", () => {
  const { rerender } = render(<Timeline view={example} />);
  fireEvent.click(button("Follow chain for event 2"));
  const rows = () => within(screen.getByRole("list", { name: "Room events" })).getAllByRole("listitem");
  expect(rows()).toHaveLength(5);
  expect(rows().at(-1)?.textContent).toContain("timeout");
  expect(within(rows()[3]).getByText("unknown")).toBeTruthy();
  const events = Array.from({ length: 256 }, (_, index) => ({ ...example.events[0], sequence: 10 + index }));
  rerender(<Timeline view={{ ...example, events }} />);
  expect(rows()).toHaveLength(5);
  fireEvent.click(button("Follow live"));
  expect(rows()).toHaveLength(24);
  expect(rows()[0].textContent).toContain("#265");
  fireEvent.click(button("Next events"));
  expect(rows()[0].textContent).toContain("#241");
  expect(screen.getByText(/History before #10/)).toBeTruthy();
});

test("counts waiting barriers and cancels by target and operation without a name", () => {
  const send = vi.fn();
  const faults = [{
    target: "desk", on: "scan", phase: "before", effect: "barrier", waiting: true,
    remaining: 0, occurrence: 1, seen: 1, ms: null, conflict: null,
  }];
  const view = { ...example, projection: { ...example.projection, faults } };
  render(<Workspace view={view} disabled={false} send={send} />);
  expect(screen.getByText("1 active fault")).toBeTruthy();
  fireEvent.click(screen.getByText("Faults and delays · 1 · 1 waiting"));
  expect(screen.getByText("Waiting at barrier")).toBeTruthy();
  expect(screen.getByText(/Clear cancels the waiting command/)).toBeTruthy();
  expect(screen.queryByText(/0 hits left/)).toBeNull();
  fireEvent.click(button("Cancel and clear desk scan"));
  expect(send).toHaveBeenCalledWith("desk", { op: "clear", on: "scan" });
  fireEvent.change(screen.getByLabelText("Barrier to release"), { target: { value: "known" } });
  fireEvent.click(button("Release barrier"));
  expect(send).toHaveBeenLastCalledWith("app", { op: "release", barrier: "known" });
});

test("simulates buffering, resumes from it and reports revoked single-item support", () => {
  const send = vi.fn();
  const { rerender } = render(<Workspace view={example} disabled={false} send={send} />);
  fireEvent.click(screen.getByText("Input, seek and Shield controls"));
  fireEvent.click(button("Simulate buffering"));
  expect(send).toHaveBeenCalledWith("lounge", { op: "buffer" });
  const rooms = example.projection.rooms.map(room => ({
    ...room, breached: true, singleItem: false,
    stream: room.stream && { ...room.stream, state: "buffering" as const },
  }));
  rerender(<Workspace view={{ ...example, projection: { ...example.projection, rooms } }} disabled={false} send={send} />);
  expect(screen.getByText("Revoked after autoplay")).toBeTruthy();
  expect(button("Simulate buffering").hasAttribute("disabled")).toBe(true);
  fireEvent.click(button("Resume"));
  expect(send).toHaveBeenLastCalledWith("lounge", { op: "resume" });
});
