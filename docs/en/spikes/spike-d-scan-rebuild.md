# Spike D: taking a scanned page apart into objects and rebuilding it as PDF and SVG

[繁體中文](../../spikes/spike-d-scan-rebuild.md)

Date: 2026-12-15 · Environment: Apple M5 Pro, macOS (Darwin 27.2), Python 3.12.16, PyMuPDF (the version core pins)

## Conclusion

**It works, and most of it is code the product already has.** OCR, font matching, inverse rendering, background repair and seal detection together turn a scanned page into "a background plus one object per run of text", written out as layered PDF and SVG.

- **Pixel objects are lossless.** Each run of text is cut from the scan with an alpha channel computed against the repaired background, so background plus objects gives the scan back (composited in numpy: PSNR 47–57 dB, text areas within 2.3 gray levels on average). In a PDF viewer the difference equals that of the control, the scan's own crops laid back over it unchanged. What is left is the renderer's resampling; it cannot be seen.
- **Font objects come close on the synthetic pages, not yet on a real document.** On the synthetic pages the error at 72 and 144 dpi matches the control (quote 29.99 dB, control 29.67 dB). A real document (the macOS Traditional Chinese licence, set in PingFang TC) reaches only 17.4 dB. Each of its 43 runs chooses its own font, and only about half get the right family, so some lines look like a Hei face and others like a Song face.
- **A rebuilt font PDF can be edited with ReGlyph itself.** `reglyph edit --verify` changed the amount on the quote and on the English letter, and the check found that only the edited lines changed.
- **The text can be searched and copied.** The text extracted from both PDFs matches the OCR (no difference on the synthetic pages, 0.11% on the licence), and a second OCR pass reads it back.

Three things come before a product feature:

1. **One font per style, per page.** Today each run chooses its own font; short runs (a two-character table header) and long documents get it wrong most. Lines of the same style should be grouped and given one font together, with only size and position measured per line; runs that still fit poorly become pixel objects. This is also much faster (now 0.7–1.8 s per run).
2. **Layout analysis.** OCR read the English letter's logo as "•", and the logo was also taken for a blue seal. It happened to stay in the background, but images, logos and tables have to be told apart before text is handled.
3. **An existing product bug (separate from this feature, but it affects it).** ReGlyph treats a page that is "a scanned image plus an invisible OCR text layer" as a native text page. `reglyph edit` on such a page changes only the invisible text: the image on screen stays the same, and the edit is reported as done. Every "searchable scan" from Acrobat, ScanSnap and the like is built this way, so this is a bug today and should be fixed on its own.

## What was done

| Where | What |
| --- | --- |
| `tools/gen_testset/gen_spike_d.py` | Three synthetic scanned pages with ground truth (text, font, size and colour of every line): a Traditional Chinese quote (title, table, a red seal printed over text), an English letter (Times / Helvetica, a coloured logo), and a payment notice in blue Song / Kai on patterned paper. Drawn with the product's own renderer, then tilted, blurred, given grain and JPEG-compressed |
| `core/bench/spike_d_rebuild.py` | Takes a page apart, rebuilds it and writes a measurement report (next section) |

### Steps

1. **Objects.** OCR finds the text lines. The recogniser often drops the space where Chinese meets Latin text ("戶號 0912" is read as "戶號0912"), so spaces are put back from blank ink columns, and lines are cut into separate objects at very wide gaps (a full-width space, a tab stop). Each run is fitted with the product's font matching and inverse rendering (font, size, width, tracking, tilt, colour) **on the image with seal ink made transparent** (otherwise the seal counts as part of the glyphs). Seals are found by colour.
2. **Background.** The product's repair code erases each run. Table rules, images and paper texture stay in the background. A seal printed over text stays there together with the text under it: separating the two would mean repainting one of them.
3. **Two objects per run:**
   - **pixels**: cut from the scan, with alpha = how far each pixel is from the background and the colour worked back from it, so `a × C + (1 − a) × background = scan`;
   - **font**: the text drawn with the fitted font and parameters, each character where the renderer placed it (TJ adjustments in PDF).
4. **Outputs:**
   - `*-pixels.pdf`: background + pixel objects + invisible text (searchable, copyable);
   - `*-font.pdf`: background + real text, fonts embedded as subsets. Where a font's licence forbids embedding, the pixel object is used instead (did not happen here);
   - `*.svg`: Inkscape layers Background / Seals / Text (pixels) / Text (font, hidden). Text is `<text>` with the font subset embedded in base64.

### How it was measured

