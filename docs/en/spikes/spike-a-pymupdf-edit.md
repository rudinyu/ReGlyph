# Spike A: shortest path for changing a number in a native PDF with PyMuPDF

[繁體中文](../../spikes/spike-a-pymupdf-edit.md)

Date: 2026-12-01 · Environment: Apple M5 Pro, macOS (Darwin 27.2), Python 3.12.16, PyMuPDF 2.2 / MuPDF 1.28.6

## Conclusion

**The shortest path works and the overall architecture need not change, but the editing flow of section 4 needs 4 more rules.** The flow: click coordinates → get character, glyph ID, font, size and colour → rewrite the 1–2 bytes of that character in the content stream → save as a new file. Both common embeddings work: TrueType simple font subsets and CID-keyed CFF / Identity-H subsets. Tests confirm the new text after export can be extracted by two different parsers, and pixels outside the modified glyph show 0 changes under both renderers.

Latency is far below the budgets of sections 10 and 14. Click to editable is 97 ms at worst (cold), budget 150 ms. Edit plus local preview is about 4 ms, budget 50 ms.

The 4 rules to add:

1. Subset new fonts with fontTools, and check that subsetting really succeeded.
2. Judge "glyph exists" by outlines, not only cmap or ToUnicode.
3. The /W array of a newly embedded CID font must use the same numbering as the content stream.
4. When widths change, compensate with TJ spacing so later glyphs in the same operator stay put.

## What was built

| File | Content |
| --- | --- |
| `core/pyproject.toml` | uv project, Python 3.12 locked, package name `reglyph_core` |
| `core/src/reglyph_core/model.py` | The parts of section 9's data structures Spike A needs: `Quad`, `FontRef`, `TextStyle`, `HitResult`, `EditResult` and so on |
| `core/src/reglyph_core/document/pdf/content_stream.py` | Content stream tokenizer handling literal string escapes, hex strings, `TJ` arrays, inline images, `q` / `Q` and `Tf` state, returning the exact byte range of every string operand |
| `core/src/reglyph_core/document/pdf/font_codec.py` | Font encoding: code length, ToUnicode parsing, /W and /Widths, glyph outline checks using the embedded font program; supports OTF, TTF and bare CFF |
| `core/src/reglyph_core/document/pdf/mupdf_backend.py` | `PdfDocument`: `hit_test`, `replace_char`, `render_clip`, `save_as` (refuses overwriting the original) |
| `tools/gen_testset/gen_spike_a.py` | Synthetic test PDFs and JSON annotations (quadrilateral per character, user space) |
| `core/tests/` | 38 pytest tests |
| `core/bench/bench_spike_a.py` | Performance measurement |
| `docs/dependencies.md` | Dependency and license list |

### Editing method

1. `page.get_texttrace()` finds the character at the click and gets Unicode, glyph ID, font, size, colour space and colour.
2. The tokenizer lists all text-showing strings of the page in drawing order, split into per-character slots by the font's code length. The Nth texttrace character is the Nth slot. If the totals disagree (for example text inside a Form XObject) editing is refused outright, without guessing. Matching also checks character by character with ToUnicode.
3. Look up the new character's code via ToUnicode, then confirm with fontTools that the glyph in the embedded font program **really has an outline**.
4. Compare old and new widths. A wider glyph reports `OVERFLOW` without applying; a missing one reports `MISSING_GLYPH`.
5. Replace only that string operand's bytes, keeping the literal or hex form, then call `update_stream`.
6. `save_as`: `garbage=3, deflate=True`, **no re-subsetting**; original fonts and image streams stay as they were.

Redaction is not used anywhere.

## Test results: all 38 pass

```bash
cd core && uv run pytest -q
```

| Check | TrueType simple font | CFF Identity-H |
| --- | --- | --- |
| Clicking digits, Chinese, Latin letters, symbols returns the right character, font, size (12 pt), colour | Pass | Pass |
| Simplified line not converted to Traditional, uses SC font | Pass | Pass |
| `12,345.67` → `12,545.67`; both PyMuPDF and pdfium extract new text, old gone | Pass | Pass |
| New glyph has the same ID as the existing "5" on the page; no font resource added | Pass | Pass |
| Unmodified areas 0 pixels changed at 144 dpi (MuPDF and pdfium, allowing 2 px anti-aliasing outside the edited glyph box) | Pass | Pass |
| Rendering and content stream bytes of other pages identical | Pass | Pass |
| Only bytes within the changed string operand differ in the content stream | Pass | Pass |
| Image streams and font program bytes identical | Pass | Pass |
| Missing glyph in subset ("9") reports `MISSING_GLYPH`, document unchanged | N/A (see finding 5) | Pass |
| No false positive when the subset keeps empty glyph slots | — | Pass |
| Wider glyph (「金」 1000 vs "3" 555 units) reports `OVERFLOW`, width difference 5.34 pt, not applied | — | Pass |
| Overwriting the original refused | Pass | Pass |

Plus 8 unit tests of the tokenizer and ToUnicode parsing.

## Measurements

```bash
cd core && uv run python bench/bench_spike_a.py
```

