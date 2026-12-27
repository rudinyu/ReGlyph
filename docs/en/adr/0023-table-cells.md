# ADR 0023: table cells

[繁體中文](../../adr/0023-table-cells.md)

Date: 2026-12-26 · Status: accepted (2026-12-27, all three choices as recommended); step 1 is implemented (PDFs and scans)

## Background

Users mostly edit forms, purchasing documents and faxes, and most of their content is in tables. The plan left "table cell mode, PP-Structure" for version 2. Editing works on one line of text and does not know where the cells are.

With made-up table pages (`tools/gen_testset/gen_table.py`), through the core's own RPC, 0.1.62 does this:

| Task | Before |
|---|---|
| Edit one line in a cell | Works: all 240 one-line cells were selected whole |
| Edit a whole cell of several lines | No: none of 73 could be selected at once |
| Keep longer text in its cell | **Not always, and it does not say so.** With the text doubled, 79 of 240 PDF cells went over the lines while the edit was reported as fine; 41 of 120 in 300 dpi scans; 26 of 120 in faxes |
| Break lines in a cell | In PDFs by hand; with the width of the cell, 87 of 240 still went over a line. Not in scans |
| Align left, centre, right, at the decimal point | Yes; PDF numbers follow their column, scans do not |
| Tab to the next cell | Only for underlined blanks |
| Fill in an empty cell | Text can be added anywhere, but is placed by hand. 2 of 557 empty cells were offered |
| Clear a cell | Yes, by framing it with the clip tool and pressing Delete; the lines stay |

What is missing is not a way to edit, but knowing **where the cell is**.

## Decision

1. **Cells are found from their rules by geometry: no model, no new dependency.** PDFs give the lines and boxes the page draws; in scans OpenCV finds thin straight strokes. Then both go the same way: the rules cut the table into small boxes, boxes with no rule between them are joined, and what is closed on four sides and rectangular is a cell. Merged cells need nothing special.
2. **Certain and uncertain cells.** Uncertain: too many gaps in the rules, not a rectangle, several rows without lines between them, text over a line, dotted or dashed rules in scans. Only certain cells can be clicked; otherwise the reason is given and the user **frames a cell**, after which everything works the same. No guessing.
3. **Entry**: a "Table" switch in the toolbar, off by default, shows the cells. With it off, clicking text in a certain cell adds an "Edit whole cell" button to the edit box. Editing a word works as before.
4. **Without room**: first break lines within the cell (not numbers); if it still does not fit, do not apply it, say how much is missing and offer "Shrink text", which the user presses, down to 80%. Text **never goes over the lines by itself**; where the lines were misjudged, the user can tick "Allow going over the line".
5. **Rows are not made higher and the rest of the table does not move** (see "Not done").
6. **Only text that changes is touched** (as in ADR 0002). Text in two fonts or sizes that would have to be reflowed is edited line by line.
7. **Alignment** follows the cell's own text; for an empty cell, the cells above and below it.

## Finding cells: measurements

These are the trials made for the design, when the picture part was a prototype; the figures of the product are under "How step 1 works (scans)". `gen_table.py` makes 12 pages of each kind, each as PDF, 300 dpi scan, blurred 150 dpi scan (JPEG, up to 1 degree askew) and 204 dpi black-and-white fax (up to 1.8 degrees, specks, broken lines). These pages (seed 99) were not used for tuning. "Found" overlaps the true cell by 80% or more; "wrong" is marked certain and is no cell.

**Ruled tables** (all lines, merged cells, one character per box, open at the sides), 5,949 cells:

| Source | Rules | Cells | Certain | Found, uncertain | Missed | Wrong |
|---|---|---|---|---|---|---|
| PDF | all | 5,949 | 5,919 (99.5%) | 30 | 0 | 0 |
| 300 dpi | solid | 2,413 | 2,357 (97.7%) | 16 | 40 | 2 |
| 300 dpi | hairline (0.25 pt) | 843 | 838 (99.4%) | 3 | 2 | 0 |
| 300 dpi | dotted, dashed | 2,693 | 2,319 (86.1%) | 98 | 276 | **121** |
| 150 dpi | solid | 2,413 | 2,326 (96.4%) | 19 | 68 | 0 |
| 150 dpi | hairline | 843 | 785 (93.1%) | 8 | 50 | 18 |
| 150 dpi | dotted, dashed | 2,693 | 1,874 (69.6%) | 384 | 435 | **93** |
| Fax | solid | 2,413 | 2,321 (96.2%) | 37 | 55 | 4 |
| Fax | hairline | 843 | **31 (3.7%)** | 11 | 801 | 1 |
| Fax | dotted, dashed | 2,693 | 1,579 (58.6%) | 209 | 905 | **115** |

