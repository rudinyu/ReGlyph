# ADR 0022: vertical Chinese and paragraph reflow in scans

[繁體中文](../../adr/0022-vertical-text-and-reflow-in-scans.md)

Date: 2026-12-23 · Status: accepted (all three steps are implemented: reading, editing, reflow)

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
- Editing is step 2. Rebuild page leaves columns in the picture, and the glyph library does not collect from them.

Measured on 84 pages from `tools/gen_testset/gen_vertical.py` (7 fonts, 150 / 200 / 300 dpi, some tilted up to 1.2 degrees) with `core/bench/eval_vertical.py`:

| | Han errors | With marks | Read as one column | In order |
|---|---|---|---|---|
| 150 dpi | 0.57% | 1.35% | 194/194 | 26/26 pages |
| 200 dpi | 0.51% | 1.38% | 195/195 | 26/26 pages |
| 300 dpi | 0.45% | 2.29% | 195/195 | 26/26 pages |

Pages on their side and columns of one number below another were never read as vertical. All 78 clicks tried gave the whole column, in 0.13 s at the median (development Mac). The 450 scans of the horizontal quality set read exactly as before, text and boxes.

What is left is mostly a missed 、 or pair of brackets. These numbers are from made-up pages; **no real vertical document has been tried yet**.

## Step 2 as built (2026-12-23)

The code is in `core/src/reglyph_core/render/column_edit.py`; `EditSession._raster_apply` hands it every record with a `column`.

- **The cells of a column** (`measure`): where the column is, its slope and pitch, the start of each cell, and between two cells the row with the least ink (the cut). Measured once and kept in the edit record, so doing it again gives the same pixels. When the cells do not match what was read, a character takes two cells, or a cut can only go through a character, `NotCells` is raised and the column can only be read.
- **Made upright** (`Band`): each row is shifted by whole pixels, nothing is resampled, and it goes back the same way, so pixels that were not touched are identical.
- **Which cell goes where** (`plan`): characters the old and new text share keep their pixels; when the text gets longer or shorter, what follows moves in one piece.
- **How wide a column is** (2026-12-23): its characters and the clear paper on both sides, up to the next ink. When the frame is a pixel or two off, strokes of the column itself that stand out of it (up to a tenth of its width) do not count as the next ink; they used to stay behind when the character moved. This was so in 5 of 584 made-up columns, and now in 1, whose neighbour is too close.
- **A column that hardly leans** (2026-12-23): a frame that leans less than 5% of the character width from end to end is taken as upright. So small a lean is an error of the reading, and moving characters along it breaks strokes by a pixel at some row.
- **Characters left out by the reading** (2026-12-23): a cell with ink that no character was read in is kept in `Column.unread`. What the user types there takes that cell (wiped and drawn anew) and is not put in beside it; when nothing is typed there, the character stays and moves along. Where the ink is narrow, like a 、, and the user types a Han character, it is still an insertion. Before, a cell more was put in: with 謄 left out, the column became 謄謄本.
- **New Han characters**: the cells are laid side by side (`strip`) and `raster_edit.apply` replaces characters there, with its fitted font, weight, paper grain and glyphs from the page. A cell is as wide as it is high; anything wider is fitted as larger type. Edges are as soft as the column's own measure; otherwise new characters look sharper than their neighbours.
- **Marks**: the same mark is copied from this column, then from another column of the page (`lend_mark`), and only then drawn in the font's `vert` form. For a font without one, brackets are turned by 90 degrees and 、。， moved to the upper right.
- **Font weight**: all weights of a family are judged by how they look, not by their ink alone, which prefers bold on a scan.
- **No room**: when there is not enough clear paper below the column the answer is `overflow`; text or lines below are not covered.
- Colours, deleting a column, batch replacement, Traditional / Simplified conversion, the invisible text of a searchable scan and the check on saving all work.
- **Not yet**: moving or resizing a column, letter-by-letter copying (only characters found on the page), vertical text drawn as shapes, and changing one of several digits set side by side in one cell. The interface does not offer these, and the core says why.

Fixed along the way:

- When the matched font lacks a new Han character (a Simplified font has no 關), the character vanished without a word, in horizontal lines too. A font that has it is now used (`_with_the_glyphs`).
- Two gaps in step 1: a column with a table line right below it was read as empty, and light columns on a dark ground were read in part.

Measured with `core/bench/eval_vertical_edit.py` on the same 84 pages, one edit per column (one character, a word, longer, shorter, a mark added, added at the end, the whole column deleted), saved and read again.

