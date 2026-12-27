# ADR 0009: Adding text where there is none

[繁體中文](../../adr/0009-add-text.md)

Date: 2026-12-17 · Status: accepted, stages A–C implemented (2026-12-17)

## Background

ReGlyph could only change text that is already there. A click on blank paper said "No text found here", so the blanks of a form could not be filled in. A user asked for it with a scanned form.

## Decision

1. Text is added by clicking a blank, or with the **Add text** button and a click anywhere.
2. In a blank that was found, the text starts at its left end and stands just above the line; elsewhere it is level with the row clicked, or stands at the point itself.
3. Font, size and colour start as those of the text beside it.
4. On a PDF it is always real text, also on a scan, whose picture is not changed. Image files (PNG, JPG) are not supported yet.
5. Added text can be clicked again to change, move or delete it, until the copy is saved, and later from a ReGlyph project.
6. Nothing is filled in by itself.
7. Signed documents get the usual warning. No text can be added on a seal (as in ADR 0004).

## How it works

- **A layer of its own** (`document/pdf/added_text.py`): the texts of a page are drawn last, from a separate content stream. Other edits name text by the place of its operator, so whatever reads or changes the page's own content does so with the layer taken off.
- The graphics state the page leaves behind is undone before the layer is drawn.
- The text stands upright as the page is seen, whatever its /Rotate.
- The OCR reads the page without the layer, so what was read stays valid.
- Edit records have `engine: "insert"`; project format 7, which older versions refuse.
- **Blanks** (`ocr/blanks.py`) are found from the page's image and the boxes of its text, without reading it: above a ruled line with a label beside it (shown), and between two texts of a row (used for lining up only). The edge of a photo on a PDF page, and lines within one, are not taken for ruled lines (2026-12-27); a photo in a scan cannot be told this way. A wrong guess costs little: text can be added anywhere.

## Not done

- A text box of fixed width in the UI (the core breaks lines at `width`); Shift+Enter starts a new line.
- ReGlyph's own search does not find added text before it is saved.
- A filled-in scan that was saved and opened again counts as a page with text of its own, so its scanned text is not boxed by itself. To go on filling it in, save a ReGlyph project.
- Stage D (image files) and ticking boxes.
