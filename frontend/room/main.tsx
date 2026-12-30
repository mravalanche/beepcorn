// SPDX-License-Identifier: AGPL-3.0-only
import { createRoot } from "react-dom/client";
import "../src/styles.css";
import { ThemeProvider } from "../src/theme";
import { RoomApp } from "./RoomApp";

createRoot(document.getElementById("root")!).render(
  <ThemeProvider>
    <RoomApp />
  </ThemeProvider>,
);
