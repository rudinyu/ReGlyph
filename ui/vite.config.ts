import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Tauri expects a fixed dev port and must see Rust errors in the terminal.
export default defineConfig({
  plugins: [react()],
  clearScreen: false,
  server: { port: 1420, strictPort: true },
  // two windows: the editor (index.html) and the glyph library tool (glyphs.html, tauri.glyphs.conf.json)
  build: { target: "safari16", outDir: "dist", rollupOptions: { input: { main: "index.html", glyphs: "glyphs.html" } } },
});
