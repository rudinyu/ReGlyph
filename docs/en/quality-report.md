# Quality report (phase 10, 2026-12-02; the two unmet validation items fixed the same day)

[繁體中文](../quality-report.md)

Measured against the metrics of section 14 of the architecture plan on a programmatically synthesised test set. Data set and evaluation are reproducible:

```bash
uv run --project core python tools/gen_testset/gen_dataset.py OUT --lines 30 --seed 7
cd core && uv run python bench/eval_dataset.py OUT --md report.md --out report.json
```

## Data set

`tools/gen_testset/gen_dataset.py` produces:

- **450 scanned lines**: Traditional Chinese, Taiwanese household and land administration characters (謄、戶、籍、繳、釐 and so on), Simplified Chinese, Latin and digits, mixed Chinese–English, 30 lines each. Each line is generated at 150 / 200 / 300 dpi, drawn with the product's own FreeType + HarfBuzz renderer (10.5 or 12 pt), then given paper colour gradient, blur (σ 0–0.8), noise, 0–2 degrees skew with 60% probability and JPEG (quality 50–95) with 50% probability. Chinese fonts are Source Han Sans TC / SC and TW-Sung and TW-Kai; English uses 14 macOS system fonts (read locally only; the data set is not committed). Full-width and half-width punctuation are mixed.
- **3 native PDFs** (Source Han Sans TC, SC, TW-Sung; subset fonts embedded), 4 pages each: bookmarks, internal and external links, images, table lines, one page rotated 90 degrees.
- Each sample has annotations: text, font, size, colour, skew, quadrilateral of each character, ink bounding box and minimum bounding rectangle.

## Results

Three data sets: seed 7 (used during development), seed 2026 (phase 10 validation set; the first version missed two items here and its failures were looked at during fixing, so it no longer counts as unseen data), and seed 31415 (a new validation set generated after fixing and not used for tuning).

| Metric | Target | Seed 7 | Seed 2026 | Seed 31415 (new validation) | First version (7 / 2026) |
| --- | --- | --- | --- | --- | --- |
| OCR character error rate, 300 dpi, Trad. | ≤ 2% | 0.27% | 0.54% | 0.27% | 1.87% / **2.08%** |
| OCR character error rate, 300 dpi, Simp. | ≤ 2% | 0.00% | 0.00% | 0.00% | 0.00% / 0.00% |
| OCR character error rate, 300 dpi, Latin and digits | ≤ 1% | 0.00% | 0.08% | 0.24% | 0.00% / 0.08% |
| OCR character error rate, 150 dpi, all | ≤ 6% | 0.54% | 0.56% | 0.68% | 0.87% / 1.05% |
| Unflagged Traditional / Simplified swaps | 0 | 0 | 0 | 0 | 0 / 0 |
| Line box IoU (mean) | ≥ 0.9 | 0.903 | 0.905 | 0.905 | 0.903 / 0.905 |
| Latin font Top-1 | ≥ 70% | 100% | 96.7% | 96.7% | 93.3% / 83.3% |
| Latin font Top-5 | ≥ 92% | 100% | 96.7% | 96.7% | 93.3% / **86.7%** |
| Share of Chinese redraws with SSIM ≥ 0.9 | ≥ 85% | 93.1% | 87.2% | 93.2% | 85.7% / 85.3% |
| Pixels changed outside the edit | 0 | 0 | 0 | 0 | 0 / 0 |
| Bookmarks, links, images preserved | 100% | 100% | 100% | 100% | 100% / 100% |

Chinese redraws count only lines OCR read correctly. Lines where the first version missed 「、」 were not counted; after the fix they read correctly, raising the counted lines from 77 / 75 to 87 / 86. The newly counted lines are mostly household and land administration terms (short words separated by 「、」), which at first lowered the share to 81%, so font ranking and measurement were fixed together (see the table below).

Native PDF: all 18 number edits per set (including rotated pages) succeeded; comparing page by page after save as, 0 pixels changed outside the edit boxes, and bookmarks, links and image streams are byte-identical.

