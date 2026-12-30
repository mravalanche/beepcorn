// SPDX-License-Identifier: AGPL-3.0-only
import {
  createContext,
  useContext,
  useLayoutEffect,
  useState,
  useSyncExternalStore,
  type ReactNode,
} from "react";
import design from "../../design/tokens.json";

export type Theme = "light" | "dark";
export type ThemePreference = Theme | "system";

const mediaQuery = "(prefers-color-scheme: dark)";
const storageKey = "beepcorn.theme";
const context = createContext<{
  preference: ThemePreference;
  setPreference: (value: ThemePreference) => void;
} | null>(null);

function storedPreference(): ThemePreference {
  try {
    const value = window.localStorage.getItem(storageKey);
    if (value === "light" || value === "dark") return value;
  } catch {
    // Storage is optional when the browser blocks persistence.
  }
  return "system";
}

function systemTheme(): Theme {
  return window.matchMedia(mediaQuery).matches ? "dark" : "light";
}

function subscribeToSystemTheme(listener: () => void) {
  const media = window.matchMedia(mediaQuery);
  media.addEventListener("change", listener);
  return () => media.removeEventListener("change", listener);
}

function applyTheme(root: HTMLElement, theme: Theme) {
  root.dataset.theme = theme;
  root.style.colorScheme = theme;
  for (const [name, value] of Object.entries({ ...design.shared, ...design[theme] })) {
    const token = name.replace(/[A-Z]/g, (letter) => `-${letter.toLowerCase()}`);
    root.style.setProperty(`--ui-${token}`, design.palette[value as keyof typeof design.palette] ?? value);
  }
  // Both media queries must honour an explicit preference over the OS theme.
  for (const meta of document.querySelectorAll<HTMLMetaElement>('meta[name="theme-color"]')) {
    meta.content = root.style.getPropertyValue("--ui-surface");
  }
}

function applyDimensions(root: HTMLElement) {
  design.spacePx.forEach((px, index) => root.style.setProperty(`--ui-space-${index}`, `${px / 16}rem`));
  for (const [name, px] of Object.entries(design.radiusPx)) {
    root.style.setProperty(`--ui-radius-${name}`, `${px / 16}rem`);
  }
  for (const [name, px] of Object.entries(design.typePx)) {
    root.style.setProperty(`--ui-type-${name}`, `${px / 16}rem`);
  }
  for (const [name, ms] of Object.entries(design.motionMs)) {
    root.style.setProperty(`--ui-motion-${name}`, `${ms}ms`);
  }
}

export function ThemeProvider({
  children,
  initialPreference,
}: {
  children: ReactNode;
  initialPreference?: ThemePreference;
}) {
  const [preference, updatePreference] = useState(() => initialPreference ?? storedPreference());
  const system = useSyncExternalStore(subscribeToSystemTheme, systemTheme);
  const resolved = preference === "system" ? system : preference;

  useLayoutEffect(() => applyDimensions(document.documentElement), []);
  useLayoutEffect(() => applyTheme(document.documentElement, resolved), [resolved]);

  function setPreference(value: ThemePreference) {
    updatePreference(value);
    if (initialPreference !== undefined) return;
    try {
      if (value === "system") window.localStorage.removeItem(storageKey);
      else window.localStorage.setItem(storageKey, value);
    } catch {
      // The override still applies for this session.
    }
  }

  return <context.Provider value={{ preference, setPreference }}>{children}</context.Provider>;
}

export function ThemePicker() {
  const theme = useContext(context);
  if (!theme) throw new Error("ThemePicker requires a ThemeProvider.");
  return (
    <label className="theme-picker">
      Theme
      <select
        value={theme.preference}
        onChange={(event) => theme.setPreference(event.target.value as ThemePreference)}
      >
        <option value="system">System</option>
        <option value="light">Light</option>
        <option value="dark">Dark</option>
      </select>
    </label>
  );
}
