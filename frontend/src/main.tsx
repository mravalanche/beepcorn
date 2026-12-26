// SPDX-License-Identifier: AGPL-3.0-only
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { ThemePicker, ThemeProvider } from "./theme";
import "./styles.css";

function App() {
  return (
    <main className="mx-auto flex min-h-dvh max-w-3xl flex-wrap content-start items-baseline justify-between gap-4 p-6">
      <h1 className="font-display text-4xl font-semibold">Beepcorn</h1>
      <ThemePicker />
    </main>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ThemeProvider>
      <App />
    </ThemeProvider>
  </StrictMode>,
);
