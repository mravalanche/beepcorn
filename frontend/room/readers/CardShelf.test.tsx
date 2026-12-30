// SPDX-License-Identifier: AGPL-3.0-only
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { CardShelf } from "./CardShelf";
import { cards, desk, hall, held, mismatch, phone, writing } from "./examples";
import type { Reader } from "./model";

afterEach(cleanup);

function shelf(first: Reader = desk, disabled = false) {
  const onCommand = vi.fn();
  const onSelection = vi.fn();
  render(
    <CardShelf
      cards={cards} readers={[first, hall]} disabled={disabled}
      onCommand={onCommand} onSelection={onSelection}
    />,
  );
  return { onCommand, onSelection };
}

function button(name: string) {
  return screen.getByRole<HTMLButtonElement>("button", { name });
}

test("native keyboard buttons and phone selectors issue equivalent presents", () => {
  const { onCommand, onSelection } = shelf();
  fireEvent.click(button("Select The Lantern Trail"));
  fireEvent.click(button("Select Hall reader"));
  expect(onSelection).toHaveBeenLastCalledWith(hall, cards[1]);
  expect(button("Select Hall reader").getAttribute("aria-pressed")).toBe("true");
  expect(screen.getByText("Hall · Sam · Lounge · Empty")).toBeTruthy();
  expect(onCommand).not.toHaveBeenCalled();
  fireEvent.click(button("Present"));
  expect(onCommand).toHaveBeenCalledWith("hall", { op: "present", card: "series" });
  expect(screen.queryByRole("button", { name: "Lift" })).toBeNull();
  fireEvent.change(screen.getByLabelText("Physical card"), { target: { value: "blank" } });
  fireEvent.change(screen.getByLabelText("Reader"), { target: { value: "desk" } });
  fireEvent.click(button("Present"));
  expect(onCommand).toHaveBeenLastCalledWith("desk", { op: "present", card: "blank" });
});

test("occupied slots distinguish repeat, rescan, and lift and block moving a held prop", () => {
  const { onCommand } = shelf(held);
  expect(button("Select The Lantern Trail").getAttribute("aria-pressed")).toBe("true");
  fireEvent.click(button("Report again"));
  fireEvent.click(button("Lift and rescan"));
  fireEvent.click(button("Lift"));
  expect(onCommand.mock.calls).toEqual([
    ["desk", { op: "report" }], ["desk", { op: "rescan" }], ["desk", { op: "lift" }],
  ]);
  fireEvent.click(button("Select Hall reader"));
  expect(button("Present").disabled).toBe(true);
  expect(screen.getByText(/Lift from Desk first/)).toBeTruthy();
  fireEvent.click(button("Select The Lantern Trail"));
  expect(button("Select Desk reader").getAttribute("aria-pressed")).toBe("true");
});

test("only an internal drag to an empty slot can move a card", () => {
  const { onCommand } = shelf(held);
  const entry = button("Select Blank sticker").closest("li")!;
  const dataTransfer = { setData: vi.fn(), getData: vi.fn(() => "blank") };
  fireEvent.drop(button("Select Hall reader"), { dataTransfer });
  fireEvent.dragStart(entry, { dataTransfer });
  fireEvent.drop(button("Select Desk reader"), { dataTransfer });
  expect(onCommand).not.toHaveBeenCalled();
  fireEvent.dragStart(entry, { dataTransfer });
  fireEvent.dragOver(button("Select Hall reader"), { dataTransfer });
  fireEvent.drop(button("Select Hall reader"), { dataTransfer });
  expect(onCommand.mock.calls).toEqual([["hall", { op: "present", card: "blank" }]]);
});

test("phone write targets only the lifted prop associated with the phone step", () => {
  const { onCommand } = shelf({ ...phone, pairing: "phone", phoneCard: "blank" });
  expect(button("Copy phone write").disabled).toBe(true);
  fireEvent.change(screen.getByLabelText("Physical card"), { target: { value: "blank" } });
  fireEvent.click(button("Copy phone write"));
  expect(onCommand.mock.calls).toEqual([["phone", { op: "phone", card: "blank" }]]);
  expect(screen.queryByText(/https:/)).toBeNull();
});

test("missing lift detection permits a physical lift and blocks untrustworthy repeat reports", () => {
  const { onCommand } = shelf({ ...held, capabilities: { ...held.capabilities, removal: false } });
  expect(button("Report again").disabled).toBe(true);
  expect(button("Lift and rescan").disabled).toBe(true);
  fireEvent.click(button("Lift"));
  expect(onCommand.mock.calls).toEqual([["desk", { op: "lift" }]]);
  expect(screen.getByText(/Reliable scans/)).toBeTruthy();
});

