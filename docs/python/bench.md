# 效能與準確度評估

[← 回索引](README.md)｜[導讀](guide.md) | [English](en/bench.md)

- [`core/bench/bench_spike_a.py`](#corebenchbench_spike_apy)
- [`core/bench/bench_spike_c.py`](#corebenchbench_spike_cpy)
- [`core/bench/eval_dataset.py`](#corebencheval_datasetpy)
- [`core/bench/spike_d_rebuild.py`](#corebenchspike_d_rebuildpy)

## core/bench/bench_spike_a.py

Spike A 計時：命中測試、記憶體內編輯與區域預覽、匯出。

原始碼：[core/bench/bench_spike_a.py](../../core/bench/bench_spike_a.py)

### `load_gen`

```python
def load_gen()
```

載入測試 PDF 產生器模組。

### `point`

```python
def point(ann, page, ch)
```

某字元中心的 user 座標。

### `ms`

```python
def ms(samples)
```

格式化 p50／p95 毫秒。

### `bench`

```python
def bench(pdf: Path, ann: dict, out_dir: Path, n: int=200) -> dict
```

對一份 PDF 量各步驟耗時。

呼叫：`mupdf_backend.PdfDocument`、`point`

### `bench_300`

```python
def bench_300(pdf: Path, ann: dict, out_dir: Path) -> dict
```

放大到 300 頁後再量。

呼叫：`mupdf_backend.PdfDocument`、`point`

### `main`

```python
def main()
```

產生測試檔並執行。

呼叫：`load_gen`、`bench`、`ms`、`bench_300`

## core/bench/bench_spike_c.py

Spike C：PP-OCRv5 ONNX 辨識準確度（CER、繁簡互換）與速度。

原始碼：[core/bench/bench_spike_c.py](../../core/bench/bench_spike_c.py)

### `align`

```python
def align(ref: str, hyp: str) -> tuple[int, list[tuple[str, str]]]
```

編輯距離與替換字清單。

### `is_cross_script`

```python
def is_cross_script(ref: str, hyp: str, script: str) -> bool
```

誤讀是否為另一字體的對應字。

### `pct`

```python
def pct(xs, p)
```

百分位數。

### `accuracy`

```python
def accuracy(rec: PpOcrRecognizer, samples: list[dict], root: Path) -> dict
```

分組統計準確度與錯誤。

呼叫：`align`、`is_cross_script`

### `speed`

```python
def speed(model: str, samples: list[dict], root: Path, providers, threads, n=150) -> dict
```

量辨識模型載入與推論速度。

呼叫：`ppocr_onnx.PpOcrRecognizer`、`pct`

### `det_speed`

```python
def det_speed(model: str, providers, threads, n=30) -> dict
```

量偵測模型速度。

呼叫：`ppocr_onnx.PpOcrDetector`、`pct`

### `main`

```python
def main() -> None
```

命令列進入點。

呼叫：`speed`、`det_speed`、`ppocr_onnx.PpOcrRecognizer`、`accuracy`

## core/bench/eval_dataset.py

第 10 階段評估：用產品本身的程式路徑量 OCR CER、繁簡互換、框 IoU、字型辨識、版面不變性、影像編輯結果與物件保存。

原始碼：[core/bench/eval_dataset.py](../../core/bench/eval_dataset.py)

### `levenshtein`

```python
def levenshtein(a: str, b: str) -> int
```

編輯距離。

### `substitutions`

```python
def substitutions(a: str, b: str) -> list[tuple[str, str]]
```

對齊後的替換字對。

### `fold`

```python
def fold(s: str) -> str
```

全半形與大小寫摺疊並去空白。

### `box_iou`

```python
def box_iou(a, b) -> float
```

軸向框 IoU。

### `quad_iou`

```python
def quad_iou(a, b) -> float
```

凸四邊形 IoU。

### `quad_box`

```python
def quad_box(q) -> tuple[float, float, float, float]
```

四邊形外接框。

### `ssim`

```python
def ssim(a: np.ndarray, b: np.ndarray) -> float
```

結構相似度。

### `family_key`

```python
def family_key(name: str) -> str
```

把近似相同的字型家族視為一個。

### `eval_scans`

```python
def eval_scans(root: Path, scans: list[dict], quick: bool) -> dict
```

掃描樣本評估（OCR、框、字型、重現相似度）。

呼叫：`pipeline.OcrPipeline`、`models.find_models`、`index.FontIndex`、`script.detect`、`box_iou`、`quad_box`、`quad_iou`、`flagged_with`、`levenshtein`、`fold`、`substitutions`、`script.char_script`、`match.CharBox`、`match.match`、`family_key`、`match._snap_to_gaps`、`match._binarize`、`inverse.rerank`、`text_renderer.composite`、`text_renderer.render`、`ssim`、`rate`

#### `eval_scans.flagged_with`

```python
def flagged_with(sc)
```

在指定文件字體下，app 會標為可疑的字元集合。

呼叫：`script.suspect_chars`

#### `eval_scans.rate`

```python
def rate(b)
```

某分組的 CER。

### `_render_all`

```python
def _render_all(path: Path, scale: float) -> list[np.ndarray]
```

渲染整份 PDF。

### `_objects`

```python
def _objects(path: Path) -> dict
```

擷取書籤、連結、影像資料以供比較。

### `eval_native`

```python
def eval_native(root: Path, docs: list[dict]) -> dict
```

原生 PDF 改數字存檔後比對版面。

呼叫：`edit_session.EditSession`、`_render_all`、`_objects`

### `class _Rpc`

以產品方式啟動 core 的 JSON-RPC 客戶端。

#### `_Rpc.__init__`

```python
def __init__(self, cache: Path)
```

啟動行程。

呼叫：`self._read`

#### `_Rpc._read`

```python
def _read(self)
```

讀回覆。

#### `_Rpc.__call__`

```python
def __call__(self, method: str, timeout: float=300, **params)
```

送請求等結果。

#### `_Rpc.close`

```python
def close(self)
```

關閉。

### `_squash`

```python
def _squash(t: str) -> str
```

摺疊並去空白。

呼叫：`fold`

### `_segment`

```python
def _segment(text: str, changed: list[int]) -> tuple[int, int]
```

變更字元範圍。

### `eval_raster`

```python
def eval_raster(root: Path, scans: list[dict], dpis: tuple[int, ...], per_kind: int | None) -> dict
```

掃描影像編輯端到端評估。

呼叫：`pipeline.OcrPipeline`、`models.find_models`、`_Rpc`、`_segment`、`_squash`、`ssim`、`summary`

#### `eval_raster.summary`

```python
def summary(rs: list[dict]) -> dict
```

彙總結果。

### `verdicts`

```python
def verdicts(r: dict) -> list[tuple[str, object, object, bool]]
```

各指標與門檻判定。

呼叫：`cer_of`

#### `verdicts.cer_of`

```python
def cer_of(b)
```

取某分組 CER。

### `markdown`

```python
def markdown(r: dict) -> str
```

產生 Markdown 報表。

呼叫：`verdicts`

### `main`

```python
def main() -> int
```

命令列進入點。

呼叫：`eval_raster`、`eval_scans`、`eval_native`、`verdicts`、`markdown`

## core/bench/spike_d_rebuild.py

Spike D：把掃描頁拆成背景與文字物件，重建成分層 PDF（原像素／字型）與 SVG，並和對照組比較外觀與文字。

原始碼：[core/bench/spike_d_rebuild.py](../../core/bench/spike_d_rebuild.py)

### `runs`

```python
def runs(gray: np.ndarray, line) -> list[Run]
```

OCR 行補回中英交界省略的空格，並在很寬的空白處切成不同段落。

### `fit_line`

```python
def fit_line(img: np.ndarray, gray: np.ndarray, line: Run, index: FontIndex, script: str) -> TextObject | None
```

一段文字的字型與渲染參數（與 RPC 的 `_raster_fit` 相同的步驟）。

呼叫：`match.trim_to_text`、`match.match`、`substitute.usual_faces`、`inverse.rerank`

### `erase_line`

```python
def erase_line(bg: np.ndarray, quad, seed: int) -> tuple[np.ndarray, tuple[int, int, int, int]]
```

用影像編輯的修補方式擦掉一段文字，傳回被換掉的像素。

呼叫：`inpaint.erase`

### `cutout`

```python
def cutout(scan: np.ndarray, bg: np.ndarray, mask: np.ndarray, contrast: float) -> tuple[tuple, np.ndarray]
```

掃描上的像素切成 RGBA：疊回背景就是原圖。

### `analyse`

```python
def analyse(img: np.ndarray, index: FontIndex, pipe: OcrPipeline, timing: dict)
```

找出文字物件與印章、擬合字型、做出背景。

呼叫：`runs`、`fit_line`、`seals.find`、`erase_line`、`cutout`

### `write_pdf`

```python
def write_pdf(path: Path, bg: np.ndarray, objs, seal_objs, index: FontIndex, s: float, mode: str) -> dict
```

寫分層 PDF：`pixels`（原像素物件＋隱形文字）或 `font`（嵌入字型子集的真文字）。

呼叫：`embed.FallbackFonts`、`text_op`

### `write_svg`

```python
def write_svg(path: Path, bg: np.ndarray, objs, seal_objs) -> dict
```

寫有 Inkscape 圖層的 SVG，字型子集以 base64 內嵌。

### `main`

```python
def main() -> int
```

命令列進入點：拆解、重建、量測（含對照組），寫出報告。

呼叫：`analyse`、`write_pdf`、`write_svg`、`compare`、`composite_objects`
