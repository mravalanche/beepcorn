// SPDX-License-Identifier: AGPL-3.0-only
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { RoomScene } from "./RoomScene";
import { lounge, standby, stream, study } from "./examples";
import type { Room } from "./model";

afterEach(cleanup);

function scene(room: Room = lounge, disabled = false) {
  const onCommand = vi.fn();
  const onSelect = vi.fn();
  render(<RoomScene rooms={[room, study]} selected={room.alias} onSelect={onSelect} onCommand={onCommand} disabled={disabled} />);
  return { onCommand, onSelect, tv: within(screen.getByRole("group", { name: "Lounge TV" })) };
}

function press(name: string) {
  fireEvent.click(screen.getByRole("button", { name }));
}

test("shows episode, profile and position and keeps room selection separate from device effects", () => {
  const { onCommand, onSelect, tv } = scene();
  expect(tv.getByText("The Lantern Trail")).toBeTruthy();
  expect(tv.getByText("S1 E3 · Into the Mist")).toBeTruthy();
  expect(tv.getByText("Playing · Alex")).toBeTruthy();
  expect(tv.getByRole("progressbar").getAttribute("aria-valuetext")).toBe("05:30 of 20:00");
  expect(screen.getByText("Beepcorn playback")).toBeTruthy();
  press("Study");
  expect(onSelect).toHaveBeenCalledWith("study");
  expect(onCommand).not.toHaveBeenCalled();
});

test.each([
  [{ ...lounge, powered: false }, "Standby"],
  [{ ...lounge, input: "Live TV" }, "Live TV"],
  [{ ...lounge, shield: { ...lounge.shield, connected: false } }, "Shield offline"],
] as const)("keeps a server stream off a disconnected or inactive display", (room, status) => {
  const { tv } = scene(room);
  expect(tv.queryByText(stream.title)).toBeNull();
  expect(tv.getByText(status)).toBeTruthy();
  expect(screen.getByRole("status").textContent).toContain("Plex reports The Lantern Trail playing");
});

test("delegates manual controls once and waits for observed state", () => {
  const { onCommand, tv } = scene();
  press("TV off");
  press("Pause");
  press("Stop");
  expect(tv.getByText("Playing · Alex")).toBeTruthy();
  fireEvent.click(screen.getByText("Input, seek and Shield controls"));
  fireEvent.change(screen.getByLabelText("TV input"), { target: { value: "HDMI 2" } });
  fireEvent.change(screen.getByLabelText("Seek position"), { target: { value: "120000" } });
  expect(onCommand).toHaveBeenCalledTimes(4);
  press("Seek");
  press("Sleep Shield");
  press("Disconnect Shield");
  press("Close Plex");
  press("Set Plex not ready");
  expect(onCommand.mock.calls).toEqual([
    ["lounge", { op: "power", on: false }],
    ["shield", { op: "pause" }],
    ["shield", { op: "stop" }],
    ["lounge", { op: "select_input", input: "HDMI 2" }],
    ["shield", { op: "seek", ms: 120000 }],
    ["shield", { op: "power", on: false }],
    ["shield", { op: "network", on: false }],
    ["shield", { op: "launch_plex", on: false }],
    ["shield", { op: "ready", on: false }],
  ]);
});

test("distinguishes an awake TV from the Shield and disabled controls", () => {
  const { onCommand } = scene(standby);
  press("Pause");
  press("Stop");
  press("TV on");
  fireEvent.click(screen.getByText("Input, seek and Shield controls"));
  press("Wake Shield");
  expect(onCommand.mock.calls).toEqual([
    ["lounge", { op: "power", on: true }],
    ["shield", { op: "power", on: true }],
  ]);
});

test("keeps stale data unknown and blocks all device effects while offline", () => {
  const { tv, onCommand } = scene({ ...lounge, observation: "stale" }, true);
  expect(tv.getByText("Stale observation")).toBeTruthy();
  expect(tv.queryByText(stream.title)).toBeNull();
  press("Pause");
  press("TV off");
  fireEvent.click(screen.getByText("Input, seek and Shield controls"));
  press("Disconnect Shield");
  expect(onCommand).not.toHaveBeenCalled();
});

test("offers resume from pause and explicit artwork fallback", () => {
  const { onCommand, tv } = scene({ ...lounge, stream: { ...stream, state: "paused", tile: undefined } });
  expect(tv.getByText("No artwork")).toBeTruthy();
  press("Resume");
  expect(onCommand).toHaveBeenCalledWith("shield", { op: "resume" });
});