**Tables with few rules, and pages without tables**: tables ruled only between rows, with three lines, or with none are mostly missed. With rules only between columns, a column counts as one cell. Letters, underlined blanks, single frames, tick boxes and large box-like characters gave no wrong cells in any source. Bar charts did (845 in 12 PDF pages, 513, 487 and 51 in the pictures).

- **Time for a page** (median / slowest, on the development Mac under load): PDF 7 / 18 ms, 300 dpi 140 / 165, 150 dpi 84 / 109, fax 126 / 149. Old Windows PCs are **not measured yet**; that is needed before scans are released.
- **Dotted and dashed rules in scans** will always be uncertain, since 5-7 of 100 certain cells were wrong. The prototype does not do this yet.
- **Hairlines in faxes** are lost when the page is made black and white; the user frames those cells.
- **Charts**: in PDFs, filled boxes that hide the grid, or three or more on one base line with different heights, are bars, and that grid has no cells (845 wrong cells became 0). Pictures do not have this rule yet.
- **PyMuPDF's `find_tables()`** is not used: with one character per box it found 414 of 2,124 cells and invented 4,031.

All pages are made up. **Real forms and faxes, photographs, pages more than 3 degrees askew and pages turned by 90 degrees have not been tried.**

## A table model?

| | Size | Published CPU time | Published accuracy | Licence |
|---|---|---|---|---|
| SLANet_plus (structure) | 6.9 MB | 42 ms, high-performance mode | 63.7% | Apache-2.0 |
| SLANeXt_wired (structure) | 351 MB | 502 ms | 69.7% | not checked |
| RT-DETR-L cell detection, ruled tables | 124 MB | 496 ms | 82.7% | Apache-2.0 |