- **Control**: the scan as a one-image PDF, and a second PDF with the scan's own crops laid back over it at the objects' places. The difference between the two, drawn by the same renderer at the same zoom, is the renderer's own resampling error. A rebuild is compared with the control to tell whether any extra error comes from the rebuild.
- Zoom: 72 dpi (100%), 144 dpi (200%) and the scan's own resolution.
- Text: character error rate of the PDF's extracted text against the OCR, and of a second OCR pass over the rebuilt page.

## Measurements

Test pages:

| Page | Size | Content | Runs |
| --- | --- | --- | --- |
| Quote | 1750×1417, 300 dpi, JPEG 85, tilt 0.6° | Traditional Chinese, Source Han Sans / TW-Sung, a table, a red seal over two lines | 19 |
| Letter | 1750×1250, 300 dpi, PNG, tilt −0.4° | Times, Helvetica, a blue logo | 8 |
| Textured | 1500×833, 300 dpi, JPEG 80 | Blue TW-Sung / TW-Kai on woven paper | 5 |
| Licence | 1700×2200, 200 dpi, JPEG 85, tilt 0.3° | Page 1 of the macOS Traditional Chinese software licence (PingFang TC), rasterised and degraded | 43 |

### Appearance: against the scan in a viewer (144 dpi, whole-page PSNR, higher is better)

| Page | Control | Pixels PDF | Font PDF | Pixel objects composited in numpy |
| --- | --- | --- | --- | --- |
| Quote | 29.67 dB | 29.56 dB | 29.99 dB | 56.84 dB |
| Letter | 30.90 dB | 30.80 dB | 31.15 dB | 56.93 dB |
| Textured | 33.23 dB | 33.12 dB | 31.65 dB | 47.01 dB |
| Licence | 25.21 dB | 25.38 dB | **17.43 dB** | 51.76 dB |

At 72 dpi the picture is the same: the pixels PDF and the control differ by less than 0.1 gray level in whole-page mean error.

### Text and fonts

| Page | Extracted text CER | Second OCR CER (pixels / font) | Runs with the right font | Mean size error |
| --- | --- | --- | --- | --- |
| Quote | 0 | 0 / 0 | 15 / 19 | 0.17 pt |
| Letter | 0 | 0 / 0 | 6 / 7 (and the logo read as "•") | 0.23 pt |
| Textured | 0 | 0 / 1.7% | 4 / 5 | 0.08 pt |
| Licence | 0.11% | 0.62% / 0.84% | about 21 / 43 | — |

"Right" means the same design: Noto Sans CJK and Source Han Sans, or TW-Sung and the digits of TW-Sung-Ext-B, count as one. Wrong choices:

- The quote's table headers "數量" and "金額" got SimSun (should be TW-Sung): two characters carry too little to compare.
- "（未稅）" got Source Han Sans Medium (should be Regular).
- The letter's "Accounts Department" got InaiMathi (should be Helvetica).
- The licence: all body text should be PingFang TC Regular. Only 21 runs got PingFang TC / HK; the rest include SimSun 8, SimHei 5 and Noto Sans CJK 4, with mixed weights.

### Speed and size

| Page | OCR | Font fitting | Erasing | Writing | Total |
| --- | --- | --- | --- | --- | --- |
| Quote | 0.6 s | 13.5 s | 0.3 s | 18.3 s | 32.8 s |
| Letter | 0.7 s | 10.7 s | 0.2 s | 1.2 s | 12.7 s |
| Textured | 0.3 s | 5.0 s | 0.1 s | 8.6 s | 14.0 s |
| Licence | 2.5 s | 76.3 s | 1.0 s | 13.0 s | 92.8 s |

Most of the writing time is loading a whole CJK font file to make a subset (seconds each); the spike now does that once per font. The outputs are larger than the input: the quote's 292 KB JPEG becomes a 3.0 MB pixels PDF, a 2.5 MB font PDF and an 8.4 MB SVG, because the background is stored as lossless PNG. A background JPEG at the scan's own quality would bring them close to the original size.

## Findings

