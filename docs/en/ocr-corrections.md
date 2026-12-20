# Correcting readings and the record of corrections: design, program flow and code walkthrough

[繁體中文](../ocr-corrections.md) | Decision record: [ADR 0018](adr/0018-ocr-corrections.md) | Plan: [personal data plan, A2](../personal-data-plan.md) (Traditional Chinese)

Status: implemented 2026-12-20.

## 1. Design

### What the user sees

- Click a line in a scan or an image: the recognised-text box has Correct reading. It opens a field with the text as read; edit it and press Save (Enter), or Cancel (Esc).
- The line shows the right text at once, with "You corrected how this line reads; the picture is unchanged." Search, copy and Make searchable PDF use the corrected text.
- To undo: Correct reading again, and write the text as it was read.
- The first correction asks: "Keep corrected lines, with their pictures, on this computer to test and improve recognition later?" Line pictures are kept only after Keep.
- A misreading corrected twice or more is offered for the word list: "'Prepald' was corrected to 'Prepaid' 2 times. Add it to the word list?" Add puts it in the personal word list, which then fixes it by itself.
- The Record of corrections section in the Plugins panel: on/off, lines and size (500 MB at most), corrected readings, the folder, Export… (a zip), Delete all (asks first).

### Where it is kept

The data folder: macOS `~/Library/Application Support/ReGlyph/`, Windows `%LOCALAPPDATA%\ReGlyph\`.

| File | Holds | Written |
| --- | --- | --- |
| `readings.json` | corrected readings: `{key: [{quad, read, text, time}]}` | at each correction (always kept) |
| `training/settings.json` | `{enabled, asked}` | when turned on or off, or the question answered |
| `training/index.jsonl` | one line each: `id`, `time`, `read`, `text`, `height_px`, `kind`, `dpi`, `file`, `page` | at each correction while the record is on |
| `training/lines/<id>.png` | the line's picture | the same |

A key is the first 20 hex digits of `sha1(document key|page|edits)`; it holds neither the file name nor its content.

### Principles

- The picture and the OCR cache are never changed; corrections are a layer applied when results are served.
- A correction applies only at its own place, where the text still reads as it did: when the reading changed it is left out, rather than changing the wrong text.
- Line pictures are kept only with the user's consent, on this computer only; the user chooses where an export goes.

## 2. Program flow

### Correcting a line

```
OcrPopover Correct reading → type → Save
  └─ RPC ocr.correct {doc_id, page, line (as shown), text}
       Server.rpc_ocr_correct
         ├─ key = _cache_keys[_ocr_cache_path(d, page, models)][0] (the page as it is now)
         ├─ Corrections.correct(key, line.quad, line.text, text) → readings.json
         ├─ the new line = apply_line(line, [this correction])
         ├─ record on: _line_picture() cuts the line out → Corrections.record()
         └─ Corrections.suggestions(read, right, already in the word list) → offered for the word list
  └─ OcrCorrectResult {line, recorded, ask_record, suggestions}