(Sources: [PaddleOCR documentation](https://raw.githubusercontent.com/PaddlePaddle/PaddleOCR/main/docs/version3.x/module_usage/table_structure_recognition.en.md), [SLANet_plus](https://huggingface.co/PaddlePaddle/SLANet_plus), [RT-DETR-L](https://huggingface.co/PaddlePaddle/RT-DETR-L_wired_table_cell_det). Their data set is harder, so the figures cannot be compared with those above.)

Not used: for solid rules geometry is good enough and faster, and for tables without rules framing a cell is cheap and never wrong. Large models would be very slow without AVX2 (ADR 0011). None was tried on our pages. If tables without rules turn out to be common, a plugin can be evaluated, as for layout analysis (ADR 0015).

## Core and project file

- **Finding**: the geometry and a PDF's rules are in `document/cells.py`, worked out once per page (edits move no rules). A picture's rules are found in a worker process; slow computers look only when "Table" is pressed.
- **RPC** (steps 2-4): `table.cells`, `table.cell_at` (also with the user's own frame), `table.preview` / `table.commit` with text, alignment and size. Empty text clears the cell.
- **Editing**: PDFs use the present `TextStyle` with the cell's sides as limits; empty cells use added text (ADR 0009); scans use the present image editing, and `render/reflow.py` for several lines with the frame given by the cell.
- **Undo**: one edit of a cell is one step.
- **Project file**: the frame of a cell edited whole is stored with the edit, so better rules later do not change old projects. Such projects get a new `format_version`; others keep theirs.
- Signature warnings, stamps (ADR 0002, 0004) and covered text work as before.

## Interface (steps 2-4)

The edit box shows the whole text of the cell. **Enter** applies, **Tab** / **Shift+Tab** apply and go to the next / previous cell, **Shift+Enter** breaks the line, **Esc** cancels. When the text does not fit, Tab stays and keeps what was typed.

## Not done

- **Making a row higher and pushing the rest down.** PDF rules may be one long line, a side of each cell or thin boxes, and all would have to be rewritten; in scans everything below would move, signatures and stamps too, and at the foot of the page there may be no room.
- Adding or removing rows and columns, merging or splitting cells, changing lines, sums.
- Guessing columns that have no lines: on PDFs ruled only between rows the prototype guessed 1,250 cells and 642 were right.
- Vertical, turned or handwritten text in cells. Native form fields have their own handling.

## Order

Each step is a pull request of its own and can be released alone.

1. **Text does not go over the lines** (done): present edits are held by the sides of a certain cell and report `overflow`.
2. **Filling in tables**: the "Table" switch, framing a cell, filling in and clearing cells, alignment by column, Tab.
3. **Whole cells in PDFs**: several lines at once, line breaks, "Shrink text".
4. **Whole cells in scans**: the same by moving pixels. The hardest, so last.

Goals; when one is not met it is reported, not relaxed: 99% of ruled PDF cells found and none wrong; 95% of solid-ruled cells in scans and faxes, at most 0.5% wrong; **no pixel outside the cell changes**; edited text in scans is read back right in 98% of cases. After step 2 the user tries real forms and faxes.

## How step 1 works (PDFs, 2026-12-27)

- It is checked for previews and new edits only, not when a project is opened, so old projects look as they did.
- New text stays 1 pt from the middle of the line. Text that was nearer may stay there, but not grow further out.
- Without room to the right, text that was centred or at the right of its cell is tried that way.
- Text that is pushed along must not go over the line either. Wrapped and enlarged text is also held by the upper and lower side, and moved text by the cell it was put in.
- In tables without lines between the rows, the lines between the columns still count.
- Measured (seed 99, 288 cells with all their lines, text doubled): none went over a line; before, 79 of 240 did. With line breaks, none either.
- A smaller second sample of scans with the prototype (seed 4242, 3 pages of each kind) gave only 94.3% (300 dpi), 91.8% (150 dpi) and 91.0% (fax) with solid rules, less than above and below the goal of 95%. This has to improve before scans are done.

## How step 1 works (scans, 2026-12-27)

- Cells of pictures are found in `document/image_cells.py`, with the geometry of `document/cells.py` that PDFs use, once for each picture. `render/in_cell.py` holds the text in them; as in PDFs it is checked for previews and new edits only, not when a project is opened.
- Rules the prototype did not have:
  - The level strokes of a row of characters (the middle of 91,618.00) are no rule.
  - Rules with ink on less than 80% of their length are dotted or dashed, and the whole table is uncertain.
  - Three or more filled boxes that stand on one line and differ in length are a chart, not a table.
  - A faint line all through a cell may be a rule that was missed; that cell is uncertain.
  - An image file that does not tell its resolution is taken for an A4 page.
- **A line over two cells is cut at the rule before it is read**, for whole pages and for a click. Digits with a box each stay together. Pages read before are read once more (`PIPELINE_VERSION` 14).
- Text that is moved or enlarged is held by the cell it is put in. Paragraph reflow and vertical text are not held by cells.
- Finding cells (pages not used for tuning, seeds 5150-5152, 12 of each kind):

| Source | Rules | Cells | Certain | Found, uncertain | Missed | Wrong |
|---|---|---|---|---|---|---|
| 300 dpi | solid | 3,201 | 3,169 (99.0%) | 17 | 15 | 1 |
| 300 dpi | hairline | 756 | 751 (99.3%) | 1 | 4 | 0 |
| 150 dpi | solid | 3,201 | 3,111 (97.2%) | 47 | 43 | 0 |
| 150 dpi | hairline | 756 | 686 (90.7%) | 18 | 52 | 0 |
| Fax | solid | 3,201 | 3,164 (98.8%) | 14 | 23 | 3 |
| Fax | hairline | 756 | 0 | 0 | 756 | 0 |
| all | dotted, dashed | 5,910 | 0 | 4,850 | 1,060 | 0 |

- The 12 pages of charts gave no wrong cells. Tables with shaded rows still give 16-50 wrong ones in 12 pages, those ruled only between columns 9-11. A wrong cell means that "Allow going over the line" is asked for once too often.
- Editing (the same pages, 180 cells, text doubled): edits reported as fine that went over a line fell from 46 to 8. All 8 are in dotted tables or in cells that are uncertain or missed because their rules are incomplete.
- Extra time for a page (median, development Mac): about 0.17 s at 300 dpi, 0.10 s at 150 dpi, 0.15 s for a fax. Old Windows PCs are **not measured yet**.
- Only 5 copies of real documents were tried: their lines were read as before. A 96 dpi bank slip was first taken for a chart as a whole; after a fix 24 of its cells are found.

## Risks

- Real faxes may have more broken lines than the made-up ones, and fewer certain cells. Framing a cell remains.
- Some edits that used to "succeed" are now refused. That is right, but feels stricter; line breaks and shrinking in step 3 make up for it.
- A line clicked in a scan sometimes covers two cells (10-12 of 120). Once the cells are known it has to be cut at the line.

## The user's choices (2026-12-27, all as recommended)

1. **Entry**: the "Table" switch and the "Edit whole cell" button.
2. **Without room**: line breaks, then "Shrink text" pressed by the user; rows are not made higher.
3. **Tables without clear lines**: the user frames a cell; no model.