1. **Pixel objects are lossless**; the only remaining error is the viewer's resampling. MuPDF resamples an image whenever it does not land exactly on the pixel grid, even an unchanged crop (the control). `insert_image` writes coordinates to 5 decimals, so small images almost always land a hair off; placing them under a `cm` in pixel units resamples as well. Appearance is not affected, but measurements need the control instead of a pixel-by-pixel comparison with the scan.
2. **Font objects are as good as the font choice.** Size (within 0.1–0.2 pt), position, colour and tilt are accurate. The trouble is that each run chooses its own font: a short run carries too little information, and in a long document one paragraph ends up mixing Hei and Song faces.
3. **Dropped spaces must be put back.** When the space between Chinese and Latin text is missing, the fit squeezes or stretches the whole line to cover the gap and can choose the wrong font ("統一編號53712849" got SimSun; with the space back it got the right one). The spike decides from the width of blank ink: real spaces measured ≥ 0.28 line heights, false ones ≤ 0.24, and the threshold is 0.26, a narrow margin. Comparing with the spacing the fitted font would give is more reliable.
4. **Seals have to be removed before fitting.** Without that, the line under the seal was fitted at 20 pt (it is 10.5 pt) and its first two characters landed off the page. Fitting on the image the OCR reads (seal ink made transparent) fixed it.
5. **Graphics that are not text are taken for text or seals.** The letter's blue logo was read as "•", given a 67 pt font, and also taken for a blue seal. This needs layout analysis.
6. **What OCR misses stays in the background.** A lone "1" in the quote's table was not detected, so it stayed in the background: the page looks right, but that character is not an object and cannot be edited or found.
7. **Table rules stay in the background** (the repair code already protects long horizontal and vertical lines), which is right for both forms. They are not turned into vector lines yet.
8. **On patterned paper the repair is invisible only while the objects cover it.** The background alone shows lighter patches where text was erased (background alone against the scan: 32 gray levels in text areas). If users can later move or delete objects, these will show.
9. **SVG works.** Opened with WebKit (Quick Look), both text layers draw correctly and the embedded font subsets are used. The files are large (4–18 MB) because images and fonts are embedded in base64.
10. **Existing bug: the invisible text of a searchable scan is edited directly** (conclusion, point 3). `reglyph edit` on the pixels PDF reported "ok", but it only changed the invisible text: the page still shows the old amount, while search and copy now give the new one.

## Recommendations

1. **Fix the existing bug first.** On a page that is "a full-page image plus invisible text", an edit should go through image editing, or at least refuse to change only the invisible text (`document/opener.py` currently treats such pages as native text).
2. **First product step: a layered PDF (pixel objects + searchable text).** Lowest risk: it looks exactly like the scan, the text can be searched, and every run of text is an object that can be moved or deleted. Store the background as JPEG to keep files small.
3. **Second step: font objects**, with style grouping and one font per style per page (or document), and a confidence threshold: a run with fit error above about 0.25, or one whose style group disagrees on the font, becomes a pixel object.
4. **Third step: layout analysis and more formats.** Separate images, logos and tables; turn table rules into vectors; then consider PSD, PPTX and DOCX.
5. **SVG should not be the main format.** It suits further editing in design software, but the files are large and it has no notion of pages.

## Not covered

- **Real scans**: the licence is a rasterised PDF with degradation, not a scan or a phone photo; curved pages, shadows and low resolutions (below 150 dpi) were not tried.
- **A seal not over text**: the code that makes it a separate object exists, but every seal on the test pages lay over text (and so did the logo), so it never ran.
- **Vertical text**: OCR does not support it yet; vertical lines are skipped.
- **Pixels in place of a font whose licence forbids embedding**: the code exists, but every font here allowed embedding, so it never ran.
- **Other viewers**: measurements use MuPDF; the SVG was only viewed with WebKit. Acrobat, Preview, Inkscape and Illustrator were not tried.
- **Windows**: not run on Windows.

## How to reproduce

```bash
uv run --project core python tools/gen_testset/gen_spike_d.py /tmp/spiked/in
uv run --project core python core/bench/spike_d_rebuild.py /tmp/spiked/in/quote.jpg /tmp/spiked/out --truth /tmp/spiked/in/quote.json
uv run --project core python core/bench/spike_d_rebuild.py /tmp/spiked/in/letter.png /tmp/spiked/out --truth /tmp/spiked/in/letter.json
uv run --project core python core/bench/spike_d_rebuild.py /tmp/spiked/in/textured.jpg /tmp/spiked/out --truth /tmp/spiked/in/textured.json
```

This needs the OCR models, the local font index (`fonts.sqlite`, built when the app first starts, or by adding `--rebuild-fonts` to `reglyph find` or `reglyph edit`) and the test fonts (see [`docs/dependencies.md`](../../dependencies.md)). Each page takes about 15–35 s and opens no window. The output folder holds every output, difference heat maps (`*-diff.png`) and `*-report.json`. The licence page is page 1 of `/Library/Documentation/License.lpdf/Contents/Resources/zh_TW.lproj/License.pdf` rasterised at 200 dpi and degraded, run with `--dpi 200`; the system document is used on this machine only and not distributed.
