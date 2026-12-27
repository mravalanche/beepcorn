// SPDX-License-Identifier: AGPL-3.0-only
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, test } from "vitest";
import { ReferenceCollection } from ".";

afterEach(cleanup);

test("shows six labelled samples with independent pairing and print labels", () => {
  render(<ReferenceCollection />);
  expect(screen.getByRole("heading", { name: "Reference collection" })).toBeTruthy();
  expect(within(screen.getByRole("list")).getAllByRole("listitem")).toHaveLength(6);
  expect(screen.getByRole("heading", { name: "Lantern Crossing: The Long Way Through the Valley" })).toBeTruthy();
  const card = screen.getByRole("heading", { name: "Greenhouse Orbit" }).closest("article")!;
  expect(within(card).getByText("Needs pairing")).toBeTruthy();
  expect(within(card).getByText("Printed")).toBeTruthy();
});

test("searches without case or surrounding whitespace and clears back to the full list", () => {
  render(<ReferenceCollection />);
  const search = screen.getByRole("searchbox", { name: "Search cards" });
  fireEvent.change(search, { target: { value: "  MIDNIGHT  " } });
  expect(screen.getByRole("status").textContent).toBe("1 card");
  expect(screen.getByRole("heading", { name: "Midnight Express" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
  expect(screen.getByRole("status").textContent).toBe("6 cards");
  expect(document.activeElement).toBe(search);
});

test("intersects genre, pairing and print filters and labels an empty result", () => {
  render(<ReferenceCollection />);
  fireEvent.change(screen.getByRole("combobox", { name: "Genre" }), { target: { value: "Science fiction" } });
  fireEvent.change(screen.getByRole("combobox", { name: "Pairing" }), { target: { value: "unpaired" } });
  fireEvent.change(screen.getByRole("combobox", { name: "Print status" }), { target: { value: "printed" } });
  expect(screen.getByRole("status").textContent).toBe("1 card");
  expect(screen.getByRole("heading", { name: "Greenhouse Orbit" })).toBeTruthy();
  fireEvent.change(screen.getByRole("combobox", { name: "Pairing" }), { target: { value: "paired" } });
  expect(screen.getByRole("status").textContent).toBe("No cards match these filters.");
  expect(screen.queryByRole("list")).toBeNull();
});
