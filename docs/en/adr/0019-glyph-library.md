# ADR 0019: Glyph library

[繁體中文](../../adr/0019-glyph-library.md)

Date: 2026-12-20 · Status: accepted

## Context

Copying letters one by one ("copy the page's letters", `render/glyph_copy.py`) replaces each changed character with the pixels of the same character elsewhere on the page, so small print on a fax or a typewritten page looks as it did. When the new text has a character the page lacks (a fax with no 7 anywhere), the user must frame one or draw with a font. Other pages printed by the same fax machine usually have it, and each page ReGlyph reads holds many sure readings. This is B1 of `docs/personal-data-plan.md`.

## Decision

1. **Off by default**, turned on under Glyph library in the Plugins panel. The message for a missing character says the library can be turned on. It is `glyphs/` in ReGlyph's data folder, on this computer only.
2. **Collecting** (`render/glyph_library.py`): when a scanned page or picture has been read, its letters are collected on a background thread of their own (not the RPC thread, not the OCR queue).
   - Only the pixels of the **file as opened** are used. Results of an edited page are not collected, so ReGlyph never collects letters it pasted itself.
   - Only scanned pages and image files are collected, not native PDF pages or their pictures.
   - A letter is kept when OCR's certainty is ≥ 0.95, there is one character per box, the line is horizontal and at least 12 px tall, and the ink stands out from the paper. Light print on a dark ground is not collected.
   - Letters are cut as letters lent by other lines of a page are (`raster_edit.donor_glyphs`). Letters joined to a neighbour are dropped, and so are digits or capitals whose ink is more than 25% taller or shorter than the line's other digits and capitals (most likely cut together with something else).
   - A line must lend at least 3 letters. Each page is collected once, keyed by the document's content hash and the page; the app and the batch tool use the same key.
3. **Storage**: each letter is a grayscale alpha PNG (0 paper, 255 the line's darkest ink), with its measure:
   - Digits, Latin letters and punctuation are measured against the **line's digits and capitals**: their ink height and baseline (`ref` "A").
   - Han characters are measured against the line's Han characters (`ref` "H").
   - Kept with each are its ink height, the reference height and how far its ink's bottom is from the baseline, in reference heights. The line's box is not used: Han characters make it taller in mixed lines.
4. **Groups (styles)**: each line is measured for height, stroke width and softness (the share of half-tone ink at the edges). Pitch is measured only for monospaced lines (typewriters, faxes): in proportional print it depends on the letters. A line joins a group when:
   - the **letters or digits both have look alike**: correlation at the same height, median ≥ 0.8;
   - its letters are as big (within 10%), its strokes within 15% (0.75 px for small print), its softness within 0.15, and for monospaced lines its pitch within 15%;
   - or, failing that, another line of the same page joined a group of a close style; otherwise the line starts a new group.
   - A group keeps at most 5 samples of a character, the surest, and the library at most 100 MB in all; past that, the group used longest ago is removed.
5. **Use**: `glyph_copy.plan` looks in the line, the user's picks and the page's other lines, and only then in the library. The server asks the library only once every line of the page has been looked at.
   - A group is used only when the line's letters look like its own and its size and style are close. They must **share at least one letter or digit**; otherwise nothing tells whether it is the same typeface, and the group is not used.
   - The group that has the most of the missing characters comes first, so the new letters agree with each other.
   - A letter is scaled to the ink height of the line's letters of its kind, its ink's bottom goes on their baseline, and it is laid on in the line's ink colour (darker wins).
6. **Edits carry their letters**: the pasted letter, already scaled, goes into the edit as a PNG with its place and ink (`paste[].png`, `to`, `ink`). A replay needs no library and gives the same pixels every time; deleting the library or moving to another computer does not change edited documents. The preview's `library` lists the characters taken from the library, and the UI shows "7 from the glyph library".
7. **Batch tool** (`tools/glyph-library/`): reads every scanned PDF page and picture in a folder into this computer's library, or into a folder `--library` names. `--merge`, and "Merge a library from another computer…" in the panel, take in a library built on another computer. Double-click on Windows and macOS; ReGlyph's own Python runs it.
8. **RPC**: `glyphs.info`, `glyphs.set`, `glyphs.clear` (the setting stays), `glyphs.merge`.

## Not chosen

- **Scaling by the line's box**: in mixed Han and Latin lines the box is taller, and the new digits came out too big and too high on the faxes tried.
- **Grouping by height, stroke width and pitch alone**: a serif and a sans typeface of the same size and weight fell into one group, and a sans 2 went into a serif line. Shared letters are compared by shape instead.
- **Using the library when nothing is shared**: the typeface cannot be confirmed; asking the user to frame a letter is better.
- **Edits naming library samples**: deleting the library, moving to another computer or replacing a sample would change the replay.
- **On by default**: glyphs are document content, kept only when the user agrees.
- **Collecting from native PDF pages**: their letters are a font's, and native pages are edited with fonts anyway.

## Consequences

- The library, and libraries merged into it, stay on the user's computer: never uploaded, never in the repository or a release.
- Edits carry small glyph pictures from other documents (about 1 KB per letter), kept in project and recovery files; they appear nowhere else but the exported PDF.
- A proportional line that shares no letter with a group, on another page, does not use the library.
- Collecting from old documents can be done in the app too: the Plugins panel keeps a list of folders (in the library's `settings.json`, which the batch tool's `--saved` reads), finds the files and collects. Finding and collecting (`find_documents`, `collect_documents`) are shared by the app and the batch tool; in the app each page goes last in the OCR queue (`BACKGROUND`), so a line the user clicks is always read first and collecting can be left running. It can be stopped; what was kept stays.
- The library also has a tool of its own, "ReGlyph Glyph Library" (a macOS DMG and a portable Windows zip), which carries the core and the recognition models, so letters can be collected on another computer without installing ReGlyph; it is about as large as ReGlyph (the user chose a self-contained tool over a small shell borrowing an installed ReGlyph's core). It is the same shell program and core as ReGlyph with another configuration and window (`tauri.glyphs.conf.json`, `ui/glyphs.html`), so the two cannot drift apart; on one computer both use the same library folder. The command-line batch tool `tools/glyph-library/` stays.
- On tightly spaced or mixed Han and Latin lines, copying letters one by one can place its cells wrongly and cut into a neighbour. That limitation is the copying's own: it shows with the page's own letters too, not only with the library's.
