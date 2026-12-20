// The glyph library tool: a window of its own (tauri.glyphs.conf.json) with the same
// shell and core as ReGlyph, for reading old scans into the glyph library on any
// computer (ADR 0019, docs/glyph-library.md).
import { createRoot } from "react-dom/client";
import { GlyphsApp } from "./GlyphsApp";
import "../styles.css";

createRoot(document.getElementById("root")!).render(<GlyphsApp />);
