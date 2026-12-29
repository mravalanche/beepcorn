// SPDX-License-Identifier: AGPL-3.0-only
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { ActivityPage } from "./activity/ActivityPage";
import { AuthGate } from "./auth/AuthGate";
import { CardsPage } from "./collection/CardsPage";
import { LibraryPage } from "./collection/LibraryPage";
import { CardDesignPage } from "./design/CardDesignPage";
import { PairingPage } from "./pairing/PairingPage";
import { PrintPage } from "./print/PrintPage";
import { SettingsPage } from "./settings";
import { ThemePicker, ThemeProvider } from "./theme";
import { AppShell, Page } from "./ui";
import "./styles.css";

function currentPage(path: string) {
  const cardDesign = /^\/cards\/([1-9][0-9]*)\/design$/.exec(path);
  if (cardDesign) return <CardDesignPage key={cardDesign[1]} cardId={cardDesign[1]} />;
  if (path === "/" || path === "/cards") return <CardsPage />;
  if (path === "/library") return <LibraryPage />;
  if (path === "/pair") return <PairingPage />;
  if (path === "/print") return <PrintPage />;
  if (path === "/activity") return <ActivityPage />;
  if (path === "/settings") return <SettingsPage />;
  return <Page title="Page not found">{null}</Page>;
}

function App() {
  const requestedPath = window.location.pathname.replace(/\/$/, "") || "/";
  const path = requestedPath === "/sign-in" ? "/" : requestedPath;
  return (
    <AuthGate
      renderLocked={(content) => (
        <AppShell showNavigation={false} tools={<ThemePicker />}>{content}</AppShell>
      )}
    >
      {(accountControl) => (
        <AppShell activePath={path} tools={<><ThemePicker />{accountControl}</>}>
          {currentPage(path)}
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
