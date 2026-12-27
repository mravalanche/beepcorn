// SPDX-License-Identifier: AGPL-3.0-only
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { ThemePicker, ThemeProvider } from "./theme";
import { AppShell, Page } from "./ui";
import "./styles.css";

const pageTitles: Record<string, string> = {
  "/": "Cards",
  "/library": "Library",
  "/print": "Print",
  "/activity": "Activity",
  "/settings": "Settings",
  "/sign-in": "Sign in",
};

function App() {
  const path = window.location.pathname.replace(/\/$/, "") || "/";
  return (
    <AppShell activePath={path} showNavigation={path !== "/sign-in"} tools={<ThemePicker />}>
      <Page title={pageTitles[path] ?? "Page not found"}>{null}</Page>
    </AppShell>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ThemeProvider>
      <App />
    </ThemeProvider>
  </StrictMode>,
);
