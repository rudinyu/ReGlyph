# ADR 0022: vertical Chinese and paragraph reflow in scans

[繁體中文](../../adr/0022-vertical-text-and-reflow-in-scans.md)

Date: 2026-12-23 · Status: accepted (step 1, reading, is implemented; steps 2 and 3 are not)

## Background

Vertical Chinese in scans and images is detected but not read: a line more than 1.5 times as tall as it is wide gets `orientation = 90` and no text, so it cannot be clicked, found or edited. Horizontal text that grows too long is refused (`overflow`) or runs over what is beside it; it never moves on to the next line. Vertical writing and text boxes in a PDF's own text already work (see the architecture plan); this is about images only.

Tried on made-up vertical pages (five fonts; 300 dpi clean, 200 and 150 dpi with noise and a 0.6 degree tilt):

- Turning the whole column by 90 degrees and reading it with the present model gives a character error rate of mostly 1–8 %, 14 % in one set; cutting it into cells laid side by side gives 4–15 %. Either way Han characters are rarely wrong. The errors are mostly marks: the first way misses 、 and a leading 一, the second does not know vertical brackets and quotes.
- At 300 dpi the detector often cuts a column into pieces (11 columns became 20–22).
- Without straightening the tilt first, the cells are cut wrongly and characters go missing.
- Laying a column out as a horizontal line, editing it with the present `raster_edit` and moving it back works for the same number of characters, more, and fewer. When the characters after the change are redrawn, a wrong font makes them heavier, and specks are left beside them.

## Decision

1. **A vertical column is a row of cells.** `LineGrid` holds its direction, cell height and start, found from the gaps in the ink after straightening it by the column's quad. Pieces of one column are joined first. Where the number of cells and of characters read disagree, or a cut runs through strokes, the column can be read but not edited; nothing is guessed.
2. **Reading**: the turned reading leads; the cell reading fills in what it missed and confirms the places. Characters they disagree on are marked as uncertain, with the other reading. Vertical forms of marks become the ordinary ones (︑ → 、, ﹁ → 「), so search, copying and Traditional / Simplified conversion see ordinary text. Columns are ordered right to left. The version of the OCR cache goes up.
3. **Editing**: the cells are laid out as a temporary horizontal picture, edited with the present font matching, fitting and replacement by character, and the cells that changed are moved back. Moving is by whole pixels without resampling, so a cell that did not change keeps every pixel. When the text grows or shrinks, the characters after the change are **moved as pixels**, cell by cell, not redrawn; only new characters are drawn.
4. **Vertical marks** use the font's `vert` glyphs (a new field of `RenderParams`); the same mark elsewhere on the page is copied first.
5. **A paragraph is reflowed only when the user chooses it.** When the text no longer fits, "Move on to the next line" is offered beside the present choices. It is previewed first, and the whole paragraph is one edit, undone at once. When text gets shorter the next line is not pulled up unless that is ticked.
6. **One paragraph** means the same column, size and line pitch, with every line but the last filled to the end. An indent, a blank line, a table rule, a seal or another size ends it. Where this cannot be told, the choice is not offered.
7. **Reflow moves pixels too**: the paragraph is taken as pieces that cannot be broken (a Han character, a Latin word, a number, a mark with the character before it) and set again by the rules in `text/wrap.py`. Vertical and horizontal text share it. A further line is used only where there is blank paper for it; otherwise the edit is refused, saying how many characters are too many.

## Not included

- Horizontal digits set side by side in a column (tate-chu-yoko), side notes, bopomofo and handwriting: read where possible, not edited.
- Paragraphs across columns or pages, and pushing down what is below to make room for a line.
- Text under a seal stays as it is (ADR 0002).

## Order

One PR each; the next starts when the one before is usable.

1. **Reading**: columns can be clicked, found and copied. A vertical test set comes first, and the quality report for horizontal text must not change.
2. **Editing** within a column: the same length, longer, shorter, deleting, colour; also replacing in batches and Traditional / Simplified conversion.
3. **Reflow**: vertical first (equal cells, the simplest), then horizontal.

Targets, on clean scans of 200 dpi and up: Han error rate at most 1 %, 3 % with marks; 98 % of edits read back correctly; not one pixel changed in the cells left alone. What falls short is reported, not hidden by looser checks.

## Risks

- These figures come from made-up pages, not real scans. Print, tilt and column spacing in real documents may differ a good deal, so step 1 ends with a trial on a real vertical document.
- Tall, narrow table content (one digit below another) may be taken for vertical writing; the cells and the confidence of the reading have to keep it out.
- Columns that used to be skipped now take time to read.

## Step 1 as built (2026-12-23)

The code is in `core/src/reglyph_core/ocr/columns.py`, called by `_read_column` in `ocr/pipeline.py`:

- **Joining a column** (`join_pieces`): starts only from a tall box and takes pieces of about the same width no more than about 1.6 column widths apart. A page without a tall box is left as it is. A closing 。 or 」 the detector left out is brought in by `with_end_marks`, which looks one cell further.
- **Cells** (`find_grid`): tries pitches and starts, and takes those whose cuts cross the least ink.
- **Two readings into one** (`merge`): the turned one leads; cells it missed come from the cell-by-cell one and are marked low confidence. A cell with ink that neither read is read once more on its own. When only one half of a bracket was read and one inked cell is left over, the other half goes there.
- **What is not vertical is not read**: at least two Han characters, and four in ten or more must read the same cell by cell. Horizontal text lying on its side is nonsense cell by cell, and is refused.
- A click looks one inch above and below first; when that shows a piece of a column, the whole page is looked at and only that column is read.
- Not edited yet: `raster.*`, copying letters and font matching refuse lines with `orientation = 90` (`VERTICAL_LATER`); a batch marks them `vertical`; Rebuild page leaves them in the picture; the glyph library and lent characters do not use them.

Measured on 84 pages from `tools/gen_testset/gen_vertical.py` (7 fonts, 150 / 200 / 300 dpi, some tilted up to 1.2 degrees) with `core/bench/eval_vertical.py`:

| | Han errors | With marks | Read as one column | In order |
|---|---|---|---|---|
| 150 dpi | 0.57% | 1.35% | 194/194 | 26/26 pages |
| 200 dpi | 0.51% | 1.38% | 195/195 | 26/26 pages |
| 300 dpi | 0.45% | 2.29% | 195/195 | 26/26 pages |

Pages on their side and columns of one number below another were never read as vertical. All 78 clicks tried gave the whole column, in 0.13 s at the median (development Mac). The 450 scans of the horizontal quality set read exactly as before, text and boxes.

What is left is mostly a missed 、 or pair of brackets. These numbers are from made-up pages; **no real vertical document has been tried yet**.