Other measurements (Apple M5 Pro): median OCR per line 36 ms; font index 942 fonts; a whole set evaluates in about 2 minutes. Font matching for Latin lines about 0.6–1.1 s (0.5–0.6 s per character); `tools/bench.py` added `match_latin_ms`.

### Drop in the Chinese redraw share (0.1.22 measurement, 2026-12-15)

Measured again with seed 7 before the 0.1.22 release, the share of Chinese redraws with SSIM ≥ 0.9 was 87.0% (93.1% in the table above), still within target. There were two causes:

1. **OCR cut Simplified lines into pieces (a defect, fixed).** Since 2026-12-03 a detected line is split where a blank is at least 0.7 × its ink height, to keep table cells without ruling lines apart. Simplified fonts draw 「、。，：」 at the left of their cell (「（」 at the right), so the blank beside them is 0.70–0.95 × the ink height: all 30 Simplified lines were cut, and 3 Traditional and household lines. The Chinese redraw compares only the piece whose text equals the reference, so these 33 lines were no longer counted: 54 counted lines instead of 87, with the same 6 below 0.9, which turned 93.1% into 88.9%. The character error rate was not affected (the evaluation joins the pieces). Fix: two neighbouring pieces that meet at a full-width mark (the first ends with 「、。，：；！？）」」 and the like, or the next starts with 「（「」 and the like) are read again as one line when the blank is under 1.3 × the ink height; a real cell gap (0.83 and up) plus the mark's own blank is still split.
2. **This machine's fonts (not a defect).** Since 2026-12-04 the font index also holds SimHei, SimSun and SimKai in `~/Library/Fonts`, and the open fonts shipped with the app (Noto CJK and others, `fonts/bundled`). They change the top 3 candidate fonts of two lines: zh-Hans_018 from 0.926 to 0.897 (with the Sim* fonts), zh-Hant_019 from 0.973 to 0.857 (with the bundled fonts). With the same fonts, the redraw gives the same results as on 12-02.

| Code | Fonts (indexed faces) | Lines counted | SSIM ≥ 0.9 |
| --- | --- | --- | --- |
| 12-02 (ff2882b) | 12-02 fonts (942) | 87 | 93.1% |
| 0.1.22 | 12-02 fonts (942) | 54 | 88.9% |
| 0.1.22 | plus Sim* (945) | 54 | 88.9% |
| 0.1.22 | plus Sim* and bundled fonts (962, the release measurement) | 54 | 87.0% |
| Fixed | 12-02 fonts (942) | 87 | 93.1% |
| Fixed | plus Sim* (945) | 87 | 92.0% |
| Fixed | plus Sim* and bundled fonts (962) | 87 | 90.8% |

