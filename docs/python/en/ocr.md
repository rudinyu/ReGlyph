# OCR

[← Index](README.md) | [Guide](guide.md) | [中文](../ocr.md)

- [`core/src/reglyph_core/ocr/__init__.py`](#coresrcreglyph_coreocr__init__py)
- [`core/src/reglyph_core/ocr/models.py`](#coresrcreglyph_coreocrmodelspy)
- [`core/src/reglyph_core/ocr/pipeline.py`](#coresrcreglyph_coreocrpipelinepy)
- [`core/src/reglyph_core/ocr/ppocr_onnx.py`](#coresrcreglyph_coreocrppocr_onnxpy)
- [`core/src/reglyph_core/ocr/seals.py`](#coresrcreglyph_coreocrsealspy)

## core/src/reglyph_core/ocr/__init__.py

Empty package marker.

Source: [core/src/reglyph_core/ocr/__init__.py](../../../core/src/reglyph_core/ocr/__init__.py)

## core/src/reglyph_core/ocr/models.py

Where OCR models are and which execution provider to use: `REGLYPH_MODEL_DIR`, packaged folder, then `models/` in the source tree; Core ML for the recogniser on macOS, CPU elsewhere.

Source: [core/src/reglyph_core/ocr/models.py](../../../core/src/reglyph_core/ocr/models.py)

### `model_dirs`

```python
def model_dirs() -> list[Path]
```

Folders to search for models.

### `rec_providers`

```python
def rec_providers() -> list[str]
```

ONNX Runtime providers for the recogniser (CPU can be forced).

### `find_models`

```python
def find_models() -> OcrModels | None
```

First complete model set (detector, recogniser, dictionary), or None.

Calls: `model_dirs`, `pipeline.OcrModels`, `rec_providers`

## core/src/reglyph_core/ocr/pipeline.py

PP-OCRv5 detection + recognition pipeline: image in, text lines out (quads, text, confidence, per-character quads, all in image pixels). Includes table column splitting, half-size re-reading, restoring dropped punctuation and thousands commas, and a look-alike lexicon; vertical text is not recognised.

Source: [core/src/reglyph_core/ocr/pipeline.py](../../../core/src/reglyph_core/ocr/pipeline.py)

### `_wide`

```python
def _wide(c: str) -> bool
```

Whether a wide character (excluding CJK punctuation).

### `_gap_punct`

```python
def _gap_punct(results: list[RecResult], f0: int, f1: int) -> tuple[str, float]
```

Most probable CJK punctuation in a range of CTC frames.

### `restore_punct`

```python
def restore_punct(r: RecResult, others: list[RecResult]=()) -> list[tuple[RecChar, tuple[str, ...] | None]]
```

Restore Chinese punctuation dropped by decoding, turn a near-"。" "·" back, and flag them.

Calls: `_wide`, `_gap_punct`, `ppocr_onnx.RecChar`

### `_comma_p`

```python
def _comma_p(results: list[RecResult], f0: int, f1: int) -> float
```

Highest comma probability in a range.

### `restore_commas`

```python
def restore_commas(pairs: list[tuple[RecChar, tuple[str, ...] | None]], r: RecResult, others: list[RecResult]=()) -> list[tuple[RecChar, tuple[str, ...] | None]]
```

Thousands commas: full-width to half-width, restore dropped ones.

Calls: `digit`, `ppocr_onnx.RecChar`, `_comma_p`

#### `restore_commas.digit`

```python
def digit(k)
```

Whether a position is a digit.

### `_strip_punct`

```python
def _strip_punct(t: str) -> str
```

Remove punctuation.

### `_swaps_script`

```python
def _swaps_script(full: str, half: str) -> bool
```

Whether the half-size reading swaps characters to the other script.

Calls: `script.counterparts`

### `better_reading`

```python
def better_reading(full: RecResult, half: RecResult) -> bool
```

Whether the half-size reading should replace the original.

Calls: `_strip_punct`, `_swaps_script`

### `apply_lexicon`

```python
def apply_lexicon(chars: list[OcrChar]) -> list[OcrChar]
```

Fix look-alike misreadings with a lexicon, keeping the original reading as an alternative.

Calls: `OcrChar`

### `class OcrChar`

One recognised character: quad, confidence, flags, alternatives.

Fields: `char`, `quad`, `confidence`, `flags`, `alternatives`

### `class OcrLine`

One text line: quad, confidence, characters, orientation, reading order.

Fields: `text`, `quad`, `confidence`, `chars`, `orientation`, `reading_order`

### `class DetParams`

Detection post-processing parameters.

Fields: `thresh`, `box_thresh`, `unclip_ratio`, `min_size`, `max_candidates`, `max_side`, `min_line_conf`

### `_order`

```python
def _order(pts: np.ndarray) -> np.ndarray
```

Order four points as top-left, top-right, bottom-right, bottom-left.

### `_box_score`

```python
def _box_score(prob: np.ndarray, box: np.ndarray) -> float
```

Mean probability inside a box.

### `boxes_from_prob`

```python
def boxes_from_prob(prob: np.ndarray, p: DetParams, scale_x: float, scale_y: float) -> list[np.ndarray]
```

DB post-processing: probability map → expanded quads.

Calls: `_box_score`, `_order`

### `drop_overlapping`

```python
def drop_overlapping(boxes: list[np.ndarray], max_shared: float=0.3) -> list[np.ndarray]
```

Remove small boxes mostly covered by larger ones.

### `trim_overlaps`

```python
def trim_overlaps(boxes: list[np.ndarray]) -> list[np.ndarray]
```

When two boxes in a row overlap slightly, shorten the smaller.

Calls: `sub_quad`

### `reading_order`

```python
def reading_order(boxes: list[np.ndarray]) -> list[np.ndarray]
```

Sort top to bottom, left to right.

### `crop_quad`

```python
def crop_quad(img: np.ndarray, quad: np.ndarray) -> np.ndarray
```

Perspective-correct crop of a quad.

### `_lerp`

```python
def _lerp(a: np.ndarray, b: np.ndarray, t: float) -> np.ndarray
```

Linear interpolation.

### `sub_quad`

```python
def sub_quad(quad: np.ndarray, u0: float, u1: float, v0: float, v1: float) -> Quad
```

Sub-region of a quad at given fractions.

Calls: `at`

#### `sub_quad.at`

```python
def at(u: float, v: float) -> np.ndarray
```

Point at relative coordinates (u, v) inside the quad.

Calls: `_lerp`

### `ink_extent`

```python
def ink_extent(crop: np.ndarray) -> tuple[float, float, float, float]
```

Fraction of a crop actually holding ink (long rules ignored).

### `column_pieces`

```python
def column_pieces(crop: np.ndarray) -> list[tuple[float, float]]
```

Split a line at large blanks (table columns); widely spaced words stay one line.

### `_box`

```python
def _box(q) -> tuple[float, float, float, float]
```

Bounding box of a quad.

### `_is_han`

```python
def _is_han(c: str) -> bool
```

Whether a Han character.

### `merge_spaced_chars`

```python
def merge_spaced_chars(lines: list) -> list
```

Merge very widely spaced single Han characters of a row back into one line (合　　計).

Calls: `_is_han`, `_box`, `OcrLine`

### `char_quads`

```python
def char_quads(quad: np.ndarray, crop_w: int, spans: list[tuple[float, float]]) -> list[Quad]
```

Map horizontal ranges in a crop back onto the original quad.

Calls: `_lerp`

### `class OcrModels`

Model paths and providers.

Fields: `det`, `rec`, `dictionary`, `rec_providers`

#### `OcrModels.id`

```python
def id(self) -> str
```

Identifier string of the model set (used in cache keys).

### `class OcrPipeline`

The OCR pipeline object.

#### `OcrPipeline.__init__`

```python
def __init__(self, models: OcrModels, params: DetParams | None=None)
```

Load the detection and recognition models.

Calls: `DetParams`, `ppocr_onnx.PpOcrDetector`, `ppocr_onnx.PpOcrRecognizer`

#### `OcrPipeline.detect`

```python
def detect(self, img: np.ndarray) -> list[np.ndarray]
```

Detect text boxes, tidy and sort them.

Calls: `boxes_from_prob`, `reading_order`, `trim_overlaps`, `drop_overlapping`

#### `OcrPipeline.recognize_quads`

```python
def recognize_quads(self, img: np.ndarray, quads: list[np.ndarray], batch: int=8) -> list[OcrLine]
```

Recognise given boxes: column split, batched recognition, half-size re-read, punctuation restore, lexicon, assemble.

Calls: `crop_quad`, `column_pieces`, `sub_quad`, `OcrLine`, `_quad`, `better_reading`, `ink_extent`, `restore_commas`, `restore_punct`, `OcrChar`, `apply_lexicon`, `merge_spaced_chars`

#### `OcrPipeline.prepare`

```python
def prepare(img: np.ndarray) -> np.ndarray
```

Input preprocessing: to BGR, make seal ink transparent.

Calls: `seals.see_through`

#### `OcrPipeline.run`

```python
def run(self, img: np.ndarray) -> list[OcrLine]
```

Full pipeline: preprocess → detect → recognise.

Calls: `self.prepare`, `self.recognize_quads`, `self.detect`

### `_quad`

```python
def _quad(q: np.ndarray) -> Quad
```

Round quad coordinates to two decimals.

### `quad_iou`

```python
def quad_iou(a: Quad, b: Quad) -> float
```

IoU of two quads.

## core/src/reglyph_core/ocr/ppocr_onnx.py

Runs PP-OCRv5 recognition and detection on ONNX Runtime; only CPU and Core ML are allowed (cloud providers refused). Outputs the glyphs it sees, with no Traditional/Simplified conversion.

Source: [core/src/reglyph_core/ocr/ppocr_onnx.py](../../../core/src/reglyph_core/ocr/ppocr_onnx.py)

### `class RecChar`

Recognised character and horizontal range.

Fields: `char`, `confidence`, `x0`, `x1`

### `class RecResult`

Recognition result of a line (with CTC frames and punctuation probabilities).

Fields: `text`, `confidence`, `chars`, `frames`, `punct`, `scale`

### `_session`

```python
def _session(model: Path, providers: list[str] | None, threads: int | None) -> ort.InferenceSession
```

Create an ONNX session; raise for a disallowed provider.

### `class PpOcrRecognizer`

Text line recogniser.

#### `PpOcrRecognizer.__init__`

```python
def __init__(self, model: str | Path, dictionary: str | Path, providers: list[str] | None=None, threads: int | None=None)
```

Load model and dictionary.

Calls: `_session`

#### `PpOcrRecognizer._prepare`

```python
def _prepare(img: np.ndarray, target_w: int) -> tuple[np.ndarray, float]
```

Resize to height 48, normalise, pad on the right with zeros.

#### `PpOcrRecognizer._target_w`

```python
def _target_w(imgs: list[np.ndarray]) -> int
```

Common width of a batch.

#### `PpOcrRecognizer._decode`

```python
def _decode(self, probs: np.ndarray, back_scale: float) -> RecResult
```

CTC greedy decoding with per-character positions and confidences.

Calls: `RecChar`, `RecResult`

#### `PpOcrRecognizer.recognize`

```python
def recognize(self, img: np.ndarray) -> RecResult
```

Recognise one line image.

Calls: `self.recognize_batch`

#### `PpOcrRecognizer.recognize_batch`

```python
def recognize_batch(self, imgs: list[np.ndarray]) -> list[RecResult]
```

Recognise a batch.

Calls: `self._target_w`, `self._prepare`, `self._decode`

### `class PpOcrDetector`

Text detection model.

#### `PpOcrDetector.__init__`

```python
def __init__(self, model: str | Path, providers: list[str] | None=None, threads: int | None=None, limit_side: int=960)
```

Load the model.

Calls: `_session`

#### `PpOcrDetector.prob_map`

```python
def prob_map(self, img: np.ndarray) -> np.ndarray
```

Text probability map.

## core/src/reglyph_core/ocr/seals.py

Lets OCR read text under red / blue seals (changes only the OCR input, never the document) and tells whether a clicked point is the seal's own content.

Source: [core/src/reglyph_core/ocr/seals.py](../../../core/src/reglyph_core/ocr/seals.py)

### `class Seal`

Seal box and colour.

Fields: `box`, `color`

### `_hue_mask`

```python
def _hue_mask(hsv: np.ndarray, ranges) -> np.ndarray
```

Mask of saturated ink in a hue range.

### `_framed`

```python
def _framed(m: np.ndarray, rays: int=48) -> float
```

Share of directions with ink at the outer edge (≈1 for a ring or frame).

### `find`

```python
def find(img: np.ndarray) -> list[tuple[Seal, np.ndarray]]
```

Find seals in an image with their ink masks.

Calls: `_hue_mask`, `_framed`, `Seal`

### `see_through`

```python
def see_through(img: np.ndarray) -> tuple[np.ndarray, list[Seal]]
```

Image with seal ink made transparent, and the seals.

Calls: `find`, `_hue_mask`

### `_wide_level_box`

```python
def _wide_level_box(m: np.ndarray) -> bool
```

Whether a level oblong box (a form box, not a seal).

Calls: `side`

#### `_wide_level_box.side`

```python
def side(a: np.ndarray, length: int) -> bool
```

Whether there is a long straight line near either end of a direction.

### `_has_frame`

```python
def _has_frame(m: np.ndarray, lh: float) -> bool
```

Whether the area contains a large hollow frame or ring.

Calls: `_wide_level_box`

### `seal_content`

```python
def seal_content(img: np.ndarray, point: tuple[float, float], quad: np.ndarray | None=None) -> bool
```

Whether the point (line) is a seal's own content; black text under a seal is not.

Calls: `_hue_mask`, `_wide_level_box`, `find`, `_has_frame`
