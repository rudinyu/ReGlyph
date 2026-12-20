# Glyph library: design, program flow and code walkthrough

[繁體中文](../glyph-library.md) | Decision: [ADR 0019](adr/0019-glyph-library.md), [ADR 0020 (font files)](adr/0020-personal-fonts.md) | Plan: personal data plan B1 and B2 (Traditional Chinese, `docs/personal-data-plan.md`)

Status: implemented 2026-12-20.

## 1. Design

### What the user sees

- The Plugins panel has a Glyph library section: a switch, "Keep letters of scanned pages" (off by default), the number of styles, characters, glyphs and pages, the size and limit, the folder, and three buttons: "Merge a library from another computer…", "Refresh" and "Delete all" (asked first).
- Once it is on, ReGlyph is used as before. Each scanned page or picture that is read lends the letters recognition is sure of, in the background.
- When text in a picture is changed by copying the page's letters and the new text has a character the page lacks, ReGlyph looks for it among letters of the same style in the library. The preview says "7 from the glyph library"; hovering explains that they are copied from letters of the same style on your other pages.
- With the library off, a missing character reads: "the page has no 7 to copy: frame one with Take from the page, or turn on the glyph library in Plugins".
- In the same section, "Collect from old documents": "Add a folder…" (several at once; the list is kept, in the library's `settings.json`), "Remove" beside each folder, "Find files" (how many files have scanned pages and how many pages are not collected yet, and the PDFs of text, PDFs that need a password, pictures too small to be a page and unreadable files passed over; the files can be unfolded) and "Collect (N pages)". Finding and collecting show progress and a Stop; after a stop, or closing the panel, what was kept stays and the next time goes on with the pages not read yet. ReGlyph stays usable meanwhile: these pages are read after anything the user clicks.
- A tool app of its own, "ReGlyph Glyph Library" (macOS `ReGlyph Glyph Library.app`, Windows `reglyph-glyphs.exe`), carries the recognition, so ReGlyph need not be installed. Its window shows what the library holds (styles, characters, glyphs, pages read, size), then "Folders to read" (add folders, find files, the files found, collect, progress with the time left, stop) and "Glyph library" (the switch for using it in ReGlyph, its location, merging, deleting all). The UI is `ui/src/glyphtool/GlyphsApp.tsx`; packaging is in `docs/packaging.md`.
- The batch tool `tools/glyph-library/` collects a whole folder of old faxes and scans at once. It can run on another computer (an office Windows PC, say); its `glyphs` folder is then copied over and merged.

### Where it is kept

| File | Holds |
| --- | --- |
| `glyphs/settings.json` | `{"enabled": true/false}` |
| `glyphs/index.json` | each group's style, lines and samples per character (file, ink height, measure, drop, certainty, size), last use; pages collected (at most 20000) |
| `glyphs/<group>/<id>.png` | one glyph: grayscale alpha, 0 paper, 255 the line's darkest ink |

In ReGlyph's data folder (macOS `~/Library/Application Support/ReGlyph/`, Windows `%LOCALAPPDATA%\ReGlyph\`); the batch tool can name another with `--library`.

### Principles

- **Collected from files as opened only**: an edited page lends nothing, so ReGlyph never collects letters it pasted itself.
- **The page first**: the line, the user's picks and the page's other lines are all looked at before the library is asked.
- **Better missing than wrong**: a group is used only when it shares letters with the line and their shape, size, weight and softness agree; otherwise the user frames a letter.
- **Edits carry their letters**: a replay does not depend on the library.
- **On this computer only**: never uploaded, never in the repository or a release.

## 2. Program flow

### Collecting (the app)

```
rpc_ocr_page / _ocr_page_to get a page's results for its state as opened
  └─ Server._collect_glyphs(d, page, res)
       ├─ library off, or page collected already (page_key(d.key, page)) → nothing
       ├─ not a scanned page (_image_page) → nothing
       └─ _glyph_pool (one background thread):
            collect_page(lib, key, d.path, page, lines)
              ├─ lines_in_pixels: open the file as opened, raster.load the original pixels,
              │     turn OCR's lines and characters (PDF user space) into pixels
              ├─ cut_samples: each line's sure, separate letters, its style and measures
              └─ GlyphLibrary.add(key, lines): group, keep the best 5, drop the oldest group past the limit
```

A page with cached results is collected too when `ocr.page` reads it again (pages read before the library was turned on).

### Cutting (`cut_samples`)

1. A line needs one character per box, to be horizontal and at least 12 px tall, paper lighter than ink (light print on dark is skipped) and at least 3 characters read with ≥ 0.95.
2. `donor_glyphs(..., min_conf=0.95, ink_box=True)` cuts each character's alpha and its ink box on the page (the surest reading of each).
3. Measures (`references`): the median ink height and ink bottom of the line's digits and capitals ("A") and of its Han characters ("H").
4. Dropped: ink in the columns just beside the ink box (`_touches`, joined to a neighbour); a digit or capital whose ink height is more than 25% off the measure.
5. Each keeps `ref` ("A" or "H"), `ref_h`, `drop` (its ink's bottom from the baseline, in `ref_h`), `ink_h`, `line_h` and `conf`.
6. The line's `Style`: height, stroke width (`_stroke_width`), pitch when monospaced, softness (median `softness` of its glyphs).

### Grouping (`GlyphLibrary._group_for`)

```
for each group:
  _measure(group, the line's letters): letters or digits both have → median shape similarity (< 0.8: not this group),
                                       size ratio (the line's ink height / the group's for the same character)
  style distance with the height taken as "group height × size ratio" (size 10%, stroke 15% or 0.75 px,
                                       softness 0.15, pitch of monospaced lines 15%)
the closest group; else a group another line of the page joined, of a close style; else a new group
a group's style follows its new lines as a weighted mean (weight at most 20 lines)
```

### Filling in (copying letters)

```
raster.preview / raster.commit (copy_glyphs)
  └─ Server._glyph_rec
       ├─ library = glyphs.lookup (when the library is on)
       ├─ first glyph_plan: the library is not asked while the page has not been read
       ├─ MissingGlyphs → read the whole page, glyph_plan again (now asking the library)
       └─ still missing → the message (with "or turn on the glyph library" when it is off)
glyph_copy.plan
  ├─ the line → the user's picks → the page's other lines
  └─ characters still missing: style = line_style(line), glyphs = line_glyphs(line)
       library(missing, style, glyphs) → per character {png, scale, bottom}
       paste += {png: the scaled alpha, to: where, ink: the line's ink colour}
       ops["library"] = characters taken from the library
apply_ops: a png is laid as 255 − alpha × (255 − ink), darker wins
```

`lookup` considers only groups of a close style whose letters look alike (`_measure`); the group with the most of the missing characters first, then the most alike. Scale = the ink height of the line's letters of the same kind / the sample's `ref_h`; ink bottom = their baseline + `drop` × the line's measure. When the line has no letters of that kind (a Han character for a line without any), the character is not given.

### Batch tool

```
build_glyphs.py FOLDER... | --saved [--find] [--library DIR] [--merge OTHER] [--list]
  the folders join the library's folder list (--saved reads that list, shared with the Plugins panel)
  find_documents → the files to read and why others are passed over (--find stops here)
  collect_documents, each page by workers.ocr.run (the app's own OCR)
  then the groups (id, line height, stroke, lines, glyphs, characters)
```

### Collecting from old documents (the app)

```
Plugins panel "Find files" → glyphs.find(folders) (request thread, progress "find", cancellable)
  find_documents: walks the folders (hidden folders, .app and other bundles, glyphs passed over)
    each PDF / picture → scanned_pages: the scanned pages, or why it is passed over
      native (PDF of text), locked (password), small (picture under 600 px on its short side), unreadable
    new = pages not collected yet (page_key(doc_key(file), page), the key the app's own collecting uses)
"Collect" → glyphs.scan(files with new pages) (OCR request thread, progress "ocr", cancellable)
  collect_documents: each page goes to the core's OCR queue at BACKGROUND priority (after clicks and pages)
    → collect_page; a page that fails is counted, the rest go on; a cancel takes effect between pages
  returns pages read, glyphs kept, pages failed and the new GlyphsInfo; the panel finds files again to update "not collected"
```

### Font files

When a style has enough digits, letters and punctuation (at least 16), Font files in the glyph library tool or the Plugins panel makes it into a .ttf (2026-12-21, ADR 0020). Font matching treats it like any other font.

```
glyphs.make_font {group}
  → glyph_font.build_font(library, group, fonts/personal)
      each character: _alike leaves out bad cuts → median_shape scales to one measure, takes the median, thresholds
            → outlines finds outer contours and holes → glyph_outline: corners on the curve, other points quadratic controls
      metrics: capitals 700/1000; monospaced styles one advance (proportional when W or M would overflow the pitch)
      FontBuilder → ReGlyphPersonal-<group id>.ttf (a temporary file, then renamed)
  → the font index is rebuilt (fonts/personal is one of its folders)
  returns GlyphsFonts: each style's counts and whether it can be made, and the fonts made
```

The font is kept in `fonts/personal/` in the ReGlyph folder, on this computer only. If the print was a commercial typeface, the font is for your own use: do not share it.

## 3. Code walkthrough

### `core/src/reglyph_core/render/glyph_font.py` (new, font files)

- `readiness`: counts of digits, capitals and lower-case letters, and whether that is enough for a font.
- `_alike`, `median_shape`: choose the samples and take their median image.
- `outlines`, `glyph_outline`, `_draw`: trace the outlines, set their direction, turn them into TrueType quadratic curves.
- `build_font`: metrics, the name, OS/2 and post tables, and the file. `personal_fonts` lists the fonts made.

### `core/src/reglyph_core/render/glyph_library.py` (new)

- `Style` and `Style.distance`: a line's style and how far another is; None for another style.
- `line_style`, `line_ink`: a line's style and ink colour.
- `softness`, `similarity`: edge softness and shape similarity (cropped to the ink, 24 px tall, correlated after a Gaussian blur; widths a quarter apart are other shapes).
- `kind`, `_is_ref`, `references`: a character's kind ("H" for Han, else "A") and a line's measures.
- `cut_samples`, `line_glyphs`, `lines_in_pixels`, `collect_page`: cutting, the line's own letters, OCR lines in pixels, one page collected.
- `GlyphLibrary`: setting, `index.json` (read again when another program changed it), `info`, `groups`, `clear`, `seen`, `add`, `_group_for`, `_measure`, `_keep` (5 per character), `_trim` (100 MB), `merge`, `lookup`.
- `scaled_piece`: a sample scaled by its `scale`, with its ink box.
- `page_key`: a page's key, shared by the app and the batch tool.

- `find_documents`, `scanned_pages`, `doc_key`, `collect_documents`: finding files and collecting in bulk, shared by the app (`glyphs.find` / `glyphs.scan`) and the batch tool. `collect_documents` is given the function that reads a page: the app's goes through the OCR queue, the batch tool calls `workers.ocr.run`.
- `GlyphLibrary.settings()` holds `enabled` and `folders`; `set_folders` keeps each folder once, in order.

### `core/src/reglyph_core/render/glyph_copy.py`

- `plan(..., library=None)`: characters found nowhere on the page are asked of the library last; their paste is a PNG, not a piece of the page.
- `apply_ops`: lays `png` pastes; older edits have none and replay as before.
- `MissingGlyphs.library_hint()`: the message when the library is off.

### `core/src/reglyph_core/render/raster_edit.py`

- `donor_glyphs(..., ink_box=False)`: with `ink_box`, each glyph's ink box on the page and its certainty, for the library; unchanged by default.

### `core/src/reglyph_core/rpc/protocol.py`, `server.py`, `session/edit_session.py`

- `GlyphsInfo` (with `folders`), `GlyphsSetParams` (`enabled` and `folders` both optional), `GlyphsMergeParams`, `GlyphsFindParams` / `GlyphsFindResult` (`GlyphsFile`, `GlyphsSkipped`), `GlyphsScanParams` / `GlyphsScanResult`; `RasterPreviewResult.library`.
- `Server.glyphs`, `_glyph_pool`, `_collect_glyphs`, `rpc_glyphs_info/set/clear/merge/find/scan` (`glyphs.scan` is in `WAITS_FOR_OCR`; `glyphs.find` answers NOT_FOUND for a missing folder); `_glyph_rec` passes the library to the last plan only.
- `EditSession.glyph_plan(..., library)`; `glyph_preview` returns `library`.

### UI

- `ui/src/edit/PluginsPanel.tsx`: the `GlyphLibrary` section; `GlyphFolders`: the folder list, finding, collecting, progress and Stop (`AbortController` → `rpc.cancel`; closing the panel stops too).
- `ui/src/edit/OcrPopover.tsx`: "… from the glyph library" below the preview.
- `ui/src/i18n/*.json`, `ui/src/i18n/core/*.json`: strings in three languages and the new message.

### Tool: `tools/glyph-library/`

- `build_glyphs.py`: collects (`--find` only lists, `--saved` reads the kept folders), merges and lists. The library may not lie inside ReGlyph's source folder.
- `glyph-library.bat` (Windows): drag a folder onto it, or double-click and type or drag the folder in.
- `glyph-library.command` (macOS): double-click and choose a folder.
- `使用說明.txt`, `HOW-TO-USE.txt`.

### Tests

- `core/tests/test_glyph_library.py`:
  - font files: a style becomes a font with the right characters, one advance, name and fsType, and draws letters like the printed ones; too few characters or a wrong group id is refused; through RPC a font is made, the font index gains one face, and deleting it takes it away again;
  - sure letters are kept with their baseline; unsure readings and light print on dark are not;
  - one style is one group and another size another; a page is collected once;
  - at most 5 per character; past the limit the group used longest ago goes;
  - lookup finds the same style only, nothing without shared letters, and keeps typefaces apart (Hershey Simplex and Triplex);
  - size and baseline come from the letters, not the box;
  - a missing digit comes from the library and replays without it; the page comes first;
  - finding files: subfolders, hidden folders, PDFs of text, PDFs that need a password, pictures too small, pages collected before; through the core, keeping folders, finding and collecting, with nothing new the second time;
  - settings, clearing and merging; the whole flow through the core (off collects nothing, on collects, a letter lent across documents, off again gives the old message).
- `.github/workflows/windows-release-check.yml`: runs `glyph-library.bat` with the zip's own Python over two pictures and a scanned PDF, checks the pages, groups and glyphs, and runs it again to check nothing is collected twice.
