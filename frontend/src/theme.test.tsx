// SPDX-License-Identifier: AGPL-3.0-only
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import design from "../../design/tokens.json";
import { ThemePicker, ThemeProvider } from "./theme";

let dark: boolean;
let media: EventTarget;

function simulateSystemTheme(value: boolean) {
  act(() => {
    dark = value;
    media.dispatchEvent(new Event("change"));
  });
}

function showThemePicker() {
  return render(<ThemeProvider><ThemePicker /></ThemeProvider>);
}

beforeEach(() => {
  dark = true;
  media = new EventTarget();
  vi.stubGlobal("matchMedia", () => ({
    get matches() { return dark; },
    addEventListener: media.addEventListener.bind(media),
    removeEventListener: media.removeEventListener.bind(media),
  }));
});

afterEach(() => {
  cleanup();
  window.localStorage.clear();
  vi.unstubAllGlobals();
});

test("follows the system and maps both palettes to semantic CSS variables", () => {
  showThemePicker();
  const root = document.documentElement;
  expect(root.dataset.theme).toBe("dark");
  expect(root.style.getPropertyValue("--ui-canvas")).toBe(design.dark.canvas);
  expect(root.style.getPropertyValue("--ui-text")).toBe(design.palette.cream);

  simulateSystemTheme(false);
  expect(root.dataset.theme).toBe("light");
  expect(root.style.getPropertyValue("--ui-canvas")).toBe(design.palette.cream);
  expect(root.style.getPropertyValue("--ui-space-4")).toBe("1rem");
});

test("keeps an explicit override across remounts and returns to system", () => {
  const first = showThemePicker();
  fireEvent.change(screen.getByRole("combobox", { name: "Theme" }), { target: { value: "light" } });
  expect(document.documentElement.dataset.theme).toBe("light");
  first.unmount();

  showThemePicker();
  const picker = screen.getByRole<HTMLSelectElement>("combobox", { name: "Theme" });
  expect(picker.value).toBe("light");
  expect(document.documentElement.dataset.theme).toBe("light");
  fireEvent.change(picker, { target: { value: "system" } });
  expect(document.documentElement.dataset.theme).toBe("dark");
  expect(window.localStorage.getItem("beepcorn.theme")).toBeNull();
});

test("ignores an invalid saved preference", () => {
  window.localStorage.setItem("beepcorn.theme", "invalid");
  showThemePicker();
  expect(screen.getByRole<HTMLSelectElement>("combobox", { name: "Theme" }).value).toBe("system");
});

test("browser chrome follows the selected surface even when the OS differs", () => {
  const meta = document.createElement("meta");
  meta.name = "theme-color";
  meta.media = "(prefers-color-scheme: dark)";
  document.head.append(meta);
  try {
    showThemePicker();
    expect(meta.content).toBe(design.palette.plum);
    fireEvent.change(screen.getByLabelText("Theme"), { target: { value: "light" } });
    expect(meta.content).toBe(design.light.surface);
    fireEvent.change(screen.getByLabelText("Theme"), { target: { value: "system" } });
    expect(meta.content).toBe(design.palette.plum);
  } finally {
    meta.remove();
  }
});
