// SPDX-License-Identifier: AGPL-3.0-only
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  root: "room",
  base: "/room/",
  publicDir: false,
  plugins: [react(), tailwindcss()],
  build: { outDir: "../dist-room", emptyOutDir: true },
});