With the fix every other target is still met. Latin text cut at wide word spaces (Courier, English words in Taiwanese CJK fonts; see the table below) was fixed at the same time; with both fixes the OCR character error rates and line box IoU are back to their 12-02 values, and the Chinese redraw (with the bundled fonts) is still 90.8%. Measured again with seed 7 before the 0.1.23 release (with the bundled fonts): every target met, Chinese redraw 90.8% (87 lines), image edits read back 99.3%, SSIM ≥ 0.9 94.0%. Measured again the same way before 0.1.24, which changed image text edits: every target met, CJK re-render 90.8%, image edits read back 100%, SSIM ≥ 0.9 94.7%. 0.1.25: SSIM ≥ 0.9 95.3%, the rest the same. 0.1.26, 0.1.27, 0.1.29, 0.1.30, 0.1.31 and 0.1.32: the same as 0.1.25; 0.1.32 also improved image edits at 150 dpi, SSIM ≥ 0.9 from 78.0% to 90.7% (median 0.952 to 0.974). 0.1.33, which changed how OCR lines are fed to the model: the same as 0.1.25. 0.1.34, which added new text and formulas: the same as 0.1.25. 0.1.35: the same as 0.1.25. 0.1.36, whose models have their denormal weights set to 0 (ADR 0011): the same as 0.1.25, and on CPU only the same as before the change. Measured again for 0.1.37 (Copy the page's own letters, Copy part, Rebuild page): the same as 0.1.25. 0.1.38 (turned scans, font-match and model caches): the same as 0.1.25. 0.1.39 (slim OpenCV): the same as 0.1.25; the slim OpenCV gives the wheel's results in all 46 checks on Mac and Windows. 0.1.40 (searchable PDFs, split into objects, rebuild fonts and preview): the same as 0.1.25. 0.1.41: the same as 0.1.25. 0.1.42: the same as 0.1.25. 0.1.43 (batch replace in images): the same as 0.1.25. 0.1.44 (personal word list, password-protected PDFs): the same as 0.1.25. 0.1.45 (corrected readings, record of corrections): the same as 0.1.25. 0.1.46: the same as 0.1.25. 0.1.47 (glyph library, the glyph library tool app): the same as 0.1.25. 0.1.48 (clipboard, letter spacing for copied letters, font files): the same as 0.1.25. 0.1.49 (where Paste puts a part, a scan's invisible text): the same as 0.1.25. 0.1.50 (Copy part: text over a scan pasted as text, lines taken with a cut when asked): the same as 0.1.25. 0.1.51 (text colour in the edit box, image lines redrawn whole no longer faded): the same as 0.1.25. 0.1.52 (the bundled typewriter font Courier Prime): the same as 0.1.25. 0.1.53 (colour of text in images): the same as 0.1.25. 0.1.54 (characters for a colour selected in the text read): the same as 0.1.25. 0.1.55 (right-click menus): the same as 0.1.25. 0.1.56 (a right-click menu in the PDF edit box): the same as 0.1.25. 0.1.57 (moving and deleting split objects, scratch folders of each core): the same as 0.1.25. 0.1.58 (the compare view, glyphs borrowed only from lines printed alike): the same as 0.1.25. 0.1.59 (Traditional / Simplified conversion): the same as 0.1.25. 0.1.60: the same as 0.1.25. 0.1.61 (vertical Chinese, text pushed on in a paragraph, new Han characters in blurred scans): image edits SSIM ≥ 0.9 up from 95.3% to 96.0%, the rest the same as 0.1.25. 0.1.62 (choosing and fitting the font of new characters in scans): the same as 0.1.61. 0.1.63 (table cells, characters the reading missed, checking the background of pictures): the same as 0.1.61. 0.1.64 (interface changes only): the same as 0.1.61. 0.1.65 (reading Japanese, Traditional and Simplified Chinese, ADR 0025): the same as 0.1.61; with the mobile recogniser one target is missed: 74 pixels changed outside one edited 150 dpi line of English and digits (the same in 0.1.64, not fixed yet). 0.1.66 (ink colour of borrowed characters, seldom used forms, blanks) and 0.1.67 (borrowing for lines hard to read and from pale stamps): the same as 0.1.61. 0.1.68 (character boxes put on their ink, size and sharpness of borrowed characters, reading a line again after an edit): every target met, reading and PDF figures unchanged; image edits at 300 dpi read back 100%, SSIM ≥ 0.9 up from 96.0% to 96.7%, at 150 dpi read back up from 96.7% to 97.3%, with one line of hairline English now refused; with the mobile recogniser the pixels changed outside edits went from 38 to 0. 0.1.69 (when to ask for a look after an edit, narrow characters in stacked labels): the same as 0.1.68. 0.1.70 (taking off the upper layer, telling seals and security patterns, broken digits): the same as 0.1.69. 0.1.71 (fixes for taking off the upper layer): the same as 0.1.70. 0.1.72 (more fixes for taking off the upper layer): the same as 0.1.71. 0.1.73 (characters that were not read, print under thick stamps, poor faxes): recognition and PDF text the same as 0.1.72; image edits read back the same, the median SSIM at 150 dpi slightly higher (server recogniser 0.9744 → 0.9751), still no pixel changed outside the edits. 0.1.74 (shapes that stand for several letters, letters that stay keep their shape): the same as 0.1.73. 0.1.75 (words with several shapes of joined letters): the same as 0.1.74. 0.1.76 (letter spacing kept after a change, the check after a cut and paste): the same as 0.1.75. The mobile recogniser that Windows computers without AVX2 now use (CPU only): every target met, Simplified 300 dpi CER 0.98%, 150 dpi 0.93%, image edits read back 99.3%. The results table above is the 12-02 measurement and is left as it was.

### Image edits (added 2026-12-03)

Every scan sample also has the ideal result of "change one number (or one word when there is no number)": the same line drawn with the new text under exactly the same paper colour, skew, blur, noise and JPEG (`scans_edit/`; the existing scan files are byte-for-byte unchanged by the addition). The evaluation follows the app's own RPC flow: open, whole-page OCR, change the value in the OCR text, top 3 of `fonts.match`, `raster.commit`, save as PNG. Targets were set before the first measurement.

| Metric (seed 31415, 150 edits each) | Target | Whole-line redraw (before) | Now |
| --- | --- | --- | --- |
| 300 dpi: re-OCR reads the new value and not the old | ≥ 95% | 98.0% | 98.7% |
| 300 dpi: edited spot vs ideal SSIM ≥ 0.9 | ≥ 85% | 43.3% | 94.0% |
| Pixels changed outside the edited line | 0 | 1,215 | 0 |
| 150 dpi: read-back / SSIM ≥ 0.9 (no target) | — | 87.3% / 34.0% | 94.0% / 69.3% |

How edits are done (ADR 0002): only changed characters are touched; with the same character count they are put back one by one (positions from the ink, not OCR boxes), colour, blur and baseline measured from the old character, size and width calibrated on same-class characters in the line; new characters are multiply-blended with the grain of the paper; textured paper repaired by copying; no editing under stamps.

### New Han characters in blurred scans (2026-12-23)

`core/bench/eval_new_characters.py`: 7 fonts × 150/200/300 dpi × blur σ 0.3–1.5, 84 pages with 504 lines of made-up text; one character replaced or two put in, compared with the same page had it been written that way. Only lines that OCR read without an error are edited: all 389 horizontal ones, and 338 of 359 vertical ones, the same before and after. "Borrowed": the new characters are taken from elsewhere on the page; otherwise the font draws them. The values are ratios to the ideal result, 1 being equal (median, 10th to 90th percentile in brackets).

| At the new characters | Before | After |
| --- | --- | --- |
| Horizontal, steepness of edges, all | 1.16 (0.96–1.82) | 1.02 (0.89–1.10) |
| Horizontal, steepness of edges, σ 1.5 | 1.76 (1.24–2.31) | 1.02 (0.91–1.09) |
| Horizontal, darkest ink, σ 1.5 | 1.20 (0.99–1.47) | 0.99 (0.88–1.05) |
| Horizontal, ink of the whole character, σ 1.5 | 1.11 (0.95–1.22) | 1.10 (0.87–1.25) |
| Horizontal, similarity (SSIM), σ 1.5 | 0.80 (0.61–0.91) | 0.88 (0.69–0.96) |
| Horizontal, borrowed, darkest ink, all | 1.02 (0.91–1.35) | 0.99 (0.94–1.05) |
| Vertical, steepness of edges, all | 0.99 (0.86–1.12) | 1.02 (0.88–1.11) |
| Vertical, borrowed, darkest ink, all | 1.07 (0.96–1.29) | 1.00 (0.94–1.06) |

Causes: the softness of Han characters was limited (0.25 px), and softness and ink came from the font fit, which trades softness for stroke weight; both are now measured on the old characters of the line. Grain was measured in the old strokes, where blurred edges pass for grain. Old characters moved along by an insertion had the cores of their strokes cut off at the line's average ink, which faded them. Borrowed characters were drawn at full ink, which soft or thin strokes never reach. Not improved is the ink of the whole character: where the font's strokes are heavier or lighter than the print's, it can still be off by about a fifth.

Image edits on the standard data set (seed 7): at 300 dpi read back 100% as before, SSIM ≥ 0.9 up from 95.3% to 96.0%; at 150 dpi read back 96.7% as before, SSIM ≥ 0.9 up from 90.7% to 91.3%; no pixel changed outside the edited line in either.

### The right font for new characters (2026-12-24)

The font of new characters used to be chosen by comparing a whole line at once. In a long line with wide spacing every character is a little off its place, and there a Song face with its thin strokes was "less wrong" than the right one: forms set in Kai got new characters in Song or Hei. Now each Chinese character is also laid on its own best place, and fonts that are plainly not alike go behind the others (`shape_error` in `render/inverse.py`); a font that meets the line as a whole three times worse than the best one is not put first for its characters alone.

| | Before | After |
| --- | --- | --- |
| Made-up pages (120 lines in Song, Kai, Hei): right class | 92 | 119 |
| A scanned form in Kai (26 lines, a private file): right class | 16 | 26 |
| SSIM of new characters to the ideal result, mean of 115 lines | 0.862 | 0.864 (no line worse by 0.03 or more) |

Fitting changed in three ways: the text no longer slides on to the next row or off the picture, dirt beside a line and the sides of small cells no longer make the letters larger, and wide spacing ("金　額") is measured. On a very blurred fax, 18 of 121 lines were laid beside their place, now about 8; **a line that was misread can still be drawn in a wrong size, so look at the preview before applying**.

### Measurement method

- **Character error rate**: edit distance ÷ reference characters. Spaces are ignored (OCR does not output spaces across writing systems; layout handles them). Differences in full / half width punctuation and Latin case are folded first and counted separately so real wrong characters are not hidden (section 14 point 5). "Trad." includes both Traditional Chinese and household / land administration categories.
- **Traditional / Simplified swaps**: Traditional characters read as the corresponding Simplified (or reverse) that the app would not flag. Lines are grouped by writing system and resolution into "pages" of ten, like deciding the document writing system of one scanned page (same rule as the server). Characters common in both (台、后、乾) do not count. Flagged ones are counted separately (seeds 7 / 2026 / 31415: 25 / 15 / 24); the user sees an underline and candidates. With one line per image, where the writing system cannot be determined, unflagged ones are 14 / 8 / 5 (see limitations below).
- **Line box IoU**: IoU between OCR line quadrilateral (the whole line when split into segments) and the minimum bounding rectangle of the ink; skewed lines compared with skewed boxes.
- **Latin fonts**: the product's real flow (OCR character boxes, alignment to word gaps, comparison of all installed fonts). Fonts of identical design count as one class (Helvetica / Arial / Arial Unicode MS, Times / Times New Roman and so on).
- **Chinese redraw similarity**: the top 3 fonts are fitted by inverse rendering, the closest reproduction redrawn and compared to the original by SSIM; both sides first smoothed with σ=1 (comparing strokes, not scan noise the renderer does not reproduce; unsmoothed: median 0.926, share ≥ 0.9 is 72.7%). Only correctly read lines are counted; misread lines are already in the error rate.

## Problems fixed in this phase using the data sets

| Problem | Cause | Fix | Effect (seed 7) |
| --- | --- | --- | --- |
| Many 「、」 missed | PP-OCRv5 misses the centred 「、」 of Taiwanese fonts in large clear crops (46 of 56 missed at 300 dpi) | Lines ≥ 36 px high are also recognised at half size; used when more confident, or when the text is the same plus punctuation, but never when it reads a character into the other writing system | Trad. 300 dpi 5.6% → 1.9% |
| 謄 read as 騰 | Model confusion (known from Spike C) | Small lexicon: non-words such as 「騰本」「騰寫」 are changed to 謄, keeping the flag and original reading | |
| Swaps in single-line images unflagged | No flag when evidence of document writing system is insufficient | When one line has both Traditional-only and Simplified-only characters, flag the minority (both if equal) | Unflagged single lines 13 → 12 (the rest are whole segments read as Simplified) |
| Line boxes too large | The detection model deliberately expands boxes (DB unclip) | Tighten line boxes to the ink inside (ignoring underlines and table lines, threshold slightly darker than Otsu to exclude blur halo) | IoU 0.79 → 0.90 |
| Wrong size fit on skewed lines | Ink height measured without removing skew; long lines at 2 degrees overestimated by 30% | Measure perpendicular to the baseline | Chinese redraw pass 73% → 84% |
| Fit stuck in local minima | Objective very steep, coarse search step too large | Estimate the start from line width ratio, fine search around the best start | 84% → 86%; fitting also faster (261 → 216 ms) |
| Correct Latin font dropped | Level 2 quick comparison took only 3 Latin characters | Take 5 | Top-5 87% → 93% |
| Damaged PDF froze the core | An extra ")" in the content stream kept the tokenizer from advancing | Skip extra delimiters; pages that cannot be parsed can be shown but not edited | Fuzzing 600 damaged files: no crash, no hang |
| OCR of image documents differed from in-program results | MuPDF does not list embedded images for image documents, so OCR rendered at 300/72 (about 3× upscaling) | Use the image's own pixel width | Widely spaced words, leading symbols and column gaps no longer lost |
| Adjacent table columns read as one line | The detector merges columns without ruling lines | Split at blanks ≥ 0.7 × ink height; evenly spaced words not split; distant single Han characters of a row merged; a full-width mark's own blank is not split (added after 0.1.22, see "Drop in the Chinese redraw share" above); nor is a wide word space under 1.1 × the ink height beside a Latin letter, around a lone dash or after a currency sign (Courier's is a whole cell, the Latin space of Taiwanese CJK fonts about as wide: 0.71–0.92) | |
| Word-exported PDFs not editable, digits overlapping | Simple TrueType fonts without ToUnicode; unused characters in the subset have width 0 | Find characters from /Encoding and the (3,1) cmap; write actual widths and update MuPDF's font cache | |
| 「、」 still missed, 「。」 read as 「·」 | Greedy CTC decoding chose blank at 「、」 (model gave 「、」 0.1–0.5 probability); centred 「。」 of Taiwanese fonts resembles 「·」 | Restore punctuation where a spacing in the line is a full cell wider than character spacing and probability of 「、。，」 there is ≥ 0.1 (max over both sizes); change 「·」 after a Han character to 「。」 when probability of 「。」 ≥ 0.25. Restored characters flagged low confidence with original reading | Trad. 300 dpi 1.87% → 0.27% (2026: 2.08% → 0.54%) |
| Wrong font ranking for lines with restored 「、」 | Level 4 ranked by mask residual; after blur the thin horizontals of Ming vanish and Hei gets smaller mask residual | Rank by grayscale reproduction error after fitting; font matching ignores punctuation | |
| Size fit of household lines 16% too large | Centred 「、：」 taken as baseline and height samples, giving a false 0.6 degree skew | Full-width punctuation excluded from baseline, punctuation from height | Chinese redraw (2026) 81% → 87% |
| Latin fonts Didot, Palatino missed | Hairlines of high-contrast fonts break after scanning, no blank columns between letters, crops span two letters; level 2 samples often one letter five times | Compare Latin lines by whole words (font's own spacing, scaled to measured height, deskewed, blurred like the image); sample different letters; no x-height filter for Latin lines | Top-5 86.7% → 96.7% (2026) |
| OCR-corrected characters made RPC replies fail | The protocol allowed only `low_confidence` and `cross_script` flags; the lexicon correction `lexicon` failed validation | Add `lexicon` and `restored_punctuation` to the protocol | A bug of the first version, found during fixing |

## Limitations

- All three data sets pass, but each has only 30 Latin font lines, so one line is 3.3 percentage points; remaining errors are Baskerville recognised as Times New Roman (similar design) and one blurred Didot line.
- Remaining Traditional Chinese errors are mainly at 150 / 200 dpi: 謄、戶、繳 read as the corresponding Simplified (all flagged; the user sees candidates). The real improvement is fine-tuning the recognition model with Taiwanese glyph data (version 2, needs training data).
- Restored punctuation relies on the model's own probability; a line with no punctuation there and just unusually wide spacing would gain one if the model also gives punctuation a non-low probability there (flagged low confidence). Error rates on the three data sets show it did not happen.
- **Single-line images**: with only one or two characters to determine the writing system, a whole segment read into the other system cannot be detected automatically; ordinary documents with several lines are unaffected.
- This report covers only synthetic data. The end-to-end acceptance with real scans required by section 14 needs self-made or licensed documents from the project owner (see `docs/release-checklist.md`).

## Fuzz testing

`core/tests/test_fuzz.py` (40 cases in each local check): random byte flips, truncation, zeroed blocks and duplicated fragments of native PDFs, then open, render, click and search; it must refuse or open normally without crashing or hanging. Before release it is run once with 600 samples.
