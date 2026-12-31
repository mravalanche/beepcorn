// SPDX-License-Identifier: AGPL-3.0-only

export type Card = {
  alias: string;
  label: string;
  tile?: number;
  sticker: "blank" | "written" | "disabled" | "unreadable";
  binding: "verified" | "unpaired" | "unknown";
  design?: { title: string; revision: number; printed: boolean };
};

export type PairingStep =
  | "present" | "confirm" | "phone" | "verify" | "remove" | "mismatch"
  | "complete" | "cancelled" | "expired" | "disconnected" | "failed";

export type Cue = {
  kind: "read" | "confirm" | "success" | "failure" | "unknown_tag";
  outcome: "requested" | "delivered" | "muted" | "disabled" | "failed";
  atMs: number;
};

export type Reader = {
  alias: string;
  name: string;
  role: "programming" | "playback" | "both" | "unassigned";
  profile?: string;
  destination?: string;
  conflict?: boolean;
  card: string | null;
  connected: boolean;
  capabilities: {
    read: boolean;
    removal: boolean;
    write: boolean;
    readback: boolean;
    phone: boolean;
    light: boolean;
    sound: boolean;
    volume: number;
  };
  pairing?: PairingStep;
  phoneCard?: string;
  write?: "queued" | "written" | "checking" | "failed" | "lost";
  cues: readonly Cue[];
};

export type ReaderCommand =
  | { op: "present" | "phone"; card: string }
  | { op: "report" | "lift" | "rescan" };

export type ReaderActions = {
  disabled?: boolean;
  onCommand: (target: string, command: ReaderCommand) => void;
};

export function canReport(reader: Reader) {
  return reader.connected && reader.capabilities.read && reader.capabilities.removal;
}

export function bindingLabel(card: Card) {
  if (card.sticker === "disabled") return "Disabled";
  if (card.sticker === "unreadable") return "Unreadable";
  if (card.sticker === "blank") return "Blank";
  if (card.binding === "verified") return "Paired";
  return card.binding === "unknown" ? "Unknown" : "Unpaired";
}

export function canUsePhone(reader: Reader) {
  return reader.capabilities.phone && !reader.conflict &&
    (reader.role === "both" || reader.role === "programming");
}
