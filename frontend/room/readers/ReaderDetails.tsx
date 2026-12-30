// SPDX-License-Identifier: AGPL-3.0-only
import { Feedback, StatusLabel } from "../../src/ui";
import { duration } from "../scene/model";
import { type Card, type PairingStep, type Reader, canReport, canUsePhone } from "./model";

const pairing: Record<PairingStep, string> = {
  present: "Pairing in Beepcorn. Present the next card.",
  confirm: "Known sticker. Review replacement in Beepcorn.",
  phone: "Lift the card, copy the phone write here, then present it again for verification.",
  verify: "Waiting for readback. Leave the card on the reader.",
  remove: "Verified. Lift the card before continuing.",
  mismatch: "Readback didn’t match. Lift the card and choose Retry card in Beepcorn.",
  complete: "Last session · Pairing verified.",
  cancelled: "Last session · Pairing cancelled.",
  expired: "Pairing expired. Start again in Beepcorn.",
  disconnected: "Pairing disconnected. Check the saved link in Beepcorn.",
  failed: "Pairing failed. Check the sticker and the saved link in Beepcorn.",
};

function guidance(step: PairingStep, reader: Reader) {
  if (!reader.card) {
    if (step === "phone") return "Copy the phone write here, then present the same card for verification.";
    if (step === "mismatch") return "Readback didn’t match. Choose Retry card in Beepcorn.";
    if (step === "complete" || step === "cancelled") return null;
  }
  return pairing[step];
}

const writes = {
  queued: "Write queued",
  written: "Sticker written",
  checking: "Checking sticker",
  failed: "Write failed",
  lost: "Readback lost",
};

const roles = {
  both: "Playback and programming",
  programming: "Programming only",
  playback: "Playback only",
  unassigned: "Unassigned",
};

const cues = {
  read: "Read acknowledged",
  confirm: "Confirm switch",
  success: "Playback verified",
  unknown_tag: "Unknown card",
  failure: "Failure",
};

export function ReaderGuidance({ reader }: { reader: Reader }) {
  const { pairing: step, write } = reader;
  const phoneUnavailable = step === "phone" && (!canReport(reader) || !canUsePhone(reader));
  const message = phoneUnavailable ? "Phone verification unavailable. Check the reader in Beepcorn."
    : step && guidance(step, reader);
  const failed = phoneUnavailable || write === "failed" || write === "lost" ||
    step === "mismatch" || step === "failed" || step === "disconnected";
  return (
    <>
      {!canReport(reader) && (
        <Feedback tone="pending">
          {!reader.connected ? "Reader disconnected." : "Reliable scans need both reading and lift detection."}
          {" "}Moving a card only changes its physical position.
        </Feedback>
      )}
      {(message || write) && (
        <Feedback tone={failed ? "error" : step === "complete" || step === "remove" ? "ready" : "pending"}>
          {write && <strong>{writes[write]}. </strong>}{message}
        </Feedback>
      )}
    </>
  );
}

export function ReaderDetails({ reader, card }: { reader: Reader; card?: Card }) {
  const { capabilities: caps, cues: history } = reader;
  const features = [
    caps.read && "Read", caps.removal && "Lift detection", caps.write && "Write",
    caps.readback && "Readback", caps.phone && "Phone verification",
    caps.light && "Light", caps.sound && `Sound at ${caps.volume}%`,
  ].filter(Boolean);

  return (
    <details className="room-device-details">
      <summary>Reader, sticker and cues</summary>
      <dl>
        <dt>{reader.name}</dt>
        <dd>{roles[reader.role]}</dd>
        <dt>Capabilities</dt>
        <dd>{features.join(" · ") || "None"}</dd>
        {!reader.card && (reader.pairing === "complete" || reader.pairing === "cancelled") && (
          <>
            <dt>Last pairing</dt>
            <dd>{reader.pairing === "complete" ? "Verified" : "Cancelled"}</dd>
          </>
        )}
        {card && (
          <>
            <dt>{card.label}</dt>
            <dd>Sticker {card.sticker} · Binding {card.binding}</dd>
            <dt>Saved design</dt>
            <dd>
              {card.design
                ? `${card.design.title} · Revision ${card.design.revision} · ${card.design.printed ? "Printed" : "Not printed"}`
                : "No linked design"}
            </dd>
          </>
        )}
      </dl>
      <h3>Recent cues</h3>
      {history.length === 0 ? <p>No cues observed.</p> : (
        <ol aria-label="Recent cues">
          {history.slice(-10).map((cue, index) => (
            <li key={index}>
              <StatusLabel tone={cue.outcome === "failed" ? "error" : cue.outcome === "delivered" ? "ready" : "neutral"}>
                {duration(cue.atMs)} · {cues[cue.kind]} · {cue.outcome}
              </StatusLabel>
            </li>
          ))}
        </ol>
      )}
    </details>
  );
}
