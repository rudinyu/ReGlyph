# ADR 0002: Image edits touch only the characters that change; textured backgrounds are repaired by copying; text under stamps is not edited

[繁體中文](../../adr/0002-image-edits-change-only-what-changes.md)

Date: 2026-12-03 · Status: accepted

## Context

The MVP scope in section 12 is "replace a whole line; repair only plain or gradient backgrounds; textured backgrounds wait for version 2" (decided in section 18). Phase 10 added an end-to-end evaluation of image edits (change one number or word in every scan sample and compare with the ideal result under the same degradation), which showed:

- When a whole line is redrawn, OCR misreadings elsewhere in the line (for example a dropped "、") are written into the image, and unchanged characters move because of fitting error. At 300 dpi only 43% of edits were similar to the ideal result (SSIM ≥ 0.9), and pixels outside the edited line still changed.
- When the original font is not installed (normal for real documents, for example Microsoft JhengHei exported from Word), the fitted spacing and position are unreliable and the replacement digits cut into neighbouring characters.
- The project owner tested with real quotations and asked that edits leave no visible trace, that operation be simple, and that common paper textures also be repairable.

## Decision

1. **Touch only the characters that change.** The common beginning and end of the old and new text keep their original pixels. Edits with the same character count (numbers) replace character by character at the old positions; position, baseline, colour and blur are measured from the old character itself, while size and width are calibrated on characters of the same class in the line. The fitted layout position is used only when the fit agrees with the old characters. Character positions come from the ink (split at gaps), not from OCR's CTC character boxes. Earlier edit records (without `span`) are still replayed as whole-line replacements.
2. **New characters look like ink printed on the paper**: blended with multiply, with the grain of the image (measured on the paper beside the line, according to the image blur) and edges as soft as the line's own strokes, all automatically. (Changed 2026-12-23: grain used to be measured in the old strokes, but blurred strokes are nearly all edge, which passed for coarse grain and left new characters speckled; and the softness of Han characters was limited, so in blurred scans new ones were darker and sharper than those beside them. The softness and the ink are now found by drawing the old text in the same font until its edges are as steep as the print's; a character borrowed from elsewhere on the page gets the tones of the line it is put in.)
3. **Textured backgrounds are repaired by copying** (clone stamp plus healing brush): a patch without ink and with matching texture is taken from beside, above or below the text and its brightness corrected. When no matching patch exists (photographs, busy areas) the edit is still refused. This brings part of the version 2 scope forward. It is not tuned for anti-counterfeiting patterns.
4. **Editing is refused when a stamp or seal covers the text to be changed** (new status `stamp`). Changing content under a stamp would require redrawing the stamp, and a stamp represents its owner's approval of the content at that time. The tool offers no "lift the seal and put it back" and no joining of security backgrounds. (Amended on 2026-12-28 by [ADR 0026](0026-lifting-the-upper-layer.md): a seal can be taken off and put back, but not over changed text.)
5. **Characters the reading missed go with their neighbours** (2026-12-26, `render/unread.py`). Ink of a horizontal line that belongs to no character read is kept in the edit record as `unread`; with none, nothing is recorded, and lines read whole and older records are handled as before, pixel for pixel.
   - **Finding it** (`find`): a full-width character owns the ink in its cell; where two of them stand 1.42 cells or more apart, the ink between them was missed. Digits and Latin letters differ in width, so the runs of ink are matched to the characters in order, by width and place, and only a run left without one counts, and only where the letters beside it stand too far apart (a letter whose hairline broke in the scan takes no more room). Rules, underlines, dust, other lines' ink, stamps in another colour and signs more than 0.7 of a character beyond the end do not count; nothing is looked for within a reading the user corrected (the boxes there are only an even split).
   - **Editing** (`edit`): the line is cut at the missed print. Each stretch of read text that changes is edited as a line of its own, and all the others, the missed print too, are moved as the pixels they are. The font is fitted to the longest stretch: a fit of the whole line spreads 15 characters over 16 cells. What moves is lifted first and set down after the edit, so that neither erases the other.
   - **Typed back** (`settle`): the typed character is compared with the ink there, and when alike it is taken to be that one and not drawn again. The measure is how alike the line's read characters are to their own fit. A number reads as typed: no digit is left over in it.
   - **Not sure, not changed**: when the missed print stands within text that is replaced or deleted, may or may not be the typed character, or cannot be cut from its neighbour, the status is `unread` and the user is asked to correct the reading first.

## Consequences

- Seed 31415, 300 dpi: read-back 98.7%, similar to the ideal 94.0%, 0 pixels changed outside the edited line (whole-line redraw: 98.0%, 43.3%, 1,215 pixels).
- Texture repair only handles locally repeating paper texture; pictures with complex gradients are still refused.
- When the original font is not installed, the stroke weight of the substitute may still differ slightly from the original.
