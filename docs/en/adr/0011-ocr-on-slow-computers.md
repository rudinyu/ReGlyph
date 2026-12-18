# ADR 0011: Text recognition on slow computers

[繁體中文](../../adr/0011-ocr-on-slow-computers.md)

Date: 2026-12-18 · Status: accepted

## Context

On Windows on an Intel Core i5-655K (2010, no AVX) the server recogniser took 92 to 171 s to read one line; a Mac takes 0.04 s. ONNX Runtime's `session.set_denormal_as_zero` made no difference there. A click on a line of a scanned page waited for minutes, and the work the app does unasked (boxing the text, reading the page, looking for blanks: 67 s to 5.5 min) came before the click. A virtual machine with 2 CPUs took 1.6 s a line and 16 s to box a page.

## Decision

1. **The models' denormal weights (below float32's smallest normal number, about 1.2e-38) are set to 0 when they are converted** (`tools/convert_models/convert.py`; `denormals_zeroed` in `manifest.json`). 24.6% of the server recogniser's weights are such values. As 0, one line on the i5-655K took 1.6 s instead of 92 s, and the test lines read the same text with the same confidences. The runtime setting stays, but nothing depends on it.
2. **A computer without AVX2 reads with the mobile recogniser** (`ocr/models.py`; only the Windows build brings it, 16 MB). On the i5-655K: 0.3 s a line, about 29 s for a page of 28 lines. It meets every quality target (seed 7, CPU only), a little behind the server one: Simplified CER 0.98% (server 0%), 150 dpi 0.93% (0.51%), image edits read back 99.3% (100%). Both use the same dictionary. `REGLYPH_OCR_REC=server|mobile` overrides the choice.
3. **A computer without AVX2 or with two logical CPUs does not read scanned pages unasked** (`read_ahead` in `ocr.status`): no automatic boxes, page reading or blanks; press Recognize text. `REGLYPH_READ_AHEAD=0|1` overrides it.
4. **Clicks are not held up by OCR**: requests that wait for OCR have threads of their own; the OCR worker takes one job at a time, the newest click first, then a page asked for, then work done ahead; a job cancelled while it waits never runs (`rpc/ocr_queue.py`).
5. **Changing text in a picture does not wait for the page**: characters the line lacks used to be cut from other lines after the whole page was read, a minute on a slow computer before the preview could be applied. The preview now draws them with the matched font (`page_glyphs=auto`; a page read before still gives its own glyphs); Use the document's own glyphs reads the page (`read`). A commit does what the preview did (`read` when it used them, else `off`).

## Not done

- **The graphics card (DirectML)**: Microsoft's `onnxruntime-directml` stops at 1.24.4, older than ONNX Runtime 1.32.0 used now, and the test on a GT 740 has not worked yet. With the above the i5-655K is usable, so it is left out for now.
- **The mobile recogniser everywhere**: newer computers are fast enough with the server one, which is more accurate.

## Consequences

- On Windows computers without AVX2, Simplified Chinese and low-resolution scans are read a little less well; text is always checked by the user before it is applied, as before.
- On slow computers the text boxes of a scanned page are not shown unasked.
