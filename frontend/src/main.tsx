// SPDX-License-Identifier: AGPL-3.0-only
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { ActivityPage } from "./activity/ActivityPage";
import { AuthGate } from "./auth/AuthGate";
import { ThemePicker, ThemeProvider } from "./theme";
import { AppShell, Page } from "./ui";
import "./styles.css";

const pageTitles: Record<string, string> = {
  "/": "Cards",
  "/library": "Library",
  "/print": "Print",
  "/activity": "Activity",
  "/settings": "Settings",
};

function App() {
  const path = window.location.pathname.replace(/\/$/, "") || "/";
  return (
    <AuthGate
      renderLocked={(content) => (
        <AppShell showNavigation={false} tools={<ThemePicker />}>{content}</AppShell>
      )}
    >
      {(accountControl) => (
        <AppShell activePath={path === "/sign-in" ? "/" : path} tools={<><ThemePicker />{accountControl}</>}>
          {path === "/activity" ? (
            <ActivityPage />
          ) : (
            <Page title={pageTitles[path] ?? (path === "/sign-in" ? "Cards" : "Page not found")}>{null}</Page>
          )}
        </AppShell>
      )}
    </AuthGate>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ThemeProvider>
      <App />
    </ThemeProvider>
  </StrictMode>,
);
