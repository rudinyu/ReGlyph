# Image text rendering, repair and editing

[← Index](README.md) | [Guide](guide.md) | [中文](../render.md)

- [`core/src/reglyph_core/render/__init__.py`](#coresrcreglyph_corerender__init__py)
- [`core/src/reglyph_core/render/inpaint.py`](#coresrcreglyph_corerenderinpaintpy)
- [`core/src/reglyph_core/render/interrupt.py`](#coresrcreglyph_corerenderinterruptpy)
- [`core/src/reglyph_core/render/inverse.py`](#coresrcreglyph_corerenderinversepy)
- [`core/src/reglyph_core/render/layout.py`](#coresrcreglyph_corerenderlayoutpy)
- [`core/src/reglyph_core/render/patchmatch.py`](#coresrcreglyph_corerenderpatchmatchpy)
- [`core/src/reglyph_core/render/raster_edit.py`](#coresrcreglyph_corerenderraster_editpy)
- [`core/src/reglyph_core/render/text_renderer.py`](#coresrcreglyph_corerendertext_rendererpy)

## core/src/reglyph_core/render/__init__.py

Empty package marker.

Source: [core/src/reglyph_core/render/__init__.py](../../../core/src/reglyph_core/render/__init__.py)

## core/src/reglyph_core/render/inpaint.py

Removes old text from the background: plain/gradient backgrounds use a per-channel plane model plus matching noise; textured ones a clone stamp, then PatchMatch; if the texture still does not continue, the edit is refused. Table rules and underlines are protected.

Source: [core/src/reglyph_core/render/inpaint.py](../../../core/src/reglyph_core/render/inpaint.py)

### `class ComplexBackground(Exception)`

Exception: background too complex to repair.

### `class Background`

Plane model coefficients and residual spread.

Fields: `coef`, `std`

### `rules`

```python
def rules(ink: np.ndarray, line_h: float) -> np.ndarray
```

Find long horizontal / vertical lines in the ink.

### `fit_background`

```python
def fit_background(img: np.ndarray, samples: np.ndarray) -> Background
```

Least-squares background plane (worst 5 % dropped); raise if too rough.

Calls: `ComplexBackground`, `Background`

### `fill`

```python
def fill(img: np.ndarray, mask: np.ndarray, bg: Background, seed: int) -> np.ndarray
```

Fill a mask with the model plus grain (seeded, reproducible).

### `erase`

```python
def erase(img: np.ndarray, region: np.ndarray, ink: np.ndarray, line_h: float, seed: int, keep: np.ndarray | None=None) -> np.ndarray
```

Main entry: decide which pixels to erase and choose plane or texture fill by background.

Calls: `rules`, `fit_background`, `textured_fill`, `_patterned`, `fill`

### `textured_fill`

```python
def textured_fill(img: np.ndarray, target: np.ndarray, busy: np.ndarray, line_h: float, seed: int, ink: np.ndarray | None=None) -> np.ndarray
```

Clone stamp first, then PatchMatch.

Calls: `clone_fill`, `_paper_specks`, `patch_fill`

### `_paper_specks`

```python
def _paper_specks(ink: np.ndarray, target: np.ndarray, line_h: float, busy: np.ndarray) -> np.ndarray
```

Find small dark paper specks above/below the text so they can serve as sources.

### `patch_fill`

```python
def patch_fill(img: np.ndarray, target: np.ndarray, busy: np.ndarray, line_h: float, seed: int) -> np.ndarray
```

Content-aware fill with PatchMatch, checking that it joins up.

Calls: `ComplexBackground`, `patchmatch.fill`, `_patch_spread`, `_same_structure`

### `_patch_spread`

```python
def _patch_spread(img: np.ndarray, clean: np.ndarray, seed: int) -> float
```

Typical difference between the background's own patches (the yardstick).

### `_same_structure`

```python
def _same_structure(img: np.ndarray, hole: np.ndarray, avoid: np.ndarray, line_h: float) -> bool
```

Whether filled area and surroundings have similar fine texture.

### `_patterned`

```python
def _patterned(img: np.ndarray, samples: np.ndarray, bg: Background) -> bool
```

Whether the background still has pattern once grain is removed.

### `clone_fill`

```python
def clone_fill(img: np.ndarray, target: np.ndarray, busy: np.ndarray, line_h: float) -> np.ndarray
```

Cover each old stroke piece with a clean block from beside, above or below, correcting brightness and feathering the edge.

Calls: `interrupt.check`, `ComplexBackground`

## core/src/reglyph_core/render/interrupt.py

Mid-way cancellation and draft quality of image edits (per thread): typing cancels old previews; commits and replays are always full quality.

Source: [core/src/reglyph_core/render/interrupt.py](../../../core/src/reglyph_core/render/interrupt.py)

### `scope`

```python
def scope(cancelled: Callable[[], bool] | None=None, draft: bool=False)
```

Context manager: set the cancel check and draft flag for this thread.

### `check`

```python
def check() -> None
```

Raise `InterruptedError` if cancelled.

### `draft`

```python
def draft() -> bool
```

Whether in draft mode.

## core/src/reglyph_core/render/inverse.py

Inverse rendering: find parameters that reproduce a text line in an image. Colour, rotation, blur and position are measured directly; size, horizontal scale and tracking are optimised with Nelder-Mead; then weight is chosen and candidates re-ranked by grayscale error.

Source: [core/src/reglyph_core/render/inverse.py](../../../core/src/reglyph_core/render/inverse.py)

### `class Measured`

Directly measured ink mask, colours, rotation, blur, ink height.

Fields: `ink`, `text_color`, `bg_color`, `rotation_deg`, `blur_sigma`, `ink_height`

### `class InverseResult`

Fitted parameters, residual, baseline origin and number of evaluations.

Fields: `params`, `residual`, `origin`, `measured`, `evaluations`

### `_is_punct`

```python
def _is_punct(c: str) -> bool
```

Whether punctuation.

### `light_text`

```python
def light_text(img: np.ndarray) -> bool
```

Whether the text in a line's crop is lighter than what is around it (a white or coloured logo on a dark band), judged as `measure` judges it: the smaller of the two classes Otsu splits the crop into is the text.

### `measure`

```python
def measure(img: np.ndarray, chars: list[tuple[str, tuple[float, float, float, float]]]) -> Measured
```

Measure the direct parameters of a line image.

Calls: `inpaint.rules`, `_is_punct`, `_is_wide`, `Measured`

### `_is_wide`

```python
def _is_wide(c: str) -> bool
```

Whether full-width.

### `_extent_per_em`

```python
def _extent_per_em(face: FaceRef, text: str) -> float
```

Rendered line ink height per em.

Calls: `text_renderer.render`, `text_renderer.RenderParams`

### `_line_extent`

```python
def _line_extent(ink: np.ndarray, rotation_deg: float=0.0) -> float
```

Ink height of the line in the image (deskewed first).

### `_width_ratio`

```python
def _width_ratio(ink: np.ndarray, text: str, face: FaceRef, size: float, rotation_deg: float) -> float | None
```

Image ink width / rendered ink width.

Calls: `text_renderer.render`, `text_renderer.RenderParams`

### `class _Objective`

Objective function of the optimisation (cached).

#### `_Objective.__init__`

```python
def __init__(self, text: str, m: Measured, base: RenderParams)
```

Precompute image edges and distance transform.

#### `_Objective.__call__`

```python
def __call__(self, size: float, h_scale: float, tracking: float) -> tuple[float, tuple[float, float]]
```

Residual and position for given size, scale, tracking.

Calls: `text_renderer.render`, `self._residual`

#### `_Objective._residual`

```python
def _residual(self, r: Rendered, size: float) -> tuple[float, tuple[float, float]]
```

Align by correlation (sub-pixel) and return edge distance plus overlap error.

### `_nelder_mead`

```python
def _nelder_mead(f, x0: np.ndarray, step: np.ndarray, iters: int=40, tol: float=0.0001) -> tuple[np.ndarray, float]
```

Own Nelder-Mead implementation.

### `fit`

```python
def fit(img: np.ndarray, text: str, chars: list[tuple[str, tuple[float, float, float, float]]], face: FaceRef, measured: Measured | None=None) -> InverseResult
```

First-stage fit of one face, including colour and blur.

Calls: `measure`, `text_renderer.RenderParams`, `_line_extent`, `_extent_per_em`, `_Objective`, `_width_ratio`, `f`, `_nelder_mead`, `_fit_blur`, `_fit_color`, `InverseResult`

#### `fit.f`

```python
def f(x) -> float
```

Objective with bounds.

### `_fit_color`

```python
def _fit_color(img: np.ndarray, text: str, p: RenderParams, origin, m: Measured) -> RenderParams
```

Solve text colour by least squares.

Calls: `text_renderer.RenderParams`, `text_renderer.composite`, `text_renderer.render`

### `_fit_blur`

```python
def _fit_blur(img: np.ndarray, text: str, p: RenderParams, origin, m: Measured) -> RenderParams
```

Try several blur values and keep the lowest grayscale error.

Calls: `text_renderer.composite`, `text_renderer.render`

### `fit_family`

```python
def fit_family(img, text, chars, faces: list[FaceRef], measured: Measured | None=None) -> InverseResult
```

Choose the best weight within a family.

Calls: `measure`, `fit`, `_Objective`, `InverseResult`

### `appearance_error`

```python
def appearance_error(img: np.ndarray, text: str, r: InverseResult) -> float
```

Grayscale mean squared error of the fitted rendering (ranking key).

Calls: `text_renderer.composite`, `text_renderer.render`

### `class Ranked`

A candidate's face id, fit and appearance error.

Fields: `face_id`, `result`, `appearance`

### `rerank`

```python
def rerank(img, text, chars, candidates, index, top: int=3, cancelled=None, weights: bool=True) -> list[Ranked]
```

Matching level 4: inverse-render the top few and sort by appearance error.

Calls: `measure`, `text_renderer.FaceRef`, `fit_family`, `Ranked`, `appearance_error`

## core/src/reglyph_core/render/layout.py

Where new text goes: left, right, centre, decimal alignment or fit the old width; reports `overflow_px` when it exceeds the free space.

Source: [core/src/reglyph_core/render/layout.py](../../../core/src/reglyph_core/render/layout.py)

### `class Placement`

Placement: parameters, origin, width, overflow.

Fields: `params`, `origin`, `width`, `overflow_px`

### `_decimal_x`

```python
def _decimal_x(text: str, xs: list[float], advance: float) -> float
```

Horizontal position of the decimal point.

### `place`

```python
def place(old_text: str, new_text: str, p: RenderParams, origin: tuple[float, float], mode: str, free_left: float=1000000000.0, free_right: float=1000000000.0) -> Placement
```

Position new text according to the layout mode.

Calls: `text_renderer.render`, `_decimal_x`, `Placement`

## core/src/reglyph_core/render/patchmatch.py

Exemplar-based hole filling with PatchMatch (content-aware fill) in pure NumPy / OpenCV; same seed, same result; only pixels in the hole change.

Source: [core/src/reglyph_core/render/patchmatch.py](../../../core/src/reglyph_core/render/patchmatch.py)

### `class NoSource(Exception)`

Not enough clean background.

### `_offsets`

```python
def _offsets(r: int) -> np.ndarray
```

Relative coordinates within a patch.

### `_dist`

```python
def _dist(img: np.ndarray, w: np.ndarray, pts: np.ndarray, src: np.ndarray) -> np.ndarray
```

Batched weighted patch differences.

### `class _Search`

PatchMatch search state.

#### `_Search.__init__`

```python
def __init__(self, f, w, valid, sources, rng)
```

Keep image, weights, valid sources and random generator.

#### `_Search.ok`

```python
def ok(self, c: np.ndarray) -> np.ndarray
```

Whether candidate sources are valid.

#### `_Search.run`

```python
def run(self, pts: np.ndarray, best: np.ndarray, nnf: np.ndarray, coherence: float) -> np.ndarray
```

Propagation plus random search, updating best sources.

Calls: `_dist`, `interrupt.check`, `improve`

#### `_Search.run.improve`

```python
def improve(cand, penalty)
```

Adopt a candidate if better.

Calls: `self.ok`, `_dist`

### `fill`

```python
def fill(img: np.ndarray, hole: np.ndarray, avoid: np.ndarray, seed: int) -> tuple[np.ndarray, float]
```

Main function: fill ring by ring from the edge inward, refine, heal brightness and add grain; return image and patch difference.

Calls: `NoSource`, `_Search`, `interrupt.check`, `interrupt.draft`, `_vote`, `_heal`, `_grain`

### `_vote`

```python
def _vote(f: np.ndarray, hl: np.ndarray, dom: np.ndarray, src: np.ndarray, cost: np.ndarray) -> None
```

Blend seams by weighted vote of patches covering each pixel.

### `_heal`

```python
def _heal(f: np.ndarray, hl: np.ndarray, clean: np.ndarray, sigma: float=2.0) -> None
```

Spread the brightness difference at the hole edge smoothly inward.

### `_grain`

```python
def _grain(f: np.ndarray, hl: np.ndarray, clean: np.ndarray, rng: np.random.Generator) -> None
```

Add back fine grain lost by voting.

## core/src/reglyph_core/render/raster_edit.py

Replaces one text line in an image: erase old text, decide position, draw new text. Only changed characters are touched; same-length number edits replace slot by slot; glyphs are copied from this line / page first; seal text or text under a seal is refused. Reproducible.

Source: [core/src/reglyph_core/render/raster_edit.py](../../../core/src/reglyph_core/render/raster_edit.py)

### `class LineGeometry`

Quad and character boxes of the old line (image pixels).

Fields: `quad`, `chars`

### `class RasterOutcome`

Result status of an edit (ok, overflow, complex_background, stamp, …).

Fields: `status`, `detail`, `overflow_px`, `bbox`, `banked`

### `params_to_dict`

```python
def params_to_dict(p: RenderParams) -> dict
```

Render parameters to a storable dict.

### `params_from_dict`

```python
def params_from_dict(d: dict) -> RenderParams
```

The reverse.

Calls: `text_renderer.RenderParams`, `text_renderer.FaceRef`

### `_flat_paper`

```python
def _flat_paper(crop: np.ndarray, bg: np.ndarray) -> bool
```

Whether the paper is completely noise-free.

Calls: `_ink_gray`

### `class Ink`

Draws glyphs onto paper by multiplying, adding matching grain.

#### `Ink.__init__`

```python
def __init__(self, crop: np.ndarray, ink: np.ndarray, near: np.ndarray, seed: int, blur: float=0.0, strokes: np.ndarray | None=None)
```

Measure paper colour and grain strength.

Calls: `_flat_paper`

#### `Ink._noise`

```python
def _noise(self, shape) -> np.ndarray
```

Generate grain like the image's.

#### `Ink.draw_alpha`

```python
def draw_alpha(self, out: np.ndarray, alpha: np.ndarray, x: int, y: int, color, copied: bool=False) -> np.ndarray
```

Draw an alpha image in a colour.

Calls: `self._noise`

#### `Ink.draw`

```python
def draw(self, out: np.ndarray, r, p: RenderParams, at: tuple[float, float]) -> np.ndarray
```

Draw a rendering at a baseline position (sub-pixel).

Calls: `self.draw_alpha`

### `_paper`

```python
def _paper(crop: np.ndarray, ink: np.ndarray, line_region: np.ndarray)
```

Paper colour around the line.

### `_cells`

```python
def _cells(boxes, idx, band, shape) -> np.ndarray
```

Mask of given character columns.

### `_line_ink_color`

```python
def _line_ink_color(crop: np.ndarray, ink: np.ndarray, line_region: np.ndarray)
```

Ink colour of the line.

### `_under_stamp`

```python
def _under_stamp(crop: np.ndarray, region: np.ndarray, text_color, paper) -> bool
```

Whether the area to change is covered by a seal.

### `_pen`

```python
def _pen(origin: tuple[float, float], d: float, rotation_deg: float) -> tuple[float, float]
```

Point at distance d along a tilted baseline.

### `_level`

```python
def _level(pixels: np.ndarray, geo: LineGeometry, p: RenderParams, origin: tuple[float, float])
```

Zero out noise tilt on nearly level lines.

Calls: `_ink`

### `_ink`

```python
def _ink(crop: np.ndarray, rows: slice | None=None) -> np.ndarray
```

Otsu ink mask.

### `_ink_gray`

```python
def _ink_gray(bgr: np.ndarray) -> np.ndarray
```

Gray used to cut glyphs (brightest channel on coloured ground).

### `_drop_outsiders`

```python
def _drop_outsiders(alpha: np.ndarray, expected: np.ndarray) -> None
```

Remove fragments mostly belonging to a neighbour from a cut glyph.

### `_bank`

```python
def _bank(crop, ink, geo: LineGeometry, old_text, p: RenderParams, origin, off, text_color, bg_lum)
```

Extract a glyph bank from this line (located by the fitted rendering).

Calls: `text_renderer.render`, `_ink_gray`, `_pen`, `_drop_outsiders`

### `_drop_neighbours`

```python
def _drop_neighbours(alpha: np.ndarray, strip: np.ndarray, window: tuple[int, int], paper: float, dark: float, chars, k: int, lh: float) -> None
```

Remove neighbour ink reaching into a cut window.

### `_ink_columns`

```python
def _ink_columns(pixels: np.ndarray, quad: np.ndarray, chars, lh: float) -> dict[int, tuple[float, float]] | None
```

Read each character's columns from the ink.

Calls: `_token_boxes`, `_ink`

### `_cell_window`

```python
def _cell_window(seg: dict, k: int, lh: float, W: int) -> tuple[int, int]
```

Range from a character to the middle of the blanks beside it.

### `_ink_boost`

```python
def _ink_boost(gray: np.ndarray, line_region: np.ndarray, strokes: np.ndarray, bg_lum: float, rendered: np.ndarray) -> float
```

How much to darken rendered text to look like the original print.

### `_clean_paper`

```python
def _clean_paper(crop: np.ndarray, ink: np.ndarray, line_region: np.ndarray) -> bool
```

Whether paper is clean enough to copy character cells directly.

Calls: `_ink_gray`

### `_main_run`

```python
def _main_run(mass: np.ndarray, lh: float) -> tuple[list[list[int]], list[int], int]
```

Group inked rows into runs and find the body.

### `_body_height`

```python
def _body_height(on: np.ndarray, lh: float) -> int
```

Height of a glyph body.

Calls: `_main_run`

### `_drawn_height`

```python
def _drawn_height(coverage: np.ndarray) -> int
```

Height of a rendered glyph.

### `_right_size`

```python
def _right_size(on: np.ndarray, want: float | None, lh: float) -> bool
```

Whether a glyph about to be drawn has a reasonable height.

Calls: `_body_height`

### `_drop_stray_rows`

```python
def _drop_stray_rows(alpha: np.ndarray, ch: str, lh: float) -> None
```

Remove ink above/below in a window that does not belong to the glyph.

Calls: `_main_run`

### `donor_glyphs`

```python
def donor_glyphs(pixels: np.ndarray, lines, wanted: set[str], min_conf: float=DONOR_MIN_CONF) -> dict[str, dict]
```

Cut missing glyphs from other lines of the page (PNG alpha, storable in the record for replay).

Calls: `_ink_columns`, `_cell_window`, `_ink_gray`, `_drop_neighbours`, `_drop_stray_rows`

### `_stroke_width`

```python
def _stroke_width(mask: np.ndarray) -> float
```

Typical stroke width of a binary glyph.

### `_match_weight`

```python
def _match_weight(coverage: np.ndarray, width_ratio: float, density: float) -> np.ndarray
```

Adjust rendered glyphs to the line's stroke thickness and density.

Calls: `_stroke_width`

### `_donor_alpha`

```python
def _donor_alpha(d: dict, ink_h: float) -> tuple[np.ndarray, int, int, int, int]
```

Scale a borrowed glyph to a given ink height.

### `_shared`

```python
def _shared(old_text: str, new_text: str) -> tuple[int, int]
```

Lengths of common prefix and suffix of old and new text.

### `_cell`

```python
def _cell(text: str, r, i: int) -> tuple[float, float]
```

Pen range of a character on the line.

### `_slots`

```python
def _slots(old_text: str, new_text: str, geo: LineGeometry) -> list[int] | None
```

Decide whether slot-by-slot replacement applies and which indexes change.

Calls: `_kind`

### `_local_blur`

```python
def _local_blur(gray: np.ndarray, mask: np.ndarray, contrast: float) -> float
```

Estimate blur from nearby edges.

### `_kind`

```python
def _kind(ch: str) -> str
```

Character kind: digit, han or other.

### `_ink_height`

```python
def _ink_height(ink: np.ndarray, box, band: tuple[int, int]) -> int | None
```

Ink height inside a box.

### `_fit_matches`

```python
def _fit_matches(ink, line_region, geo: LineGeometry, old_text: str, idx: list[int], p: RenderParams, o, off, line_h: float) -> bool
```

Whether the fitted rendering agrees with the ink of the characters to change.

Calls: `text_renderer.composite`, `text_renderer.render`, `inpaint.rules`

### `_token_boxes`

```python
def _token_boxes(ink: np.ndarray, boxes, text: str, changed: list[int], band: tuple[int, int], line_h: float) -> dict[int, tuple[float, float]] | None
```

Split words containing changed characters into per-character columns from the ink.

Calls: `inpaint.rules`, `blank_run_at`

#### `_token_boxes.blank_run_at`

```python
def blank_run_at(x: int, step: int) -> int
```

First sufficiently wide blank in a direction.

### `_ownership`

```python
def _ownership(ink: np.ndarray, boxes, text: str, changed: set[int], band: tuple[int, int], line_h: float, exact=()) -> tuple[np.ndarray, np.ndarray]
```

Divide ink between characters to erase and to keep.

Calls: `inpaint.rules`

### `_apply_slots`

```python
def _apply_slots(pixels, crop, ink, line_region, geo: LineGeometry, old_text: str, new_text: str, slots: list[int], p: RenderParams, o, off, bounds, line_h: float, use_bank: bool, dry_run: bool, donors: dict | None=None, ignore_stamp: bool=False)
```

Slot replacement: erase, then draw using this line's copies, the glyph bank, other lines' glyphs or the calibrated font, in that order.

Calls: `_token_boxes`, `_ownership`, `_under_stamp`, `_cells`, `_line_ink_color`, `_paper`, `RasterOutcome`, `interrupt.check`, `inpaint.erase`, `_bank`, `inpaint.rules`, `_local_blur`, `Ink`, `_kind`, `text_renderer.render`, `calibrated`, `_stroke_width`, `_clean_paper`, `ink_cx`, `ink_bottom`, `_body_height`, `_drawn_height`, `own_copy`, `_right_size`, `_donor_alpha`, `fit_is_off`, `_match_weight`

#### `_apply_slots.fit_is_off`

```python
def fit_is_off(k: str) -> bool
```

The line's glyphs consistently show the fitted size is off by more than a factor of two.

#### `_apply_slots.calibrated`

```python
def calibrated(ch: str) -> RenderParams
```

Calibrate font parameters from the line's glyph proportions.

Calls: `_kind`

#### `_apply_slots.ink_bottom`

```python
def ink_bottom(r) -> float
```

Rendered ink bottom relative to the baseline.

#### `_apply_slots.ink_cx`

```python
def ink_cx(r) -> float
```

Rendered ink centre relative to the pen position.

#### `_apply_slots.own_copy`

```python
def own_copy(out: np.ndarray, i: int, at_x: float, want: float | None) -> np.ndarray | None
```

Reuse the pixels of the same digit already on the line.

Calls: `_cell_window`, `_ink_gray`, `_right_size`

### `_han_copies`

```python
def _han_copies(crop, ink, line_region, geo: LineGeometry, old_text: str, new_text: str, redraw: set[int], off, bg_lum: float, line_h: float) -> dict[int, tuple]
```

Reuse pixels of Han characters already on the line.

Calls: `inpaint.rules`, `_kind`, `cell`, `_ink_gray`

#### `_han_copies.cell`

```python
def cell(k: int) -> tuple[int, int, np.ndarray] | None
```

Column range and ink columns of a character.

### `apply`

```python
def apply(pixels: np.ndarray, geo: LineGeometry, old_text: str, new_text: str, p: RenderParams, origin: tuple[float, float], mode: str, allow_overflow: bool=False, use_bank: bool=True, dry_run: bool=False, span: bool=False, donors: dict | None=None, ignore_stamp: bool=False, inverted: bool=False) -> tuple[RasterOutcome, np.ndarray | None]
```

Main function of image line editing: check seals, collect glyphs, measure space, choose slot or whole-line path, erase, redraw; return outcome and new pixels. `inverted`: the text is lighter than what is around it (a white or coloured logo on a dark band); the editor reads ink as darker than paper, so it works on the negative and turns the result back, with `p` and `donors` of the negative too (`inverse.light_text`); seals are judged on the colours as they are.

Calls: `_apply`, `seals.seal_content`, `RasterOutcome`

### `_apply`

```python
def _apply(pixels: np.ndarray, geo: LineGeometry, old_text: str, new_text: str, p: RenderParams, origin: tuple[float, float], mode: str, allow_overflow: bool=False, use_bank: bool=True, dry_run: bool=False, span: bool=False, donors: dict | None=None, ignore_stamp: bool=False) -> tuple[RasterOutcome, np.ndarray | None]
```

The body of `apply` (text darker than paper).

Calls: `seals.seal_content`, `RasterOutcome`, `donor_glyphs`, `_level`, `text_renderer.render`, `_ink`, `inpaint.rules`, `_slots`, `_clean_paper`, `_fit_matches`, `_apply_slots`, `layout.place`, `_shared`, `_kind`, `_cell`, `_pen`, `_under_stamp`, `_line_ink_color`, `_paper`, `_ownership`, `interrupt.check`, `inpaint.erase`, `_bank`, `_local_blur`, `Ink`, `_ink_boost`, `text_renderer.composite`, `_han_copies`, `_donor_alpha`, `_right_size`, `_drawn_height`

## core/src/reglyph_core/render/text_renderer.py

The only renderer for image/scan text: HarfBuzz shaping, FreeType rasterising (4× supersampling, no hinting), shared by preview and export. Native PDF text is not drawn here.

Source: [core/src/reglyph_core/render/text_renderer.py](../../../core/src/reglyph_core/render/text_renderer.py)

### `class FaceRef`

Font file path and face index.

Fields: `path`, `index`

### `class RenderParams`

Appearance parameters of a text line in an image.

Fields: `face`, `size_px`, `h_scale`, `tracking_px`, `rotation_deg`, `skew_deg`, `color`, `opacity`, `blur_sigma`, `variations`

#### `RenderParams.with_`

```python
def with_(self, **kw) -> RenderParams
```

Copy with some parameters overridden.

### `class ShapedGlyph`

Shaped glyph with offsets.

Fields: `gid`, `cluster`, `x_advance`, `x_offset`, `y_offset`

### `class Rendered`

Coverage image, baseline origin, advance and per-character starts.

Fields: `coverage`, `origin`, `advance`, `char_x`

### `_hb_font`

```python
def _hb_font(path: str, index: int)
```

Cached HarfBuzz font.

### `_ft_face`

```python
def _ft_face(path: str, index: int)
```

Cached FreeType face.

### `_covered`

```python
def _covered(font, text: str) -> str
```

Use half-width forms when the face lacks full-width ones.

### `shape`

```python
def shape(face: FaceRef, text: str, size_px: float, variations=()) -> list[ShapedGlyph]
```

HarfBuzz shaping.

Calls: `_hb_font`, `_covered`, `ShapedGlyph`

### `_glyph_bitmap`

```python
def _glyph_bitmap(face: FaceRef, gid: int, size_ss: float, h_scale: float, skew: float)
```

Rasterise one glyph with FreeType.

Calls: `_ft_face`

### `render`

```python
def render(text: str, p: RenderParams) -> Rendered
```

Render a line (rotation, blur, downsampling).

Calls: `shape`, `_glyph_bitmap`, `Rendered`

### `composite`

```python
def composite(bg: np.ndarray, r: Rendered, p: RenderParams, at: tuple[float, float]) -> np.ndarray
```

Composite a rendering onto a BGR image in a colour.
