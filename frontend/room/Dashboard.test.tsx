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

test("submits scoped profile, inventory, fault and connection changes without assuming success", () => {
  const send = vi.fn();
  render(<Workspace view={example} disabled={false} send={send} />);
  const change = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
  fireEvent.click(screen.getByText("Client and history"));
  change("Active Plex client", "sam");
  expect(send).toHaveBeenLastCalledWith("lounge", { op: "profile", profile: "sam" });
  expect(screen.getByLabelText<HTMLSelectElement>("Active Plex client").value).toBe("alex");
  fireEvent.click(screen.getByText("Device connections"));
  fireEvent.click(button("Disconnect Home Assistant"));
  expect(send).toHaveBeenLastCalledWith("ha", { op: "disconnect" });
  fireEvent.click(screen.getByText("Plex inventory", { selector: "summary" }));
  expect(screen.queryByRole("button", { name: "Rename" })).toBeNull();
  change("Plex inventory", "film");
  fireEvent.click(button("Rename"));
  expect(send).toHaveBeenLastCalledWith("plex", { op: "inventory", item: "film", change: "rename" });
  fireEvent.click(screen.getByText(/Faults and delays/));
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
