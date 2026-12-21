# ADR 0012: Rebuilding a scanned page as PDF text (an option)

[繁體中文](../../adr/0012-rebuild-page-as-text.md)

Date: 2026-12-18 · Status: accepted

## Context

On faxes and typewritten scans no installed font matches the letters, so a few changed characters always show (ADR 0011's Copy the page's own letters and Copy part already reuse the page's letters where they can). The project owner asked for another way: let the user choose to rebuild the whole page, every line in one font, so that changed text matches the rest; the user fixes what OCR read wrong.

## Decision

1. **An option, not a default**: Rebuild page in the toolbar says what it does and asks first; in a document of several pages the user chooses all pages (one font throughout) or only the page in view. A rebuild is first a preview: the page shows the result, Apply keeps it, Cancel puts the page back, and Show original compares the two; until then nothing else can be edited or saved. Once applied, each page is one edit, undone at once. Lines that are already PDF text are not rebuilt, and a page that is all text is skipped. ADR 0002 (image edits change only what changes) stands; a rebuild is an exception the user chooses.
2. **Rebuilt as PDF text**: the page is read (OCR), the lines read are erased from the picture (with the repair Delete this line uses), rules, logos, signatures and seals that are not text lines stay in the picture, and every line gets an added text at its place. It is then ordinary PDF text: changed with a click, found and copied.
3. **The nearest font**: lines with a fixed pitch (typewriters, faxes) get an installed monospaced font (Courier New, Courier, the bundled Courier Prime, Liberation Mono, ...), sized from the pitch so that columns stay aligned; other lines get the font the app picks for their text, sized from their height.
   **Matched since 2026-12-19**: each line gets the font matcher's most similar font, as an image edit does (the project owner's choice); typewritten lines are compared among monospaced faces, so that their columns stay. A slow computer (ADR 0011) matches only the longest line and gives its font to the page. When nothing can be told, the font is chosen as before. The cost: about 0.5 s a line, about a minute for a faxed page of 110 lines on an M1; on blurred scans such as faxes the scores are low and the lines' first choices often differ, so a page may show many fonts and weights.
   **The user can choose too**: click any rebuilt line, pick a font under Font, tick "Use this font for all text on the page" and apply: the page's added and rebuilt text takes it (a line it lacks letters for keeps its own), undone at once.
4. **Only lines of the body's size**: lines much taller or smaller than the page's median (headings, letters of a logo, small print) stay in the picture rather than turning into monospaced text.
5. **The user fixes misreadings**: no line-by-line review first; after the rebuild it is text to change.

## Consequences

- A rebuilt page looks like clean computer type, no longer like a fax; that is what the option is for.
- Misread characters become typos the user has to find; the message says so.
- The page's own hidden text layer (a searchable scan) is kept for now, so a search may find a line twice.