test("offline room blocks all physical effects but keeps observed cues and evidence inspectable", () => {
  const { onCommand } = shelf({ ...held, cues: [
    ...held.cues, { kind: "confirm", outcome: "muted", atMs: 3000 },
    { kind: "failure", outcome: "failed", atMs: 4000 },
  ] }, true);
  expect(button("Lift").disabled).toBe(true);
  fireEvent.click(screen.getByText("Reader, sticker and cues"));
  expect(screen.getByText("Sticker written · Binding verified")).toBeTruthy();
  expect(screen.getByText(/Revision 1 · Not printed/)).toBeTruthy();
  const history = within(screen.getByRole("list", { name: "Recent cues" }));
  expect(history.getByText(/Read acknowledged · delivered/)).toBeTruthy();
  expect(history.getByText(/Playback verified · delivered/)).toBeTruthy();
  expect(history.getByText(/Confirm switch · muted/)).toBeTruthy();
  expect(history.getByText(/Failure · failed/)).toBeTruthy();
  expect(onCommand).not.toHaveBeenCalled();
});

test.each([
  [writing, /Waiting for readback/],
  [mismatch, /Retry card in Beepcorn/],
  [{ ...held, pairing: "confirm" }, /Review replacement in Beepcorn/],
  [{ ...held, pairing: "complete" }, /Pairing verified/],
] as const)("shows pairing evidence without providing household actions", (reader, message) => {
  shelf(reader);
  expect(screen.getByText(message)).toBeTruthy();
  expect(screen.queryByRole("button", { name: /confirm|replace|cancel|retry/i })).toBeNull();
});

test("empty fixtures do not invent actors or actions", () => {
  render(<CardShelf cards={[]} readers={[]} onCommand={vi.fn()} />);
  expect(screen.getByText("No physical cards available.")).toBeTruthy();
  expect(screen.getByText("No readers available.")).toBeTruthy();
  expect(screen.queryByRole("button")).toBeNull();
});

test("verification keeps the prop in place and never asks for a premature lift", () => {
  shelf(writing);
  expect(screen.getByText(/Keep the card in place/)).toBeTruthy();
  expect(screen.queryByText(/Waiting for a lift/)).toBeNull();
});

test("phone capabilities do not override the saved role", () => {
  shelf({ ...phone, role: "playback", pairing: "phone", phoneCard: "blank" });
  expect(screen.queryByRole("button", { name: "Copy phone write" })).toBeNull();
  expect(screen.getByText(/Phone verification unavailable/)).toBeTruthy();
  expect(screen.getByText(/Incomplete configuration/)).toBeTruthy();
});

test("conflicting and unassigned reader mappings stay explicit", () => {
  const { rerender } = render(
    <CardShelf cards={cards} readers={[{ ...desk, conflict: true }]} onCommand={vi.fn()} />,
  );
  expect(screen.getByText(/Conflicting configuration/)).toBeTruthy();
  rerender(<CardShelf cards={cards} readers={[{ ...desk, role: "unassigned" }]} onCommand={vi.fn()} />);
  expect(screen.getByText("Desk · Unassigned · Empty")).toBeTruthy();
});

test.each(["complete", "cancelled"] as const)("keeps the %s result in details after lifting", pairing => {
  shelf({ ...desk, card: null, pairing });
  expect(screen.queryByText(/Lift any remaining card|Waiting for a lift|Last session/)).toBeNull();
  const summary = screen.getByText("Reader, sticker and cues");
  fireEvent.click(summary);
  const details = within(summary.closest("details")!);
  expect(details.getByText("Last pairing")).toBeTruthy();
  expect(details.getByText(pairing === "complete" ? "Verified" : "Cancelled")).toBeTruthy();
});

test("phone verification after lift explains the next action without asking for another lift", () => {
  shelf({ ...phone, card: null, pairing: "phone", phoneCard: "blank" });
  expect(screen.getByText(/Copy the phone write here/)).toBeTruthy();
  expect(screen.queryByText(/Lift the card/)).toBeNull();
});

test("keeps physical sticker names stable after programming", () => {
  const programmed = cards.map(card => card.alias === "blank" ? { ...cards[0], alias: card.alias } : card);
  render(<CardShelf cards={programmed} readers={[desk]} onCommand={vi.fn()} />);
  const picker = screen.getByLabelText("Physical card");
  expect(within(picker).getByText("Sticker 1").getAttribute("value")).toBe("blank");
  expect(within(picker).getByText("Sticker 2").getAttribute("value")).toBe("spare");
  expect(within(picker).queryByText("Blank")).toBeNull();
});
