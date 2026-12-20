# ADR 0018: Correcting readings, and the record of corrections

[繁體中文](../../adr/0018-ocr-corrections.md)

Date: 2026-12-20 · Status: accepted

## Context

When OCR misreads a line, the user could change the picture (line editing) or add a word to the personal word list (ADR 0016). Often the picture is right and only the reading is wrong: search, copy and searchable PDFs should get the right text, and the picture should stay as it is. These corrections are also the data needed to test and later train recognition on the user's own documents (`docs/personal-data-plan.md`, A2, A3, A4).

## Decision

1. **Correct reading**: Correct reading in the recognised-text box changes a whole line's reading, not the picture. Corrections are kept in `readings.json` in the data folder, keyed by the document, the page and the page's current edits, with the line's box, what was read and what is right.
2. **Applied when results are served** (`ocr/corrections.py`, `Server._served`): the word list first, then corrections. The cache keeps the recognised reading. A correction applies only where a box overlaps its own by half or more and still reads as it did; with another model, or after the line was edited, it no longer applies, so it never changes the wrong text. A correction made before the page was edited still applies to the lines the edits left alone.
3. **Character positions**: the corrected characters are spread evenly over the width of the text they replace, marked `corrected`, with confidence 1.
4. **The record (off by default)**: when it is on, each correction also keeps the line's picture (PNG at the reading resolution, with a small margin), both readings, the character height, the page's kind (fax: a 1-bit picture at 210 dpi or less; photo: a JPEG or HEIC image file; otherwise scan), its resolution, the file name and the page. No other document information. In `training/lines/` and `training/index.jsonl`, at most 500 MB, the oldest removed first. The first correction asks whether to turn it on.
5. **Word list suggestions**: a misreading (a word in Latin text, the changed characters with one on each side in Chinese) corrected twice or more is offered for the word list: `wrong => right` when both have the same length, otherwise the word when it has four or more characters, otherwise nothing. Words already in the list are not offered.
6. **RPC**: `ocr.correct`, `corrections.info`, `corrections.set`, `corrections.clear` (the record and every corrected reading; the setting stays), `corrections.export` (a zip of `index.jsonl` and `lines/`, for A3 and A4). UI: the Record of corrections section in the Plugins panel.

## Not chosen

- **Writing corrections into the OCR cache**: the cache is emptied, a new model makes it stale, and the original reading would be lost.
- **Changing the picture with the reading**: that is line editing and changes the original; kept apart so the picture is never changed by accident.
- **The record on by default**: line pictures are document content, kept only with the user's consent.
- **Aligning each corrected character**: needs recognition or glyph matching again, slow and error-prone; search and copy need the text and a rough place.

## Consequences

- Corrected readings, the record and its exports stay on the user's computer; nothing is uploaded or put in the repository or releases.
- After the word list changes, a line may read differently, and its correction stops applying ("not read that way there any more"); correcting it again is enough.
- Character positions are spread evenly, so a selection or a search box may be a little off the characters in the picture.
