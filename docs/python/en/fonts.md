# Font index, matching, substitution and embedding

[← Index](README.md) | [Guide](guide.md) | [中文](../fonts.md)

- [`core/src/reglyph_core/fonts/__init__.py`](#coresrcreglyph_corefonts__init__py)
- [`core/src/reglyph_core/fonts/embed.py`](#coresrcreglyph_corefontsembedpy)
- [`core/src/reglyph_core/fonts/index.py`](#coresrcreglyph_corefontsindexpy)
- [`core/src/reglyph_core/fonts/match.py`](#coresrcreglyph_corefontsmatchpy)
- [`core/src/reglyph_core/fonts/raster.py`](#coresrcreglyph_corefontsrasterpy)
- [`core/src/reglyph_core/fonts/shape.py`](#coresrcreglyph_corefontsshapepy)
- [`core/src/reglyph_core/fonts/substitute.py`](#coresrcreglyph_corefontssubstitutepy)

## core/src/reglyph_core/fonts/__init__.py

Empty package marker.

Source: [core/src/reglyph_core/fonts/__init__.py](../../../core/src/reglyph_core/fonts/__init__.py)

## core/src/reglyph_core/fonts/embed.py

Embeds glyphs a PDF font subset lacks, as a separate new subset of the full installed font (Type0 / Identity-H, glyph ids kept); the original subset is untouched. Refused when the licence flags (fsType) forbid embedding.

Source: [core/src/reglyph_core/fonts/embed.py](../../../core/src/reglyph_core/fonts/embed.py)

### `class FallbackError(Exception)`

The fallback font cannot be embedded.

### `class EmbeddedFallback`

A fallback font already embedded in a document, extended when more characters are needed.

Fields: `face`, `chars`, `codes`, `widths`, `xrefs`, `resources`

#### `EmbeddedFallback.code_len`

```python
def code_len(self) -> int
```

Code length (2).

### `_tag`

```python
def _tag(chars: set[str], ps: str) -> str
```

Subset prefix derived from the character set.

### `_load_full`

```python
def _load_full(face: FontFace)
```

Load the full font.

### `_subset`

```python
def _subset(face: FontFace, chars: set[str]) -> tuple[bytes, dict[str, int], dict[int, float], bool, dict]
```

Use fontTools to make a new subset with just the needed characters; return font data, codes, widths.

Calls: `_load_full`, `FallbackError`

### `_w_array`

```python
def _w_array(widths: dict[int, float]) -> str
```

Build the `/W` array.

### `_tounicode`

```python
def _tounicode(codes: dict[str, int]) -> bytes
```

Build the ToUnicode CMap.

### `class FallbackFonts`

The fallback fonts of one open document.

#### `FallbackFonts.__init__`

```python
def __init__(self, doc: pymupdf.Document, index: FontIndex | None)
```

Store document and font index.

#### `FallbackFonts.find_face`

```python
def find_face(self, postscript_name: str) -> FontFace | None
```

Find an installed face by PostScript name.

#### `FallbackFonts.choose`

```python
def choose(self, postscript_name: str, text: str, preferred_font: str | None=None, looks: str | None=None) -> tuple[FontFace | None, dict[str, float], bool, str]
```

Decide which font draws missing characters: full copy of the original → user's preference → automatic substitute; return face, widths, whether substituted, failure reason.

Calls: `self.find_face`, `measure`, `substitute.substitute`

#### `FallbackFonts.prepare`

```python
def prepare(self, page: pymupdf.Page, face: FontFace, text: str) -> EmbeddedFallback
```

Make sure the fallback contains the characters and is in the page's font resources.

Calls: `FallbackError`, `EmbeddedFallback`, `self._write`, `self._add_resource`

#### `FallbackFonts._write`

```python
def _write(self, fb: EmbeddedFallback, chars: set[str]) -> None
```

Write (or update) the font's PDF objects.

Calls: `_subset`, `_tag`, `_tounicode`, `_w_array`

#### `FallbackFonts._add_resource`

```python
def _add_resource(self, page: pymupdf.Page, font_xref: int) -> str
```

Add a new font name (RGFn) to the page Resources.

Calls: `FallbackError`

### `outlines`

```python
def outlines(face: FontFace, chars: set[str]) -> dict[str, list]
```

Outlines of given characters from the full font.

Calls: `shape.outline`

### `measure`

```python
def measure(face: FontFace, text: str) -> dict[str, float] | None
```

Advance of each character in the full font; None if one is missing.

Calls: `_load_full`

## core/src/reglyph_core/fonts/index.py

Index of locally installed fonts (SQLite): fonts are read in place, never copied; incremental rebuild; records names, weight, embedding permission, metrics and character coverage.

Source: [core/src/reglyph_core/fonts/index.py](../../../core/src/reglyph_core/fonts/index.py)

### `bundled_font_dir`

```python
def bundled_font_dir() -> Path
```

Folder of the open-licensed fonts shipped with the app.

### `default_font_dirs`

```python
def default_font_dirs() -> list[Path]
```

Font folders to scan (overridable by environment variable).

Calls: `_system_font_dirs`, `bundled_font_dir`

### `_system_font_dirs`

```python
def _system_font_dirs() -> list[Path]
```

System font folders per operating system.

### `class FontFace`

Index data of one face.

Fields: `id`, `path`, `index`, `postscript_name`, `family`, `style`, `weight`, `italic`, `fs_type`, `units_per_em`, `ascender`, `descender`, `cap_height`, `x_height`, `glyph_count`, `is_cff`, `code_pages`

#### `FontFace.embeddable`

```python
def embeddable(self) -> bool
```

Whether the licence allows subset embedding.

### `_pack`

```python
def _pack(cps: Iterable[int]) -> bytes
```

Compress a coverage list.

### `_unpack`

```python
def _unpack(blob: bytes) -> set[int]
```

Decompress it.

### `read_faces`

```python
def read_faces(path: Path) -> list[dict]
```

Read data of all faces in a font file (including TTC).

Calls: `_pack`

### `class FontIndex`

The font index database.

#### `FontIndex.__init__`

```python
def __init__(self, db_path: Path, dirs: list[Path] | None=None)
```

Open or create the database (rebuilt if the version differs).

Calls: `default_font_dirs`, `self._db`

#### `FontIndex._db`

```python
def _db(self) -> sqlite3.Connection
```

Open a database connection.

#### `FontIndex.font_files`

```python
def font_files(self) -> list[Path]
```

List all font files.

#### `FontIndex.rebuild`

```python
def rebuild(self, progress: Callable[[int, int], None] | None=None, cancelled: Callable[[], bool] | None=None) -> dict
```

Incremental scan: re-read new or changed files, drop removed ones.

Calls: `self.font_files`, `self._db`, `read_faces`

#### `FontIndex._face`

```python
def _face(r: sqlite3.Row) -> FontFace
```

Row to `FontFace`.

Calls: `FontFace`

#### `FontIndex.count`

```python
def count(self) -> int
```

Total number of faces.

Calls: `self._db`

#### `FontIndex.by_postscript_name`

```python
def by_postscript_name(self, name: str) -> FontFace | None
```

The face of that PostScript name with the largest coverage.

Calls: `self._db`, `self._face`

#### `FontIndex.faces_by_postscript_name`

```python
def faces_by_postscript_name(self, name: str) -> list[FontFace]
```

All installed copies of a name.

Calls: `self._db`, `self._face`

#### `FontIndex.faces`

```python
def faces(self) -> list[FontFace]
```

All faces.

Calls: `self._db`, `self._face`

#### `FontIndex.coverage`

```python
def coverage(self, face_id: int) -> set[int]
```

Code points a face covers (cached).

Calls: `self._db`, `_unpack`

#### `FontIndex.covers`

```python
def covers(self, face: FontFace, text: str) -> bool
```

Whether it covers a whole text.

Calls: `self.coverage`

#### `FontIndex.covering`

```python
def covering(self, text: str) -> list[FontFace]
```

All faces covering a text (hidden system fonts excluded).

Calls: `self.faces`, `self.covers`

## core/src/reglyph_core/fonts/match.py

Font matching for scanned or image text (levels 1–3): hard filters → quick comparison on a few characters → scoring on all characters (SSIM and Chamfer distance); Latin lines are compared word by word. Returns the top five and the margin between first and second.

Source: [core/src/reglyph_core/fonts/match.py](../../../core/src/reglyph_core/fonts/match.py)

### `class CharBox`

A character and its image pixel box.

Fields: `char`, `box`

### `class Candidate`

Candidate font and score.

Fields: `face`, `score`

### `class MatchResult`

Match result, margin, whether ambiguous, number considered and measured size.

Fields: `candidates`, `margin`, `close`, `considered`, `px_per_em`

### `_binarize`

```python
def _binarize(gray: np.ndarray) -> np.ndarray
```

Otsu binarisation (ink = 255).

### `_ink_box`

```python
def _ink_box(b: np.ndarray) -> tuple[int, int, int, int] | None
```

Bounding box of the ink.

### `_ssim`

```python
def _ssim(a: np.ndarray, b: np.ndarray) -> float
```

Structural similarity.

### `_chamfer`

```python
def _chamfer(a: np.ndarray, b: np.ndarray) -> float
```

Symmetric mean edge distance between two binary images.

### `_line_height`

```python
def _line_height(chars: list[CharBox]) -> float
```

Median character box height.

### `strip_rules`

```python
def strip_rules(b: np.ndarray, line_h: float) -> np.ndarray
```

Remove long straight lines such as table rules and underlines.

### `_snap_to_gaps`

```python
def _snap_to_gaps(b: np.ndarray, chars: list[CharBox]) -> list[tuple[float, float, float, float]]
```

Snap imprecise OCR box edges to the nearest blank columns so each box holds one character.

Calls: `_line_height`, `strip_rules`, `_is_han`, `unicodedata_east_asian_wide`, `edge`, `_assign_runs`

#### `_snap_to_gaps.edge`

```python
def edge(target: float) -> float
```

Blank column nearest a target position.

### `_segments`

```python
def _segments(ink_cols: np.ndarray, lo: float, hi: float) -> list[tuple[int, int]]
```

Runs of ink columns whose centre lies in a range.

### `_assign_runs`

```python
def _assign_runs(ink_cols: np.ndarray, chars: list[CharBox], centres: list[float], out: list) -> None
```

For a run of narrow characters, assign ink segments in order when the counts match.

Calls: `wide`, `_segments`

#### `_assign_runs.wide`

```python
def wide(c: str) -> bool
```

Whether a wide character.

Calls: `_is_han`, `unicodedata_east_asian_wide`

### `_is_punct`

```python
def _is_punct(c: str) -> bool
```

Whether punctuation.

### `unicodedata_east_asian_wide`

```python
def unicodedata_east_asian_wide(c: str) -> bool
```

Whether East Asian wide.

### `trim_to_text`

```python
def trim_to_text(gray: np.ndarray, quad: list, chars: list[CharBox]) -> list
```

Cut back an OCR line box that took in an unread symbol beside the text.

Calls: `_line_height`, `_snap_to_gaps`, `_binarize`, `cut`

#### `trim_to_text.cut`

```python
def cut(a, b, x)
```

Point at a given x on an edge.

### `class _Target`

Image side data: a binary crop per character.

#### `_Target.__init__`

```python
def __init__(self, gray: np.ndarray, chars: list[CharBox], snap: bool=False)
```

Remove rules, snap boxes if needed, crop each character (skipping punctuation when there are enough).

Calls: `_binarize`, `strip_rules`, `_line_height`, `_snap_to_gaps`, `_is_punct`, `_ink_box`

#### `_Target.text`

```python
def text(self) -> str
```

The text actually compared.

### `_score_char`

```python
def _score_char(target: np.ndarray, glyph: np.ndarray) -> float
```

Score one character after aligning centroids.

Calls: `_ssim`, `_chamfer`

### `_ink_height_per_em`

```python
def _ink_height_per_em(face: FontFace, ch: str) -> float | None
```

Ink height of a character relative to the em.

Calls: `raster.render_glyph`, `_ink_box`

### `_face_score`

```python
def _face_score(face: FontFace, target: _Target, sample: list[int] | None=None) -> tuple[float, float] | None
```

Estimate size from the image, render and score each character.

Calls: `_ink_height_per_em`, `raster.render_glyph`, `_ink_box`, `_score_char`

### `_script_ok`

```python
def _script_ok(face: FontFace, script: str) -> bool
```

Filter Traditional/Simplified mismatches by OS/2 code pages and names.

### `_is_han`

```python
def _is_han(c: str) -> bool
```

Whether a Han character.

### `_sample`

```python
def _sample(items: list[tuple[str, np.ndarray]]) -> list[int]
```

Pick a few distinctive characters.

Calls: `_is_han`, `_distinct`

### `_distinct`

```python
def _distinct(items: list[tuple[str, np.ndarray]], ids: list[int]) -> list[int]
```

Put distinct characters first.

### `_blur_sigma`

```python
def _blur_sigma(gray: np.ndarray) -> float
```

Estimate image blur from the steepest edges.

### `is_latin_line`

```python
def is_latin_line(chars: list[CharBox]) -> bool
```

Whether mostly Latin letters.

### `_halfwidth`

```python
def _halfwidth(c: str) -> str
```

Full-width symbols to half-width (for comparison only).

### `class _Words`

Image side of a Latin line: deskewed, cropped by words, blur recorded.

#### `_Words.__init__`

```python
def __init__(self, gray: np.ndarray, chars: list[CharBox])
```

Measure angle, deskew, split words at ink gaps, prepare reduced versions.

Calls: `inverse.measure`, `_blur_sigma`, `_line_height`, `strip_rules`, `_binarize`, `_segments`, `CharBox`, `_ink_box`

#### `_Words.rendered`

```python
def rendered(self, face: FontFace, text: str, px: float=WORD_PX) -> np.ndarray | None
```

Render a word in a face (cached).

Calls: `text_renderer.render`, `text_renderer.RenderParams`, `text_renderer.FaceRef`, `_ink_box`

### `_render_word`

```python
def _render_word(words: _Words, face: FontFace, text: str, target_h: int, blur: float, px: float=WORD_PX) -> np.ndarray | None
```

Scale a word to the image's ink height, add the same blur, binarise.

Calls: `_ink_box`

### `_word_score`

```python
def _word_score(face: FontFace, words: _Words, quick: bool=False) -> float | None
```

Word score weighted by length.

Calls: `_render_word`, `_score_char`

### `_xheight_ok`

```python
def _xheight_ok(face: FontFace, items: list[tuple[str, np.ndarray]], tol: float=0.12) -> bool
```

Whether x-height / cap-height agrees with what the font declares.

### `match`

```python
def match(index: FontIndex, gray: np.ndarray, chars: list[CharBox], script: str='und', embeddable_only: bool=False, cancelled=None, snap_boxes: bool=False) -> MatchResult
```

Main function: run the three levels and return the result.

Calls: `_is_han`, `CharBox`, `_halfwidth`, `_Target`, `MatchResult`, `is_latin_line`, `_Words`, `_script_ok`, `_xheight_ok`, `_sample`, `_word_score`, `_face_score`, `Candidate`

## core/src/reglyph_core/fonts/raster.py

Small single-glyph rasteriser for font matching (FreeType). Preview and export of document text do not use it.

Source: [core/src/reglyph_core/fonts/raster.py](../../../core/src/reglyph_core/fonts/raster.py)

### `_ft`

```python
def _ft(path: str, index: int)
```

Open and cache FreeType faces (limits file descriptors).

### `has_glyph`

```python
def has_glyph(face: FontFace, ch: str) -> bool
```

Whether a face has a character.

Calls: `_ft`

### `render_glyph`

```python
def render_glyph(face: FontFace, ch: str, px_per_em: float) -> tuple[np.ndarray, float, float] | None
```

Render one glyph to a grayscale ink image with offsets; None on failure.

Calls: `_ft`

## core/src/reglyph_core/fonts/shape.py

Measures glyph outlines so a substitute looks like the original: size scale, baseline shift, and whether the face is serif/Ming or sans/Hei.

Source: [core/src/reglyph_core/fonts/shape.py](../../../core/src/reglyph_core/fonts/shape.py)

### `class _FlattenPen(BasePen)`

Pen that flattens curves into polylines.

#### `_FlattenPen.__init__`

```python
def __init__(self, glyph_set, scale: float)
```

Set the scale.

#### `_FlattenPen._add`

```python
def _add(self, p) -> None
```

Add a point.

#### `_FlattenPen._moveTo`

```python
def _moveTo(self, p)
```

Start a contour.

Calls: `self._add`

#### `_FlattenPen._lineTo`

```python
def _lineTo(self, p)
```

Line segment.

Calls: `self._add`

#### `_FlattenPen._curveToOne`

```python
def _curveToOne(self, p1, p2, p3)
```

Sample a cubic Bézier into points.

Calls: `self._add`

### `outline`

```python
def outline(glyph_set, name: str, scale: float) -> list[Contour]
```

Outline of a glyph.

Calls: `_FlattenPen`

### `bounds`

```python
def bounds(contours: list[Contour]) -> tuple[float, float, float, float] | None
```

Bounding box of an outline.

### `is_ideograph`

```python
def is_ideograph(ch: str) -> bool
```

Whether a Han ideograph.

### `is_full_width`

```python
def is_full_width(ch: str) -> bool
```

Whether full-width.

### `reference_kind`

```python
def reference_kind(text: str)
```

Which characters of the original to use as size reference, by the type of the new text.

Calls: `is_ideograph`

### `class SizeMatch`

Scale and shift for a substitute.

Fields: `scale`, `shift`

### `match_size`

```python
def match_size(pairs: Iterable[tuple[list[Contour], list[Contour]]]) -> SizeMatch
```

Compute scale and shift from heights and centres of glyph pairs (clamped, small differences ignored).

Calls: `bounds`, `SizeMatch`

### `_runs`

```python
def _runs(contours: list[Contour], axis: int) -> list[float]
```

Lengths of continuous ink along scan lines.

Calls: `bounds`

### `stroke_contrast`

```python
def stroke_contrast(glyphs: Iterable[list[Contour]]) -> float | None
```

Ratio of vertical to horizontal stroke thickness; None if too little ink.

Calls: `_runs`

### `class_from_strokes`

```python
def class_from_strokes(glyphs: Iterable[tuple[str, list[Contour]]]) -> str | None
```

Decide serif or sans from the original's own characters.

Calls: `is_ideograph`, `stroke_contrast`

## core/src/reglyph_core/fonts/substitute.py

Picks a stand-in when the original font is not installed or lacks characters: a well-known text face of the same class (Ming / Hei / Kai; serif / sans / mono) and weight that holds every character and may be embedded. Depends only on installed fonts, so replay gives the same result.

Source: [core/src/reglyph_core/fonts/substitute.py](../../../core/src/reglyph_core/fonts/substitute.py)

### `_key`

```python
def _key(name: str) -> str
```

Normalise a name (lower-case letters and digits).

### `_is_wide`

```python
def _is_wide(ch: str) -> bool
```

Whether a wide character.

### `_is_numeric`

```python
def _is_numeric(text: str) -> bool
```

Whether only digits, punctuation, currency symbols and spaces.

Calls: `_is_wide`

### `_classify`

```python
def _classify(base_font: str, wide: bool, looks: str | None=None) -> tuple[str, str]
```

Class and Traditional/Simplified variant from the original font's name (or stroke shapes).

Calls: `_key`

### `usual_faces`

```python
def usual_faces(index: FontIndex, text: str) -> list[FontFace]
```

Usual Song and Hei faces added as candidates when matching image lines.

Calls: `_is_wide`, `_is_numeric`, `substitute`

### `substitute`

```python
def substitute(index: FontIndex, base_font: str, text: str, looks: str | None=None) -> FontFace | None
```

Main function: choose a substitute following the preference lists.

Calls: `_is_wide`, `_classify`, `_key`, `_is_numeric`, `rank`

#### `substitute.rank`

```python
def rank(f: FontFace)
```

Sort key within a family: heaviness, italic, closeness of weight.

Calls: `_key`