| Item | TrueType simple | CFF Identity-H | Architecture budget |
| --- | --- | --- | --- |
| Open | 1.1 ms | 0.7 ms | — |
| Click (cold: first page index and font program load) | 13 ms | 97 ms | Click to editable < 150 ms |
| Click (warm) p50 / p95 | 0.52 / 0.58 ms | 0.62 / 0.72 ms | — |
| Click + edit + redraw the line (192 dpi) p50 / p95 | 2.7 / 3.2 ms | 3.9 / 4.3 ms | Preview < 50 ms (native) |
| Save as (3 pages) | 0.7 ms | 1.1 ms | — |
| 300 pages: open / cold click on page 300 / edit / save as | 0.8 / 11 / 0.3 / 15 ms | 1.1 / 92 / 0.4 / 137 ms | — |
| Resident memory increase after open + edit, 300 pages | about 0 MB | +15 MB | 300 pages < 1.5 GB |

- Cold click time is mostly fontTools loading the embedded font program. The test CFF subset keeps about 65,000 empty slots to make CID equal GID, larger than usual. Real documents should be faster, and fonts can be preloaded in the background after opening.
- Whole page rendering (144 dpi, 1190×1684) median about 6 ms, first about 10 ms. But test pages are sparse and not representative; whole page performance is left to Spike B on real documents.

## Findings

1. **MuPDF 1.28.6's `subset_fonts()` cannot subset Source Han Sans TC.** It prints `Reserved charstring byte c=0x0` and silently embeds the whole font, making a 3-page test file 14 MB. Source Han Sans SC in the same document subsets fine. This directly affects step 4 of section 4, "embed a new subset for the new text".
2. **When PyMuPDF inserts a CID-keyed CFF font with CID ≠ GID, the /W array is keyed by GID while the content stream uses CID.** The width table is misaligned and texttrace reports zero-width boxes. The generator solved it by subsetting with fontTools and `retain_gids`. Embedding fill subsets with PyMuPDF would hit the same problem.
3. **ToUnicode one-to-many.** ToUnicode produced by PyMuPDF maps space to U+00A0 and hyphen to U+2011, because it takes the first matching code point when reversing the font cmap. Real PDFs often have similar mappings. Extracted, "A-2025" becomes "A‑2025".
4. **Subsets may keep empty glyph slots.** Both MuPDF's TrueType subsetting and fontTools' `retain_gids` leave slots without outlines, so "cmap or ToUnicode has the character" is not "the glyph exists". Currently judged by outline bounds, with tests.
5. **ReportLab's first subset always contains all ASCII glyphs**, so any digit can be changed in such documents. Whether glyphs are missing depends entirely on the producing tool; check each file, never assume.
6. **Width changes push later glyphs in the same operator.** Digits in both test fonts are equal width so no shift occurred. With proportional digits (many Western fonts), following characters in the same `Tj` move.
7. **Global order correspondence between texttrace and content stream** is reliable for page-level content but does not enter Form XObjects. On mismatch editing is currently refused rather than editing the wrong character.
8. **PyMuPDF 2.x always installs onnxruntime** (about 81 MB), plus networkx, pyyaml, tabulate, psutil. Licenses are compatible and onnxruntime is needed for OCR anyway, but both versions must be locked together. PyMuPDF itself is about 105 MB uncompressed.

## Does the architecture need changes

The overall architecture stays: PyMuPDF as the only PDF engine, no redaction, only operand bytes changed — all verified. The following recommendations were written into `docs/architecture-plan.md` on 2026-12-01 (section 4 steps 2–5, section 10, section 15):

| Place | Recommendation | Basis |
| --- | --- | --- |
| Section 4 step 3 | "Glyph exists" becomes three conditions: reverse lookup via ToUnicode or cmap, slot exists, and has an outline | Finding 4 |
| Section 4 step 4 | Always produce new subsets with fontTools, not MuPDF's `subset_fonts()`; check BaseFont prefix, file size and /W consistency after embedding; use `retain_gids` for CID fonts or write a CID-keyed /W yourself | Findings 1, 2 |
| Section 4 step 5 | When widths change, insert compensation (−Δ×1000 / size) in the `TJ` array after modified glyphs so later ones stay; also the basis of "keep font size" | Finding 6 |
| Section 4 step 2 | Own content stream interpreter (tracking `Tc` / `Tw` / `Tz` / `Ts`, `Tm`, recursing into Form XObjects), not relying only on texttrace global order | Finding 7 |
| Sections 6, 10 (find / replace and `find`) | Normalise compatibility characters such as U+00A0, U+2011 before matching, for matching only, without changing stored text | Finding 3 |
| Section 15 installer size | Note that PyMuPDF 2.x brings onnxruntime, shared with OCR, versions locked together | Finding 8 |

## Not yet covered

- **Real documents**: section 18 asks for verification on 20 real Chinese PDFs; only synthetic files were used. Real documents need to be provided or licensed by you; this is the next gap to close.
- **Encodings and font types**: text in Form XObjects, Type 3 fonts, non-Identity CMaps (e.g. UniCNS-UCS2-H), files without ToUnicode, vertical text, rotated pages. Coordinate conversion uses `transformation_matrix` but rotated pages were not tested.
- **Edit scope**: multiple characters at once, edits across operators, embedding a local fill subset on missing glyphs.
- **Saving and structure**: incremental save of signed documents, ActualText sync of Tagged PDF.
- **Platform**: Windows not tested.

## Reproducing

```bash
brew install uv
uv python install 3.12
cd core && uv sync
uv run pytest -q
uv run python bench/bench_spike_a.py
```

Test fonts are read from `~/Library/Fonts` by default (needs Source Han Sans TC / SC Regular and TW-Sung); another directory can be set with `REGLYPH_TEST_FONT_DIR`; tests skip automatically when fonts are missing. Generated PDFs go only to pytest temporary directories and are not committed.
