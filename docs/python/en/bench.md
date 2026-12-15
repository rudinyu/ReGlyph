# Performance and accuracy evaluation

[← Index](README.md) | [Guide](guide.md) | [中文](../bench.md)

- [`core/bench/bench_spike_a.py`](#corebenchbench_spike_apy)
- [`core/bench/bench_spike_c.py`](#corebenchbench_spike_cpy)
- [`core/bench/eval_dataset.py`](#corebencheval_datasetpy)
- [`core/bench/spike_d_rebuild.py`](#corebenchspike_d_rebuildpy)

## core/bench/bench_spike_a.py

Spike A timings: hit test, in-memory edit with region preview, export.

Source: [core/bench/bench_spike_a.py](../../../core/bench/bench_spike_a.py)

### `load_gen`

```python
def load_gen()
```

Load the test PDF generator module.

### `point`

```python
def point(ann, page, ch)
```

User coordinates of a character's centre.

### `ms`

```python
def ms(samples)
```

Format p50 / p95 milliseconds.

### `bench`

```python
def bench(pdf: Path, ann: dict, out_dir: Path, n: int=200) -> dict
```

Time each step on a PDF.

Calls: `mupdf_backend.PdfDocument`, `point`

### `bench_300`

```python
def bench_300(pdf: Path, ann: dict, out_dir: Path) -> dict
```

Time again after growing to 300 pages.

Calls: `mupdf_backend.PdfDocument`, `point`

### `main`

```python
def main()
```

Generate test files and run.

Calls: `load_gen`, `bench`, `ms`, `bench_300`

## core/bench/bench_spike_c.py

Spike C: PP-OCRv5 ONNX recognition accuracy (CER, cross-script swaps) and speed.

Source: [core/bench/bench_spike_c.py](../../../core/bench/bench_spike_c.py)

### `align`

```python
def align(ref: str, hyp: str) -> tuple[int, list[tuple[str, str]]]
```

Edit distance and substitutions.

### `is_cross_script`

```python
def is_cross_script(ref: str, hyp: str, script: str) -> bool
```

Whether a misreading is the other-script counterpart.

### `pct`

```python
def pct(xs, p)
```

Percentile.

### `accuracy`

```python
def accuracy(rec: PpOcrRecognizer, samples: list[dict], root: Path) -> dict
```

Accuracy and errors by group.

Calls: `align`, `is_cross_script`

### `speed`

```python
def speed(model: str, samples: list[dict], root: Path, providers, threads, n=150) -> dict
```

Time recogniser load and inference.

Calls: `ppocr_onnx.PpOcrRecognizer`, `pct`

### `det_speed`

```python
def det_speed(model: str, providers, threads, n=30) -> dict
```

Time the detector.

Calls: `ppocr_onnx.PpOcrDetector`, `pct`

### `main`

```python
def main() -> None
```

Command-line entry.

Calls: `speed`, `det_speed`, `ppocr_onnx.PpOcrRecognizer`, `accuracy`

## core/bench/eval_dataset.py

Phase 10 evaluation through the product's own code paths: OCR CER, cross-script swaps, box IoU, font identification, layout invariance, image edit results, object preservation.

Source: [core/bench/eval_dataset.py](../../../core/bench/eval_dataset.py)

### `levenshtein`

```python
def levenshtein(a: str, b: str) -> int
```

Edit distance.

### `substitutions`

```python
def substitutions(a: str, b: str) -> list[tuple[str, str]]
```

Aligned substitution pairs.

### `fold`

```python
def fold(s: str) -> str
```

Fold width and case, drop spaces.

### `box_iou`

```python
def box_iou(a, b) -> float
```

Axis-aligned box IoU.

### `quad_iou`

```python
def quad_iou(a, b) -> float
```

Convex quad IoU.

### `quad_box`

```python
def quad_box(q) -> tuple[float, float, float, float]
```

Bounding box of a quad.

### `ssim`

```python
def ssim(a: np.ndarray, b: np.ndarray) -> float
```

Structural similarity.

### `family_key`

```python
def family_key(name: str) -> str
```

Treat near-identical font families as one.

### `eval_scans`

```python
def eval_scans(root: Path, scans: list[dict], quick: bool) -> dict
```

Evaluate scan samples (OCR, boxes, fonts, reproduction similarity).

Calls: `pipeline.OcrPipeline`, `models.find_models`, `index.FontIndex`, `script.detect`, `box_iou`, `quad_box`, `quad_iou`, `flagged_with`, `levenshtein`, `fold`, `substitutions`, `script.char_script`, `match.CharBox`, `match.match`, `family_key`, `match._snap_to_gaps`, `match._binarize`, `inverse.rerank`, `text_renderer.composite`, `text_renderer.render`, `ssim`, `rate`

#### `eval_scans.flagged_with`

```python
def flagged_with(sc)
```

Characters the app would flag under a given document script.

Calls: `script.suspect_chars`

#### `eval_scans.rate`

```python
def rate(b)
```

CER of a bucket.

### `_render_all`

```python
def _render_all(path: Path, scale: float) -> list[np.ndarray]
```

Render a whole PDF.

### `_objects`

```python
def _objects(path: Path) -> dict
```

Extract bookmarks, links and image data for comparison.

### `eval_native`

```python
def eval_native(root: Path, docs: list[dict]) -> dict
```

Edit numbers in native PDFs, save, compare layout.

Calls: `edit_session.EditSession`, `_render_all`, `_objects`

### `class _Rpc`

JSON-RPC client starting the core as the product does.

#### `_Rpc.__init__`

```python
def __init__(self, cache: Path)
```

Start the process.

Calls: `self._read`

#### `_Rpc._read`

```python
def _read(self)
```

Read replies.

#### `_Rpc.__call__`

```python
def __call__(self, method: str, timeout: float=300, **params)
```

Send a request and wait.

#### `_Rpc.close`

```python
def close(self)
```

Close.

### `_squash`

```python
def _squash(t: str) -> str
```

Fold and drop spaces.

Calls: `fold`

### `_segment`

```python
def _segment(text: str, changed: list[int]) -> tuple[int, int]
```

Range of changed characters.

### `eval_raster`

```python
def eval_raster(root: Path, scans: list[dict], dpis: tuple[int, ...], per_kind: int | None) -> dict
```

End-to-end evaluation of scanned image edits.

Calls: `pipeline.OcrPipeline`, `models.find_models`, `_Rpc`, `_segment`, `_squash`, `ssim`, `summary`

#### `eval_raster.summary`

```python
def summary(rs: list[dict]) -> dict
```

Summarise results.

### `verdicts`

```python
def verdicts(r: dict) -> list[tuple[str, object, object, bool]]
```

Each metric against its threshold.

Calls: `cer_of`

#### `verdicts.cer_of`

```python
def cer_of(b)
```

CER of a bucket.

### `markdown`

```python
def markdown(r: dict) -> str
```

Produce a Markdown report.

Calls: `verdicts`

### `main`

```python
def main() -> int
```

Command-line entry.

Calls: `eval_raster`, `eval_scans`, `eval_native`, `verdicts`, `markdown`

## core/bench/spike_d_rebuild.py

Spike D: take a scanned page apart into a background and text objects, rebuild it as layered PDF (pixels / font) and SVG, and measure appearance and text against a control.

Source: [core/bench/spike_d_rebuild.py](../../../core/bench/spike_d_rebuild.py)

### `runs`

```python
def runs(gray: np.ndarray, line) -> list[Run]
```

An OCR line with the spaces dropped at script boundaries put back, cut into runs at very wide gaps.

### `fit_line`

```python
def fit_line(img: np.ndarray, gray: np.ndarray, line: Run, index: FontIndex, script: str) -> TextObject | None
```

Font and render parameters of one run (the steps of the RPC's `_raster_fit`).

Calls: `match.trim_to_text`, `match.match`, `substitute.usual_faces`, `inverse.rerank`

### `erase_line`

```python
def erase_line(bg: np.ndarray, quad, seed: int) -> tuple[np.ndarray, tuple[int, int, int, int]]
```

Erase one run's ink the way an image edit does; returns the pixels replaced.

Calls: `inpaint.erase`

### `cutout`

```python
def cutout(scan: np.ndarray, bg: np.ndarray, mask: np.ndarray, contrast: float) -> tuple[tuple, np.ndarray]
```

The scan's pixels as RGBA that gives the scan back over the background.

### `analyse`

```python
def analyse(img: np.ndarray, index: FontIndex, pipe: OcrPipeline, timing: dict)
```

Find text objects and seals, fit fonts, make the background.

Calls: `runs`, `fit_line`, `seals.find`, `erase_line`, `cutout`

### `write_pdf`

```python
def write_pdf(path: Path, bg: np.ndarray, objs, seal_objs, index: FontIndex, s: float, mode: str) -> dict
```

Write a layered PDF: `pixels` (pixel objects + invisible text) or `font` (real text with embedded font subsets).

Calls: `embed.FallbackFonts`, `text_op`

### `write_svg`

```python
def write_svg(path: Path, bg: np.ndarray, objs, seal_objs) -> dict
```

Write an SVG with Inkscape layers and base64-embedded font subsets.

### `main`

```python
def main() -> int
```

Command-line entry: take apart, rebuild, measure (with the control) and write the report.

Calls: `analyse`, `write_pdf`, `write_svg`, `compare`, `composite_objects`
