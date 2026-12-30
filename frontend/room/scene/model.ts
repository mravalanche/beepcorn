// SPDX-License-Identifier: AGPL-3.0-only

export type Stream = {
  title: string;
  episode?: string;
  tile?: number;
  positionMs: number;
  durationMs: number;
  state: "playing" | "paused" | "buffering" | "unknown";
  profile?: string;
  source: "manual" | "beepcorn" | "unknown";
};

export type Room = {
  alias: string;
  name: string;
  powered: boolean | null;
  inputs: readonly string[];
  input: string | null;
  shield: {
    alias: string;
    input: string;
    awake: boolean | null;
    connected: boolean | null;
    plexOpen: boolean | null;
    ready: boolean | null;
  };
  observation: "current" | "stale" | "unknown";
  stream: Stream | null;
};

export type DeviceCommand =
  | { op: "power" | "network" | "ready" | "launch_plex"; on: boolean }
  | { op: "select_input"; input: string }
  | { op: "pause" | "buffer" | "resume" | "stop" }
  | { op: "seek"; ms: number };

export type DeviceActions = {
  disabled?: boolean;
  onCommand: (target: string, command: DeviceCommand) => void;
};

export function duration(ms: number) {
  const seconds = Math.floor(ms / 1000);
  const hours = Math.floor(seconds / 3600);
  const parts = [Math.floor(seconds / 60) % 60, seconds % 60]
    .map(value => String(value).padStart(2, "0"));
  return [hours || null, ...parts].filter(value => value !== null).join(":");
}