App: ocr.line = the new line (the box shows it again); the page's line boxes get its text
```

### Serving OCR results

```
every OCR result (from the cache / a whole page / a click)
  └─ Server._served(res, cache)
       ├─ apply_lexicon(res, word list)          (ADR 0016)
       └─ apply_corrections(res, the page's corrections)
             keys = _cache_keys[cache]: the page as it is now, and as opened when it was edited
```

`_ocr_cache_path` records the page's correction keys in `_cache_keys[cache file]` while it names the cache file. Every place that reads results goes through that name, so no call needed new arguments.

### Applying one correction (`apply_line`)

1. Find what was read in the line's text (or the corrected text: then it is applied already, and skipped).
2. The box of that stretch must overlap the correction's box by half or more (IoU ≥ 0.5) to be the same line.
3. Replace the stretch with the right text: the new characters are spread evenly between its left and right edges, marked `corrected`, confidence 1, no alternatives.

### Correcting again, and undoing (`Corrections.correct`)

- What is shown equals an earlier correction's right text → a correction of the correction: it keeps the earlier one's original reading, and the earlier one goes.
- An earlier correction of the same place and the same original reading → replaced.
- The right text equals what was read → nothing is added: undone.

## 3. Code walkthrough

### `core/src/reglyph_core/ocr/corrections.py` (new)

- **Constants**: `FLAG = "corrected"`, `LIMIT_BYTES = 500 MB`, `SUGGEST_AFTER = 2`, `MIN_SPAN_IOU = 0.5`.
- **`_bbox`, `_iou`**: a box's bounding rectangle, and how much two overlap.
- **`_split(left, right, n)`**: `n` character boxes evenly between a left and a right edge (a slanted line follows its edges).
- **`_best_span(line, fix)`**: where the original reading is in the line, the place overlapping the correction most; `None` when that is the corrected text (applied).
- **`apply_line(line, fixes)`**: applies each; with no change returns the same object (callers copy only when something changed). A line whose characters do not match its text is left alone.
- **`apply(res, fixes)`**: a whole result; a new dict only when changed.
- **`misreadings(read, right)`**: compares two texts word by word when they have spaces; otherwise (Chinese) the changed characters with one more on each side.
- **`Corrections`**:
  - `fixes(key)`, `correct(key, quad, read, text)`: read and write `readings.json` (a temporary file, then `os.replace`).
  - `suggestions(read, text, known)`: counts the same misreading over all corrections; offered at 2 when the word list can say it and does not have it.
  - `settings()`, `set_enabled()`: `training/settings.json`; `set_enabled` also notes that the user was asked.
  - `record(...)`: `None` while off; when on, writes the PNG and one `index.jsonl` line, then `_prune()`.
  - `_prune()`: past the limit removes the oldest and rewrites `index.jsonl`.
  - `info()`, `clear()` (the setting stays), `export(out)` (never into ReGlyph's own folder; a temporary file, then renamed).
  - All under one `RLock`: RPC worker threads may call at once.

### `core/src/reglyph_core/rpc/protocol.py`

- `OcrChar.flags` gains `corrected`.
- `OcrCorrectParams` (`line` is the whole line as shown, `text` at most 2000 characters), `OcrCorrectResult`, `WordListSuggestion`, `CorrectionsInfo`, `CorrectionsSetParams`, `CorrectionsExportParams`, `CorrectionsExportResult`.
- Methods: `ocr.correct`, `corrections.info`, `corrections.set`, `corrections.clear`, `corrections.export`, all on worker threads.

### `core/src/reglyph_core/rpc/server.py`

- **`__init__`**: `self.corrections = Corrections(data folder)` (beside the caches in tests), `self._cache_keys`.
- **`_ocr_cache_path`**: also records `_cache_keys[cache file] = _reading_keys(d, page, edit_tag)`; emptied past 4096 entries.
- **`_reading_keys`**: the key of the page as it is now; for an edited page, also the page as opened.
- **`_served(res, cache)`**: replaces `_lexed`, the word list first, then corrections. `_read_ocr_cache`, `_ocr_page_to` and `rpc_ocr_at` use it.
- **`rpc_ocr_correct`**: see Program flow. An empty reading is refused (to remove a line's text, edit it); a failed record is only logged, and the correction is kept.
- **`_line_picture(d, page, quad)`**: turns the line's box from PDF user space into MuPDF page space, adds a margin of 15% of its height, and cuts a PNG at the reading scale (an image file's own resolution, 300 dpi for a PDF); also tells the page's kind and resolution (for a PDF, from the width and `bpc` of the largest picture on the page).
- **`rpc_corrections_info / set / clear / export`**: wrap `Corrections`; a failed write is `REFUSED`, an export place that is not allowed `INVALID_PARAMS`.

### `ui/src/edit/OcrPopover.tsx`

- New props: `onCorrected(r)`, `corrected` (the last correction's answer, for its question and offers).
- State: `reading` (the reading being written), `askRecord`, `offered`.
- `flagged` leaves out `corrected`: corrected characters are not drawn as uncertain.
- The Correct reading field: Enter saves, Esc cancels, keys are ignored while an input method composes.

### `ui/src/App.tsx`

- The `ocr` state gains `corrected`; `onCorrected` puts in the new line and updates the page's line boxes.

### `ui/src/edit/PluginsPanel.tsx`

- `CorrectionRecord`: on/off, counts, the folder, Export… (the system's save window), Delete all (asks first).

### Tests: `core/tests/test_ocr_corrections.py`

- Applying: marks and positions, other lengths, left out at another place or with another reading, applied once, no copy without a change.
- `misreadings`, correcting again and undoing, read back from disk, word list suggestions.
- The record: nothing kept while off, its fields when on, the oldest removed past the limit, export and delete all.
- Through the core (needs the OCR models and the test font): search finds the new text and not the old; with the record on, the line's picture is kept (kind, resolution, its size); the same misreading a second time offers `777 => 778`; undone, the line reads as recognised again.
