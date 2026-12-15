# 影像文字渲染、修補與編輯

[← 回索引](README.md)｜[導讀](guide.md) | [English](en/render.md)

- [`core/src/reglyph_core/render/__init__.py`](#coresrcreglyph_corerender__init__py)
- [`core/src/reglyph_core/render/inpaint.py`](#coresrcreglyph_corerenderinpaintpy)
- [`core/src/reglyph_core/render/interrupt.py`](#coresrcreglyph_corerenderinterruptpy)
- [`core/src/reglyph_core/render/inverse.py`](#coresrcreglyph_corerenderinversepy)
- [`core/src/reglyph_core/render/layout.py`](#coresrcreglyph_corerenderlayoutpy)
- [`core/src/reglyph_core/render/patchmatch.py`](#coresrcreglyph_corerenderpatchmatchpy)
- [`core/src/reglyph_core/render/raster_edit.py`](#coresrcreglyph_corerenderraster_editpy)
- [`core/src/reglyph_core/render/text_renderer.py`](#coresrcreglyph_corerendertext_rendererpy)

## core/src/reglyph_core/render/__init__.py

空的套件標記。

原始碼：[core/src/reglyph_core/render/__init__.py](../../core/src/reglyph_core/render/__init__.py)

## core/src/reglyph_core/render/inpaint.py

把舊文字從背景移除：純色／漸層背景用逐通道平面模型加同分布雜訊；紋理背景用仿製印章（clone stamp），不行再用 PatchMatch；仍接不上紋理就拒絕。表格線與底線受保護。

原始碼：[core/src/reglyph_core/render/inpaint.py](../../core/src/reglyph_core/render/inpaint.py)

### `class ComplexBackground(Exception)`

背景太複雜、無法修補的例外。

### `class Background`

背景平面模型係數與殘差散布。

欄位：`coef`、`std`

### `rules`

```python
def rules(ink: np.ndarray, line_h: float) -> np.ndarray
```

找墨中的長水平／垂直線。

### `fit_background`

```python
def fit_background(img: np.ndarray, samples: np.ndarray) -> Background
```

以最小平方擬合背景平面（剔除最差 5%）；太粗糙則拋例外。

呼叫：`ComplexBackground`、`Background`

### `fill`

```python
def fill(img: np.ndarray, mask: np.ndarray, bg: Background, seed: int) -> np.ndarray
```

用背景模型加顆粒填滿遮罩（固定種子，可重現）。

### `erase`

```python
def erase(img: np.ndarray, region: np.ndarray, ink: np.ndarray, line_h: float, seed: int, keep: np.ndarray | None=None) -> np.ndarray
```

主入口：決定要抹除的像素，依背景類型選平面填補或紋理填補。

呼叫：`rules`、`fit_background`、`textured_fill`、`_patterned`、`fill`

### `textured_fill`

```python
def textured_fill(img: np.ndarray, target: np.ndarray, busy: np.ndarray, line_h: float, seed: int, ink: np.ndarray | None=None) -> np.ndarray
```

先仿製印章，失敗再 PatchMatch。

呼叫：`clone_fill`、`_paper_specks`、`patch_fill`

### `_paper_specks`

```python
def _paper_specks(ink: np.ndarray, target: np.ndarray, line_h: float, busy: np.ndarray) -> np.ndarray
```

找出文字上下的紙紋小黑點，讓它們可作為取樣來源。

### `patch_fill`

```python
def patch_fill(img: np.ndarray, target: np.ndarray, busy: np.ndarray, line_h: float, seed: int) -> np.ndarray
```

用 PatchMatch 做內容感知填補並檢查是否接得上。

呼叫：`ComplexBackground`、`patchmatch.fill`、`_patch_spread`、`_same_structure`

### `_patch_spread`

```python
def _patch_spread(img: np.ndarray, clean: np.ndarray, seed: int) -> float
```

背景自身 patch 之間的典型差異（評分基準）。

### `_same_structure`

```python
def _same_structure(img: np.ndarray, hole: np.ndarray, avoid: np.ndarray, line_h: float) -> bool
```

填補區與周圍的紋理細節程度是否相近。

### `_patterned`

```python
def _patterned(img: np.ndarray, samples: np.ndarray, bg: Background) -> bool
```

背景去掉顆粒後是否仍有花紋。

### `clone_fill`

```python
def clone_fill(img: np.ndarray, target: np.ndarray, busy: np.ndarray, line_h: float) -> np.ndarray
```

逐塊舊字用旁邊或上下的乾淨區塊覆蓋，校正亮度並羽化邊緣。

呼叫：`interrupt.check`、`ComplexBackground`

## core/src/reglyph_core/render/interrupt.py

影像編輯的中途取消與草稿品質（以執行緒為範圍）：打字時取消舊預覽；提交與重播一律全品質。

原始碼：[core/src/reglyph_core/render/interrupt.py](../../core/src/reglyph_core/render/interrupt.py)

### `scope`

```python
def scope(cancelled: Callable[[], bool] | None=None, draft: bool=False)
```

context manager：在本執行緒設定取消檢查與草稿旗標。

### `check`

```python
def check() -> None
```

已被取消就拋 `InterruptedError`。

### `draft`

```python
def draft() -> bool
```

目前是否草稿模式。

## core/src/reglyph_core/render/inverse.py

反向渲染：找出能重現影像中某行字的參數。直接量顏色、旋轉、模糊、位置；再以 Nelder-Mead 最佳化字級、水平縮放、字距；最後選字重並以灰階誤差重排候選。

原始碼：[core/src/reglyph_core/render/inverse.py](../../core/src/reglyph_core/render/inverse.py)

### `class Measured`

直接量到的墨遮罩、顏色、旋轉、模糊、墨高。

欄位：`ink`、`text_color`、`bg_color`、`rotation_deg`、`blur_sigma`、`ink_height`

### `class InverseResult`

擬合出的參數、殘差、基線起點與評估次數。

欄位：`params`、`residual`、`origin`、`measured`、`evaluations`

### `_is_punct`

```python
def _is_punct(c: str) -> bool
```

是否標點。

### `light_text`

```python
def light_text(img: np.ndarray) -> bool
```

一行裁切中的字是否比周圍淺（深色底上的白色或彩色 logo），判斷方式與 `measure` 相同：Otsu 分成的兩類中，面積較小的是字。

### `measure`

```python
def measure(img: np.ndarray, chars: list[tuple[str, tuple[float, float, float, float]]]) -> Measured
```

量測影像行的直接參數。

呼叫：`inpaint.rules`、`_is_punct`、`_is_wide`、`Measured`

### `_is_wide`

```python
def _is_wide(c: str) -> bool
```

是否全形。

### `_extent_per_em`

```python
def _extent_per_em(face: FaceRef, text: str) -> float
```

字型渲染整行的墨高／em。

呼叫：`text_renderer.render`、`text_renderer.RenderParams`

### `_line_extent`

```python
def _line_extent(ink: np.ndarray, rotation_deg: float=0.0) -> float
```

影像中整行墨高（先扶正傾斜）。

### `_width_ratio`

```python
def _width_ratio(ink: np.ndarray, text: str, face: FaceRef, size: float, rotation_deg: float) -> float | None
```

影像墨寬／渲染墨寬。

呼叫：`text_renderer.render`、`text_renderer.RenderParams`

### `class _Objective`

最佳化目標函式（含快取）。

#### `_Objective.__init__`

```python
def __init__(self, text: str, m: Measured, base: RenderParams)
```

預先計算影像邊緣與距離轉換。

#### `_Objective.__call__`

```python
def __call__(self, size: float, h_scale: float, tracking: float) -> tuple[float, tuple[float, float]]
```

給定字級、縮放、字距回傳殘差與位置。

呼叫：`text_renderer.render`、`self._residual`

#### `_Objective._residual`

```python
def _residual(self, r: Rendered, size: float) -> tuple[float, tuple[float, float]]
```

以相關比對對齊（次像素），回傳邊緣距離加重疊的誤差。

### `_nelder_mead`

```python
def _nelder_mead(f, x0: np.ndarray, step: np.ndarray, iters: int=40, tol: float=0.0001) -> tuple[np.ndarray, float]
```

自行實作的 Nelder-Mead 最佳化。

### `fit`

```python
def fit(img: np.ndarray, text: str, chars: list[tuple[str, tuple[float, float, float, float]]], face: FaceRef, measured: Measured | None=None) -> InverseResult
```

單一字型的第一階段擬合，含顏色與模糊。

呼叫：`measure`、`text_renderer.RenderParams`、`_line_extent`、`_extent_per_em`、`_Objective`、`_width_ratio`、`f`、`_nelder_mead`、`_fit_blur`、`_fit_color`、`InverseResult`

#### `fit.f`

```python
def f(x) -> float
```

帶邊界限制的目標值。

### `_fit_color`

```python
def _fit_color(img: np.ndarray, text: str, p: RenderParams, origin, m: Measured) -> RenderParams
```

以最小平方解文字顏色。

呼叫：`text_renderer.RenderParams`、`text_renderer.composite`、`text_renderer.render`

### `_fit_blur`

```python
def _fit_blur(img: np.ndarray, text: str, p: RenderParams, origin, m: Measured) -> RenderParams
```

試幾個模糊值取灰階誤差最小者。

呼叫：`text_renderer.composite`、`text_renderer.render`

### `fit_family`

```python
def fit_family(img, text, chars, faces: list[FaceRef], measured: Measured | None=None) -> InverseResult
```

在同家族字重中選最佳。

呼叫：`measure`、`fit`、`_Objective`、`InverseResult`

### `appearance_error`

```python
def appearance_error(img: np.ndarray, text: str, r: InverseResult) -> float
```

擬合渲染與影像的灰階均方差（排名依據）。

呼叫：`text_renderer.composite`、`text_renderer.render`

### `class Ranked`

一個候選的字型 ID、擬合結果與外觀誤差。

欄位：`face_id`、`result`、`appearance`

### `rerank`

```python
def rerank(img, text, chars, candidates, index, top: int=3, cancelled=None, weights: bool=True) -> list[Ranked]
```

比對第 4 層：反向渲染前幾名並依外觀誤差排序。

呼叫：`measure`、`text_renderer.FaceRef`、`fit_family`、`Ranked`、`appearance_error`

## core/src/reglyph_core/render/layout.py

決定新文字放哪裡：靠左、靠右、置中、對齊小數點或塞進原寬度；超出可用空間時回報 `overflow_px`。

原始碼：[core/src/reglyph_core/render/layout.py](../../core/src/reglyph_core/render/layout.py)

### `class Placement`

擺放結果：參數、起點、寬度、超出量。

欄位：`params`、`origin`、`width`、`overflow_px`

### `_decimal_x`

```python
def _decimal_x(text: str, xs: list[float], advance: float) -> float
```

小數點的水平位置。

### `place`

```python
def place(old_text: str, new_text: str, p: RenderParams, origin: tuple[float, float], mode: str, free_left: float=1000000000.0, free_right: float=1000000000.0) -> Placement
```

依版面模式計算新文字位置。

呼叫：`text_renderer.render`、`_decimal_x`、`Placement`

## core/src/reglyph_core/render/patchmatch.py

以 PatchMatch 做範例式補洞（content-aware fill），純 NumPy／OpenCV、同種子結果相同；只改洞內像素。

原始碼：[core/src/reglyph_core/render/patchmatch.py](../../core/src/reglyph_core/render/patchmatch.py)

### `class NoSource(Exception)`

乾淨背景不足。

### `_offsets`

```python
def _offsets(r: int) -> np.ndarray
```

patch 內相對座標。

### `_dist`

```python
def _dist(img: np.ndarray, w: np.ndarray, pts: np.ndarray, src: np.ndarray) -> np.ndarray
```

批次計算加權 patch 差異。

### `class _Search`

PatchMatch 搜尋狀態。

#### `_Search.__init__`

```python
def __init__(self, f, w, valid, sources, rng)
```

保存影像、權重、有效來源與亂數。

#### `_Search.ok`

```python
def ok(self, c: np.ndarray) -> np.ndarray
```

候選來源是否有效。

#### `_Search.run`

```python
def run(self, pts: np.ndarray, best: np.ndarray, nnf: np.ndarray, coherence: float) -> np.ndarray
```

傳播加隨機搜尋，更新最佳來源。

呼叫：`_dist`、`interrupt.check`、`improve`

#### `_Search.run.improve`

```python
def improve(cand, penalty)
```

候選更好就採用。

呼叫：`self.ok`、`_dist`

### `fill`

```python
def fill(img: np.ndarray, hole: np.ndarray, avoid: np.ndarray, seed: int) -> tuple[np.ndarray, float]
```

主函式：由洞緣向內逐圈填、再精修、修亮度與補顆粒；回傳影像與 patch 差異。

呼叫：`NoSource`、`_Search`、`interrupt.check`、`interrupt.draft`、`_vote`、`_heal`、`_grain`

### `_vote`

```python
def _vote(f: np.ndarray, hl: np.ndarray, dom: np.ndarray, src: np.ndarray, cost: np.ndarray) -> None
```

以覆蓋各像素的 patch 加權投票融合接縫。

### `_heal`

```python
def _heal(f: np.ndarray, hl: np.ndarray, clean: np.ndarray, sigma: float=2.0) -> None
```

把洞緣亮度差平滑擴散進洞內。

### `_grain`

```python
def _grain(f: np.ndarray, hl: np.ndarray, clean: np.ndarray, rng: np.random.Generator) -> None
```

補回投票抹掉的細顆粒。

## core/src/reglyph_core/render/raster_edit.py

影像中單行文字的替換：抹舊字、決定位置、畫新字。只動有變的字元；同字數的數字修改逐格替換；優先從本行／本頁複製字形；印章文字或章下文字拒絕。結果可重現。

原始碼：[core/src/reglyph_core/render/raster_edit.py](../../core/src/reglyph_core/render/raster_edit.py)

### `class LineGeometry`

舊行的四邊形與逐字框（影像像素）。

欄位：`quad`、`chars`

### `class RasterOutcome`

編輯結果狀態（ok、overflow、complex_background、stamp…）。

欄位：`status`、`detail`、`overflow_px`、`bbox`、`banked`

### `params_to_dict`

```python
def params_to_dict(p: RenderParams) -> dict
```

渲染參數轉可儲存的 dict。

### `params_from_dict`

```python
def params_from_dict(d: dict) -> RenderParams
```

反向轉換。

呼叫：`text_renderer.RenderParams`、`text_renderer.FaceRef`

### `_flat_paper`

```python
def _flat_paper(crop: np.ndarray, bg: np.ndarray) -> bool
```

紙面是否完全無雜訊。

呼叫：`_ink_gray`

### `class Ink`

以正片疊底方式把字形畫上紙並加同樣顆粒。

#### `Ink.__init__`

```python
def __init__(self, crop: np.ndarray, ink: np.ndarray, near: np.ndarray, seed: int, blur: float=0.0, strokes: np.ndarray | None=None)
```

量紙色與顆粒強度。

呼叫：`_flat_paper`

#### `Ink._noise`

```python
def _noise(self, shape) -> np.ndarray
```

產生與影像相似的顆粒。

#### `Ink.draw_alpha`

```python
def draw_alpha(self, out: np.ndarray, alpha: np.ndarray, x: int, y: int, color, copied: bool=False) -> np.ndarray
```

把 alpha 圖以指定顏色畫上去。

呼叫：`self._noise`

#### `Ink.draw`

```python
def draw(self, out: np.ndarray, r, p: RenderParams, at: tuple[float, float]) -> np.ndarray
```

把渲染結果畫在指定基線位置（次像素）。

呼叫：`self.draw_alpha`

### `_paper`

```python
def _paper(crop: np.ndarray, ink: np.ndarray, line_region: np.ndarray)
```

行周圍紙色。

### `_cells`

```python
def _cells(boxes, idx, band, shape) -> np.ndarray
```

指定字元欄位的遮罩。

### `_line_ink_color`

```python
def _line_ink_color(crop: np.ndarray, ink: np.ndarray, line_region: np.ndarray)
```

本行文字墨色。

### `_under_stamp`

```python
def _under_stamp(crop: np.ndarray, region: np.ndarray, text_color, paper) -> bool
```

要改的區域是否被印章蓋住。

### `_pen`

```python
def _pen(origin: tuple[float, float], d: float, rotation_deg: float) -> tuple[float, float]
```

傾斜基線上距離 d 處的座標。

### `_level`

```python
def _level(pixels: np.ndarray, geo: LineGeometry, p: RenderParams, origin: tuple[float, float])
```

幾乎水平的行把雜訊傾斜歸零。

呼叫：`_ink`

### `_ink`

```python
def _ink(crop: np.ndarray, rows: slice | None=None) -> np.ndarray
```

Otsu 墨遮罩。

### `_ink_gray`

```python
def _ink_gray(bgr: np.ndarray) -> np.ndarray
```

用來切字形的灰階（彩色底時取最亮通道）。

### `_drop_outsiders`

```python
def _drop_outsiders(alpha: np.ndarray, expected: np.ndarray) -> None
```

清掉切出字形中大多屬於鄰字的碎塊。

### `_bank`

```python
def _bank(crop, ink, geo: LineGeometry, old_text, p: RenderParams, origin, off, text_color, bg_lum)
```

從本行擷取字形庫（以擬合渲染定位）。

呼叫：`text_renderer.render`、`_ink_gray`、`_pen`、`_drop_outsiders`

### `_drop_neighbours`

```python
def _drop_neighbours(alpha: np.ndarray, strip: np.ndarray, window: tuple[int, int], paper: float, dark: float, chars, k: int, lh: float) -> None
```

清掉伸進取字窗口的鄰字墨跡。

### `_ink_columns`

```python
def _ink_columns(pixels: np.ndarray, quad: np.ndarray, chars, lh: float) -> dict[int, tuple[float, float]] | None
```

由墨跡讀出每個字元的欄位範圍。

呼叫：`_token_boxes`、`_ink`

### `_cell_window`

```python
def _cell_window(seg: dict, k: int, lh: float, W: int) -> tuple[int, int]
```

取字元左右到空白中點的範圍。

### `_ink_boost`

```python
def _ink_boost(gray: np.ndarray, line_region: np.ndarray, strokes: np.ndarray, bg_lum: float, rendered: np.ndarray) -> float
```

渲染字要加深多少才像原印刷。

### `_clean_paper`

```python
def _clean_paper(crop: np.ndarray, ink: np.ndarray, line_region: np.ndarray) -> bool
```

紙面是否乾淨到可直接複製字格。

呼叫：`_ink_gray`

### `_main_run`

```python
def _main_run(mass: np.ndarray, lh: float) -> tuple[list[list[int]], list[int], int]
```

把有墨的列分段並找出主體段。

### `_body_height`

```python
def _body_height(on: np.ndarray, lh: float) -> int
```

字形主體高度。

呼叫：`_main_run`

### `_drawn_height`

```python
def _drawn_height(coverage: np.ndarray) -> int
```

渲染字形高度。

### `_right_size`

```python
def _right_size(on: np.ndarray, want: float | None, lh: float) -> bool
```

即將畫的字高是否合理。

呼叫：`_body_height`

### `_drop_stray_rows`

```python
def _drop_stray_rows(alpha: np.ndarray, ch: str, lh: float) -> None
```

清掉取字窗口中不屬於該字的上下墨跡。

呼叫：`_main_run`

### `donor_glyphs`

```python
def donor_glyphs(pixels: np.ndarray, lines, wanted: set[str], min_conf: float=DONOR_MIN_CONF) -> dict[str, dict]
```

從本頁其他行擷取缺少的字形（PNG alpha，可寫入編輯紀錄供重播）。

呼叫：`_ink_columns`、`_cell_window`、`_ink_gray`、`_drop_neighbours`、`_drop_stray_rows`

### `_stroke_width`

```python
def _stroke_width(mask: np.ndarray) -> float
```

二值字形的典型筆畫寬。

### `_match_weight`

```python
def _match_weight(coverage: np.ndarray, width_ratio: float, density: float) -> np.ndarray
```

把渲染字調成原行的筆畫粗細與濃度。

呼叫：`_stroke_width`

### `_donor_alpha`

```python
def _donor_alpha(d: dict, ink_h: float) -> tuple[np.ndarray, int, int, int, int]
```

把借來的字形縮放到指定墨高。

### `_shared`

```python
def _shared(old_text: str, new_text: str) -> tuple[int, int]
```

新舊字串共同前後綴長度。

### `_cell`

```python
def _cell(text: str, r, i: int) -> tuple[float, float]
```

某字元在行上的筆位範圍。

### `_slots`

```python
def _slots(old_text: str, new_text: str, geo: LineGeometry) -> list[int] | None
```

判斷能否逐格替換，回傳要換的索引。

呼叫：`_kind`

### `_local_blur`

```python
def _local_blur(gray: np.ndarray, mask: np.ndarray, contrast: float) -> float
```

由附近邊緣估模糊。

### `_kind`

```python
def _kind(ch: str) -> str
```

字元類型：digit、han 或其他。

### `_ink_height`

```python
def _ink_height(ink: np.ndarray, box, band: tuple[int, int]) -> int | None
```

某框內墨高。

### `_fit_matches`

```python
def _fit_matches(ink, line_region, geo: LineGeometry, old_text: str, idx: list[int], p: RenderParams, o, off, line_h: float) -> bool
```

擬合渲染是否與要改字的墨跡吻合。

呼叫：`text_renderer.composite`、`text_renderer.render`、`inpaint.rules`

### `_token_boxes`

```python
def _token_boxes(ink: np.ndarray, boxes, text: str, changed: list[int], band: tuple[int, int], line_h: float) -> dict[int, tuple[float, float]] | None
```

由墨跡把含變更字元的詞切成逐字欄位。

呼叫：`inpaint.rules`、`blank_run_at`

#### `_token_boxes.blank_run_at`

```python
def blank_run_at(x: int, step: int) -> int
```

往某方向找第一段足夠寬的空白。

### `_ownership`

```python
def _ownership(ink: np.ndarray, boxes, text: str, changed: set[int], band: tuple[int, int], line_h: float, exact=()) -> tuple[np.ndarray, np.ndarray]
```

把墨跡分給「要抹除」與「要保留」的字元。

呼叫：`inpaint.rules`

### `_apply_slots`

```python
def _apply_slots(pixels, crop, ink, line_region, geo: LineGeometry, old_text: str, new_text: str, slots: list[int], p: RenderParams, o, off, bounds, line_h: float, use_bank: bool, dry_run: bool, donors: dict | None=None, ignore_stamp: bool=False)
```

逐格替換：抹舊字，再依序用本行複製、字形庫、他行字形或校正後字型畫新字。

呼叫：`_token_boxes`、`_ownership`、`_under_stamp`、`_cells`、`_line_ink_color`、`_paper`、`RasterOutcome`、`interrupt.check`、`inpaint.erase`、`_bank`、`inpaint.rules`、`_local_blur`、`Ink`、`_kind`、`text_renderer.render`、`calibrated`、`_stroke_width`、`_clean_paper`、`ink_cx`、`ink_bottom`、`_body_height`、`_drawn_height`、`own_copy`、`_right_size`、`_donor_alpha`、`fit_is_off`、`_match_weight`

#### `_apply_slots.fit_is_off`

```python
def fit_is_off(k: str) -> bool
```

本行字形一致顯示擬合字級差兩倍以上。

#### `_apply_slots.calibrated`

```python
def calibrated(ch: str) -> RenderParams
```

依本行字形比例校正字型參數。

呼叫：`_kind`

#### `_apply_slots.ink_bottom`

```python
def ink_bottom(r) -> float
```

渲染墨底相對基線位置。

#### `_apply_slots.ink_cx`

```python
def ink_cx(r) -> float
```

渲染墨中心相對筆位。

#### `_apply_slots.own_copy`

```python
def own_copy(out: np.ndarray, i: int, at_x: float, want: float | None) -> np.ndarray | None
```

直接搬用本行已有的相同數字像素。

呼叫：`_cell_window`、`_ink_gray`、`_right_size`

### `_han_copies`

```python
def _han_copies(crop, ink, line_region, geo: LineGeometry, old_text: str, new_text: str, redraw: set[int], off, bg_lum: float, line_h: float) -> dict[int, tuple]
```

本行已有的漢字直接搬像素使用。

呼叫：`inpaint.rules`、`_kind`、`cell`、`_ink_gray`

#### `_han_copies.cell`

```python
def cell(k: int) -> tuple[int, int, np.ndarray] | None
```

取某字元的欄範圍與墨欄。

### `apply`

```python
def apply(pixels: np.ndarray, geo: LineGeometry, old_text: str, new_text: str, p: RenderParams, origin: tuple[float, float], mode: str, allow_overflow: bool=False, use_bank: bool=True, dry_run: bool=False, span: bool=False, donors: dict | None=None, ignore_stamp: bool=False, inverted: bool=False) -> tuple[RasterOutcome, np.ndarray | None]
```

影像行編輯主函式：檢查印章、取字形、量空間、選逐格或整行路徑、抹除、重畫，回傳結果與新像素。`inverted`：字比周圍淺（深色底上的白色或彩色 logo）；編輯器把墨色當成比紙深，所以在負片上做，結果再反轉回來，`p` 與 `donors` 也是負片上的（`inverse.light_text`）；印章依原本的顏色判斷。

呼叫：`_apply`、`seals.seal_content`、`RasterOutcome`

### `_apply`

```python
def _apply(pixels: np.ndarray, geo: LineGeometry, old_text: str, new_text: str, p: RenderParams, origin: tuple[float, float], mode: str, allow_overflow: bool=False, use_bank: bool=True, dry_run: bool=False, span: bool=False, donors: dict | None=None, ignore_stamp: bool=False) -> tuple[RasterOutcome, np.ndarray | None]
```

`apply` 的本體（字比紙深時）。

呼叫：`seals.seal_content`、`RasterOutcome`、`donor_glyphs`、`_level`、`text_renderer.render`、`_ink`、`inpaint.rules`、`_slots`、`_clean_paper`、`_fit_matches`、`_apply_slots`、`layout.place`、`_shared`、`_kind`、`_cell`、`_pen`、`_under_stamp`、`_line_ink_color`、`_paper`、`_ownership`、`interrupt.check`、`inpaint.erase`、`_bank`、`_local_blur`、`Ink`、`_ink_boost`、`text_renderer.composite`、`_han_copies`、`_donor_alpha`、`_right_size`、`_drawn_height`

## core/src/reglyph_core/render/text_renderer.py

影像／掃描文字唯一的渲染器：HarfBuzz 排版、FreeType 光柵化（4 倍超取樣、無 hinting）；預覽與匯出共用。原生 PDF 文字不在此畫。

原始碼：[core/src/reglyph_core/render/text_renderer.py](../../core/src/reglyph_core/render/text_renderer.py)

### `class FaceRef`

字型檔路徑與 face index。

欄位：`path`、`index`

### `class RenderParams`

一行字在影像中的外觀參數。

欄位：`face`、`size_px`、`h_scale`、`tracking_px`、`rotation_deg`、`skew_deg`、`color`、`opacity`、`blur_sigma`、`variations`

#### `RenderParams.with_`

```python
def with_(self, **kw) -> RenderParams
```

複製並覆寫部分參數。

### `class ShapedGlyph`

排版後的字形與位移。

欄位：`gid`、`cluster`、`x_advance`、`x_offset`、`y_offset`

### `class Rendered`

覆蓋率圖、基線起點、總寬與逐字起點。

欄位：`coverage`、`origin`、`advance`、`char_x`

### `_hb_font`

```python
def _hb_font(path: str, index: int)
```

快取 HarfBuzz 字型。

### `_ft_face`

```python
def _ft_face(path: str, index: int)
```

快取 FreeType face。

### `_covered`

```python
def _covered(font, text: str) -> str
```

字型缺全形字時改用半形。

### `shape`

```python
def shape(face: FaceRef, text: str, size_px: float, variations=()) -> list[ShapedGlyph]
```

HarfBuzz 排版。

呼叫：`_hb_font`、`_covered`、`ShapedGlyph`

### `_glyph_bitmap`

```python
def _glyph_bitmap(face: FaceRef, gid: int, size_ss: float, h_scale: float, skew: float)
```

FreeType 光柵化單一字形。

呼叫：`_ft_face`

### `render`

```python
def render(text: str, p: RenderParams) -> Rendered
```

渲染一行（含旋轉、模糊、降取樣）。

呼叫：`shape`、`_glyph_bitmap`、`Rendered`

### `composite`

```python
def composite(bg: np.ndarray, r: Rendered, p: RenderParams, at: tuple[float, float]) -> np.ndarray
```

把渲染結果以指定顏色疊到 BGR 影像。
