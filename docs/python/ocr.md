# OCR

[← 回索引](README.md)｜[導讀](guide.md) | [English](en/ocr.md)

- [`core/src/reglyph_core/ocr/__init__.py`](#coresrcreglyph_coreocr__init__py)
- [`core/src/reglyph_core/ocr/models.py`](#coresrcreglyph_coreocrmodelspy)
- [`core/src/reglyph_core/ocr/pipeline.py`](#coresrcreglyph_coreocrpipelinepy)
- [`core/src/reglyph_core/ocr/ppocr_onnx.py`](#coresrcreglyph_coreocrppocr_onnxpy)
- [`core/src/reglyph_core/ocr/seals.py`](#coresrcreglyph_coreocrsealspy)

## core/src/reglyph_core/ocr/__init__.py

空的套件標記。

原始碼：[core/src/reglyph_core/ocr/__init__.py](../../core/src/reglyph_core/ocr/__init__.py)

## core/src/reglyph_core/ocr/models.py

OCR 模型位置與執行後端：依序找 `REGLYPH_MODEL_DIR`、打包資料夾、原始碼樹的 `models/`；macOS 的辨識模型用 Core ML，其他用 CPU。

原始碼：[core/src/reglyph_core/ocr/models.py](../../core/src/reglyph_core/ocr/models.py)

### `model_dirs`

```python
def model_dirs() -> list[Path]
```

要找模型的目錄清單。

### `rec_providers`

```python
def rec_providers() -> list[str]
```

辨識模型的 ONNX Runtime provider（可用環境變數強制 CPU）。

### `find_models`

```python
def find_models() -> OcrModels | None
```

回傳第一組齊全的模型（偵測、辨識、字典）；找不到回 None。

呼叫：`model_dirs`、`pipeline.OcrModels`、`rec_providers`

## core/src/reglyph_core/ocr/pipeline.py

PP-OCRv5 偵測＋辨識流程：影像進、文字行出（四邊形、文字、信心、逐字框，皆為影像像素）。含表格欄切分、半尺寸重讀、遺漏標點與千分位逗號還原、形近字詞庫修正；直書不辨識。

原始碼：[core/src/reglyph_core/ocr/pipeline.py](../../core/src/reglyph_core/ocr/pipeline.py)

### `_wide`

```python
def _wide(c: str) -> bool
```

是否寬字元（不含 CJK 標點）。

### `_gap_punct`

```python
def _gap_punct(results: list[RecResult], f0: int, f1: int) -> tuple[str, float]
```

某段 CTC frame 中機率最高的 CJK 標點。

### `restore_punct`

```python
def restore_punct(r: RecResult, others: list[RecResult]=()) -> list[tuple[RecChar, tuple[str, ...] | None]]
```

補回解碼漏掉的中文標點、把近似「。」的「·」改回，並標記。

呼叫：`_wide`、`_gap_punct`、`ppocr_onnx.RecChar`

### `_comma_p`

```python
def _comma_p(results: list[RecResult], f0: int, f1: int) -> float
```

某段中逗號的最高機率。

### `restore_commas`

```python
def restore_commas(pairs: list[tuple[RecChar, tuple[str, ...] | None]], r: RecResult, others: list[RecResult]=()) -> list[tuple[RecChar, tuple[str, ...] | None]]
```

千分位逗號處理：全形改半形、補回漏掉的逗號。

呼叫：`digit`、`ppocr_onnx.RecChar`、`_comma_p`

#### `restore_commas.digit`

```python
def digit(k)
```

該位置是否數字。

### `_strip_punct`

```python
def _strip_punct(t: str) -> str
```

去掉標點。

### `_swaps_script`

```python
def _swaps_script(full: str, half: str) -> bool
```

半尺寸讀法是否把字換成另一種字體（繁↔簡）。

呼叫：`script.counterparts`

### `better_reading`

```python
def better_reading(full: RecResult, half: RecResult) -> bool
```

是否以半尺寸讀法取代原讀法。

呼叫：`_strip_punct`、`_swaps_script`

### `apply_lexicon`

```python
def apply_lexicon(chars: list[OcrChar]) -> list[OcrChar]
```

用詞庫修正形近誤讀，保留原讀法為替代字。

呼叫：`OcrChar`

### `class OcrChar`

一個辨識字元：框、信心、旗標、替代字。

欄位：`char`、`quad`、`confidence`、`flags`、`alternatives`

### `class OcrLine`

一行文字：框、信心、字元、方向、閱讀順序。

欄位：`text`、`quad`、`confidence`、`chars`、`orientation`、`reading_order`

### `class DetParams`

偵測後處理參數。

欄位：`thresh`、`box_thresh`、`unclip_ratio`、`min_size`、`max_candidates`、`max_side`、`min_line_conf`

### `_order`

```python
def _order(pts: np.ndarray) -> np.ndarray
```

四點排序為左上、右上、右下、左下。

### `_box_score`

```python
def _box_score(prob: np.ndarray, box: np.ndarray) -> float
```

框內平均機率。

### `boxes_from_prob`

```python
def boxes_from_prob(prob: np.ndarray, p: DetParams, scale_x: float, scale_y: float) -> list[np.ndarray]
```

DB 後處理：機率圖→外擴後的四邊形。

呼叫：`_box_score`、`_order`

### `drop_overlapping`

```python
def drop_overlapping(boxes: list[np.ndarray], max_shared: float=0.3) -> list[np.ndarray]
```

移除大多被較大框蓋住的小框。

### `trim_overlaps`

```python
def trim_overlaps(boxes: list[np.ndarray]) -> list[np.ndarray]
```

同列兩框小幅重疊時裁短較小者。

呼叫：`sub_quad`

### `reading_order`

```python
def reading_order(boxes: list[np.ndarray]) -> list[np.ndarray]
```

由上到下、由左到右排序。

### `crop_quad`

```python
def crop_quad(img: np.ndarray, quad: np.ndarray) -> np.ndarray
```

把四邊形透視校正裁出。

### `_lerp`

```python
def _lerp(a: np.ndarray, b: np.ndarray, t: float) -> np.ndarray
```

線性內插。

### `sub_quad`

```python
def sub_quad(quad: np.ndarray, u0: float, u1: float, v0: float, v1: float) -> Quad
```

取四邊形中指定比例的子區域。

呼叫：`at`

#### `sub_quad.at`

```python
def at(u: float, v: float) -> np.ndarray
```

取四邊形內相對座標 (u, v) 的點。

呼叫：`_lerp`

### `ink_extent`

```python
def ink_extent(crop: np.ndarray) -> tuple[float, float, float, float]
```

裁切圖中實際墨跡的比例範圍（忽略長線）。

### `column_pieces`

```python
def column_pieces(crop: np.ndarray) -> list[tuple[float, float]]
```

在大空白處（表格欄）切分一行；寬字距詞保持一行。

### `_box`

```python
def _box(q) -> tuple[float, float, float, float]
```

四邊形外接框。

### `_is_han`

```python
def _is_han(c: str) -> bool
```

是否漢字。

### `merge_spaced_chars`

```python
def merge_spaced_chars(lines: list) -> list
```

把同列超寬字距的單一漢字併回一行（合　　計）。

呼叫：`_is_han`、`_box`、`OcrLine`

### `char_quads`

```python
def char_quads(quad: np.ndarray, crop_w: int, spans: list[tuple[float, float]]) -> list[Quad]
```

把裁切圖中的水平範圍映回原四邊形。

呼叫：`_lerp`

### `class OcrModels`

模型路徑與 provider。

欄位：`det`、`rec`、`dictionary`、`rec_providers`

#### `OcrModels.id`

```python
def id(self) -> str
```

模型組合識別字串（快取鍵用）。

### `class OcrPipeline`

OCR 流程物件。

#### `OcrPipeline.__init__`

```python
def __init__(self, models: OcrModels, params: DetParams | None=None)
```

載入偵測與辨識模型。

呼叫：`DetParams`、`ppocr_onnx.PpOcrDetector`、`ppocr_onnx.PpOcrRecognizer`

#### `OcrPipeline.detect`

```python
def detect(self, img: np.ndarray) -> list[np.ndarray]
```

偵測文字框並整理、排序。

呼叫：`boxes_from_prob`、`reading_order`、`trim_overlaps`、`drop_overlapping`

#### `OcrPipeline.recognize_quads`

```python
def recognize_quads(self, img: np.ndarray, quads: list[np.ndarray], batch: int=8) -> list[OcrLine]
```

辨識指定的框：切欄、批次辨識、半尺寸重讀、還原標點、詞庫修正、組成結果。

呼叫：`crop_quad`、`column_pieces`、`sub_quad`、`OcrLine`、`_quad`、`better_reading`、`ink_extent`、`restore_commas`、`restore_punct`、`OcrChar`、`apply_lexicon`、`merge_spaced_chars`

#### `OcrPipeline.prepare`

```python
def prepare(img: np.ndarray) -> np.ndarray
```

OCR 輸入前處理：轉 BGR、讓印章墨透明。

呼叫：`seals.see_through`

#### `OcrPipeline.run`

```python
def run(self, img: np.ndarray) -> list[OcrLine]
```

完整流程：前處理→偵測→辨識。

呼叫：`self.prepare`、`self.recognize_quads`、`self.detect`

### `_quad`

```python
def _quad(q: np.ndarray) -> Quad
```

四邊形座標取兩位小數。

### `quad_iou`

```python
def quad_iou(a: Quad, b: Quad) -> float
```

兩四邊形的 IoU。

## core/src/reglyph_core/ocr/ppocr_onnx.py

以 ONNX Runtime 執行 PP-OCRv5 辨識與偵測；只允許 CPU 與 Core ML（拒絕雲端 provider）。輸出看到的字形，不做繁簡轉換。

原始碼：[core/src/reglyph_core/ocr/ppocr_onnx.py](../../core/src/reglyph_core/ocr/ppocr_onnx.py)

### `class RecChar`

辨識出的字元與水平範圍。

欄位：`char`、`confidence`、`x0`、`x1`

### `class RecResult`

一行辨識結果（含 CTC frame 與標點機率）。

欄位：`text`、`confidence`、`chars`、`frames`、`punct`、`scale`

### `_session`

```python
def _session(model: Path, providers: list[str] | None, threads: int | None) -> ort.InferenceSession
```

建立 ONNX session；不允許的 provider 直接報錯。

### `class PpOcrRecognizer`

文字行辨識器。

#### `PpOcrRecognizer.__init__`

```python
def __init__(self, model: str | Path, dictionary: str | Path, providers: list[str] | None=None, threads: int | None=None)
```

載入模型與字典。

呼叫：`_session`

#### `PpOcrRecognizer._prepare`

```python
def _prepare(img: np.ndarray, target_w: int) -> tuple[np.ndarray, float]
```

縮到高 48、正規化、右側補零。

#### `PpOcrRecognizer._target_w`

```python
def _target_w(imgs: list[np.ndarray]) -> int
```

一批圖的共同寬度。

#### `PpOcrRecognizer._decode`

```python
def _decode(self, probs: np.ndarray, back_scale: float) -> RecResult
```

CTC greedy 解碼，附逐字位置與信心。

呼叫：`RecChar`、`RecResult`

#### `PpOcrRecognizer.recognize`

```python
def recognize(self, img: np.ndarray) -> RecResult
```

辨識單張行圖。

呼叫：`self.recognize_batch`

#### `PpOcrRecognizer.recognize_batch`

```python
def recognize_batch(self, imgs: list[np.ndarray]) -> list[RecResult]
```

批次辨識。

呼叫：`self._target_w`、`self._prepare`、`self._decode`

### `class PpOcrDetector`

文字偵測模型。

#### `PpOcrDetector.__init__`

```python
def __init__(self, model: str | Path, providers: list[str] | None=None, threads: int | None=None, limit_side: int=960)
```

載入模型。

呼叫：`_session`

#### `PpOcrDetector.prob_map`

```python
def prob_map(self, img: np.ndarray) -> np.ndarray
```

回傳文字機率圖。

## core/src/reglyph_core/ocr/seals.py

讓 OCR 讀得到紅／藍印章下的文字（只改 OCR 輸入影像，不改文件），並判斷點到的是否為印章本身內容。

原始碼：[core/src/reglyph_core/ocr/seals.py](../../core/src/reglyph_core/ocr/seals.py)

### `class Seal`

印章框與顏色。

欄位：`box`、`color`

### `_hue_mask`

```python
def _hue_mask(hsv: np.ndarray, ranges) -> np.ndarray
```

取指定色相的飽和墨色遮罩。

### `_framed`

```python
def _framed(m: np.ndarray, rays: int=48) -> float
```

形狀外圈有墨的方向比例（環或框≈1）。

### `find`

```python
def find(img: np.ndarray) -> list[tuple[Seal, np.ndarray]]
```

找出影像中的印章與其墨遮罩。

呼叫：`_hue_mask`、`_framed`、`Seal`

### `see_through`

```python
def see_through(img: np.ndarray) -> tuple[np.ndarray, list[Seal]]
```

回傳印章墨透明化後的影像與印章清單。

呼叫：`find`、`_hue_mask`

### `_wide_level_box`

```python
def _wide_level_box(m: np.ndarray) -> bool
```

是否水平長方框（表格框而非印章）。

呼叫：`side`

#### `_wide_level_box.side`

```python
def side(a: np.ndarray, length: int) -> bool
```

某方向兩端是否有長直線。

### `_has_frame`

```python
def _has_frame(m: np.ndarray, lh: float) -> bool
```

範圍內是否有大而中空的框或環。

呼叫：`_wide_level_box`

### `seal_content`

```python
def seal_content(img: np.ndarray, point: tuple[float, float], quad: np.ndarray | None=None) -> bool
```

指定點（行框）是否為印章自身內容；章下的黑字不算。

呼叫：`_hue_mask`、`_wide_level_box`、`find`、`_has_frame`
