# ADR 0020: Fonts made from the glyph library

[繁體中文](../../adr/0020-personal-fonts.md)

Date: 2026-12-21 · Status: accepted

## Context

The glyph library (ADR 0019) keeps the sure letters of scanned pages, grouped by style, and Copy the page's own letters fills in missing characters from it. But it can only paste pixels: when text is added to a native PDF, or drawn with a font on a scan, font matching can only choose the closest system font. Once a style (one fax machine's or typewriter's letters, say) has enough digits, letters and punctuation, they can be made into a real font file that font matching can choose too. This is B2 of `docs/personal-data-plan.md`.

## Decision

1. **Scope**: digits, Latin letters and common punctuation (`render/glyph_font.FONT_CHARS`, 89 characters). Han would only have the characters seen so far, so it is left out. A style needs at least 16 of these characters to become a font.
2. **Each character's shape** (`median_shape`):
   - Samples unlike the rest are left out first: an aspect ratio 25% away from the surest sample's, or a shape similarity below 0.8 (the library's `SHAPE_MIN`), which is mostly a bad cut.
   - The rest are scaled to one size by their measure (the ink height of the line's digits and capitals); a pixel is ink when it is more than half ink. Their per-pixel median is blurred a little and thresholded. Several samples take out specks and the scan's jagged edges.
3. **Outlines** (`outlines`, `glyph_outline`): OpenCV finds the outer contours and holes, simplified with `approxPolyDP`. Corners (a turn of more than 50°) are on-curve points and the other points are quadratic control points, so straight lines stay straight and curves stay round. Outer contours run clockwise and holes counter-clockwise (TrueType's direction).
4. **Metrics**: capitals are 700 high (1000 to the em). Each character is scaled by its own measure, and its bottom sits at the median of its samples' distance from the baseline. Monospaced styles (typewriters, faxes) get one advance for all, with the character centred; but a proportional face whose pitch was measured only on its evenly spaced digits (tabular figures) would have W and M overflow it, so it gets proportional advances. Their side bearings follow the stroke width.
5. **File**: fontTools' `FontBuilder` (MIT, already a dependency) writes TrueType. The family is "ReGlyph Personal <group id>", described as a font made from your own scanned pages, for your own use. It is kept at `fonts/personal/ReGlyphPersonal-<group id>.ttf` in the ReGlyph folder, written to a temporary file first and renamed.
6. **Font matching**: the core's font index reads `fonts/personal/` as one more font folder. The index is rebuilt after a font is made or deleted, and font matching then treats it like any other font.
7. **UI**: the glyph library tool and the Glyph library section of ReGlyph's Plugins panel have Font files: each style with its counts of digits, capitals and lower-case letters; Make a font when there are enough, Make again and Delete font (asked first) once made, and how many more characters are needed when there are not. A font whose style has left the library is listed too, so it can be deleted.
8. **RPC**: `glyphs.fonts`, `glyphs.make_font`, `glyphs.delete_font` (only files in `fonts/personal/` whose names start with `ReGlyphPersonal-`).

## Not chosen

- **Tracing every sample and averaging the outlines**: samples have different numbers of points, which cannot be matched up. Tracing the median image once is steadier.
- **Straight lines only**: round letters (0, O, S) are visibly stepped when enlarged.
- **The line box as the character's size**: as in the glyph library, Han makes the box of a mixed line taller; the ink height of the line's digits and capitals is used.
- **A plugin of its own**: making a font needs only the glyph library and fontTools, both already in the core, so nothing needs downloading.

## Consequences

- The font stays on this computer. If the print was a commercial typeface, the font still has its shapes, so the UI says it is for your own use and not to be shared; ReGlyph never puts it in a release or uploads it.
- When font matching chooses a personal font, saving embeds the characters used in the PDF, as with any font.
- The font has only the characters collected; missing ones (no lower case, say) come from font matching's fallback font.
- The shapes are traced from thresholded images, so fine serifs and halftone edges come out smooth: fax and typewriter letters look cleaner than the original.
