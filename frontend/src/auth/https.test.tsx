// SPDX-License-Identifier: AGPL-3.0-only
// @vitest-environment-options {"url":"http://beepcorn.test"}
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { AuthGate } from "./AuthGate";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

test("keeps credentials and authenticated content unavailable over plaintext HTTP", () => {
  const fetchMock = vi.fn<typeof fetch>();
  vi.stubGlobal("fetch", fetchMock);
  render(
    <AuthGate renderLocked={(content) => <main>{content}</main>}>
      <p>Card collection</p>
    </AuthGate>,
  );

  expect(screen.getByRole("heading", { name: "HTTPS is required" })).toBeTruthy();
  expect(screen.queryByLabelText("Password")).toBeNull();
  expect(screen.queryByText("Card collection")).toBeNull();
  expect(fetchMock).not.toHaveBeenCalled();
});