| | Columns | Edited | Edit reads right | All Han right | With marks |
|---|---|---|---|---|---|
| 150 dpi | 194 | 192 | 191 | 186 | 167 |
| 200 dpi | 195 | 194 | 190 | 185 | 164 |
| 300 dpi | 195 | 195 | 193 | 190 | 155 |
| All | 584 | 581 | 574 (98.8%) | 561 (96.6%) | 486 (83.6%) |

- "Edit reads right" looks at the changed characters and the one on either side. The other two columns mostly miss because a character that was **not changed** reads otherwise this time (謄 as 腾, a missed 、), as also happens on the original; the edit did not damage it. Marks were not verified on their own, only looked at on some of the pages.
- Pixels changed outside the edited area: none on any of the 84 pages.
- The 3 refused columns had a bracket read twice, so the characters did not match the cells; correcting the reading makes them editable.
- Preview: 1.6 s at the median, 8.1 s at most (development Mac, five running at once).

These too are made-up pages; **no real vertical document has been tried yet**.

## Step 3 as built (2026-12-23)

What makes a paragraph is decided in `core/src/reglyph_core/text/paragraph.py`; the pixels are moved in `core/src/reglyph_core/render/reflow.py`. `raster.preview` and `raster.commit` take `reflow` (`off`, `push`, `pull`), and the preview answers `can_push` and `can_pull`, by which the interface shows "Push on to the next line" and "Fill up from the next line". Both are unticked by default.

- **One way for columns and lines** (`Frame`): a vertical page is turned by 90 degrees, so columns become lines; turning it back gives the same pixels.
- **Which lines are one paragraph** (`find`): pieces OCR made of one line are joined first (`pieces`). Then the size, the distance between lines and the left edge must agree, and every line but the last must run to the end. An indent, a wider gap, another size, or an item number after a line that ends in a full stop starts a new one. Forms (most lines are "name: value"), centred titles and single lines are no paragraph, and the option is not offered.
- **How wide each character is** (`_cells_row`; columns use the cells of step 2): from the ink and the gaps. A full-width bracket that OCR reads as a narrow one is judged by the room it has.
- **Back into lines** (`lay_out`): the line-breaking rules of `text/wrap.can_break`; words and numbers are not split. As soon as a line comes out as it was, the rest is left alone.
- **Only new characters are drawn**, by the existing editor for one line, and cut out of its result. All others, those pushed to another line included, are the page's own pixels moved in one piece.
- **A line more** needs clear paper along its whole length; otherwise the answer is `overflow` with the number of characters left over. The indent of the next paragraph is not clear paper.
- The whole paragraph is one edit and one undo. The invisible text of a searchable scan follows line by line, and so does the area checked on saving.
- **Not yet**: moving or resizing the text in the same edit, or letter-by-letter copying with it. A justified paragraph is not stretched to the right edge again.

Fixed along the way: a letter is no longer borrowed out of ff, fi, fl, ffi or ffl. Fonts often draw these as one glyph; an i cut out of one keeps the bar of the f, and "main" looked like "mafn".

Measured on the 84 pages of `tools/gen_testset/gen_paragraph.py` (21 each of vertical, horizontal, English and forms; 150, 200 and 300 dpi) with `core/bench/eval_reflow.py`: one edit per paragraph (shorter, 2 to 5 characters more, a dozen more), saved and read again.

| | Paragraphs | Offered | Done | Edit reads right | Whole paragraph right |
|---|---|---|---|---|---|
| Vertical | 63 | 59 | 44 | 44 | 28 |
| Horizontal | 63 | 63 | 56 | 56 | 39 |
| English | 63 | 61 | 46 | 46 | 42 |
| All | 189 | 183 | 146 | 146 (100%) | 109 (74.7%) |

- "Edit reads right" looks at the changed characters and the one on either side. Whole paragraphs mostly miss because a character that was **not changed** reads otherwise this time; 0.36% of the characters do. Nine joints between lines did not read back; each was looked at, and all are errors of the second reading (a 一 at the end of a line missed) or a match with another paragraph.
- The 43 not done: 35 had too little clear paper below (paragraphs on the test pages often follow closely), 5 columns could not be told apart into cells, 2 had other ink between the lines, and 1 was not taken for a paragraph. The page was left alone in all of them.
- Pixels changed outside the edited area: none on any of the 84 pages. The option was not offered on any of the 63 lines of forms.
- Preview: 0.4 s at the median, 1.7 s at most (development Mac, five running at once).
- ~~On a blurred scan, new characters in horizontal text can look darker and sharper than their neighbours.~~ Fixed 2026-12-23: horizontal text too is drawn as soft as the line measures, with the paper's grain (see the quality report).

These too are made-up pages; **no real scanned document has been tried yet**.
