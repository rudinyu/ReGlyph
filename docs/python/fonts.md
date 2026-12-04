# 字型索引、比對、替代與嵌入

[← 回索引](README.md)｜[導讀](guide.md) | [English](en/fonts.md)

- [`core/src/reglyph_core/fonts/__init__.py`](#coresrcreglyph_corefonts__init__py)
- [`core/src/reglyph_core/fonts/embed.py`](#coresrcreglyph_corefontsembedpy)
- [`core/src/reglyph_core/fonts/index.py`](#coresrcreglyph_corefontsindexpy)
- [`core/src/reglyph_core/fonts/match.py`](#coresrcreglyph_corefontsmatchpy)
- [`core/src/reglyph_core/fonts/raster.py`](#coresrcreglyph_corefontsrasterpy)
- [`core/src/reglyph_core/fonts/shape.py`](#coresrcreglyph_corefontsshapepy)
- [`core/src/reglyph_core/fonts/substitute.py`](#coresrcreglyph_corefontssubstitutepy)

## core/src/reglyph_core/fonts/__init__.py

空的套件標記。

原始碼：[core/src/reglyph_core/fonts/__init__.py](../../core/src/reglyph_core/fonts/__init__.py)

## core/src/reglyph_core/fonts/embed.py

為 PDF 子集字型缺少的字形，從完整安裝字型另做子集嵌入（Type0／Identity-H，保留 glyph ID），原子集不動；授權（fsType）不允許時拒絕。

原始碼：[core/src/reglyph_core/fonts/embed.py](../../core/src/reglyph_core/fonts/embed.py)

### `class FallbackError(Exception)`

無法嵌入替代字型。

### `class EmbeddedFallback`

已嵌入某文件的替代字型，需要更多字時擴充。

欄位：`face`、`chars`、`codes`、`widths`、`xrefs`、`resources`

#### `EmbeddedFallback.code_len`

```python
def code_len(self) -> int
```

字碼長度（2）。

### `_tag`

```python
def _tag(chars: set[str], ps: str) -> str
```

由字元集合產生子集前綴。

### `_load_full`

```python
def _load_full(face: FontFace)
```

載入完整字型。

### `_subset`

```python
def _subset(face: FontFace, chars: set[str]) -> tuple[bytes, dict[str, int], dict[int, float], bool, dict]
```

用 fontTools 做只含所需字元的新子集，回傳字型資料、字碼、寬度。

呼叫：`_load_full`、`FallbackError`

### `_w_array`

```python
def _w_array(widths: dict[int, float]) -> str
```

組 `/W` 陣列。

### `_tounicode`

```python
def _tounicode(codes: dict[str, int]) -> bytes
```

產生 ToUnicode CMap。

### `class FallbackFonts`

一份開啟文件中的替代字型集合。

#### `FallbackFonts.__init__`

```python
def __init__(self, doc: pymupdf.Document, index: FontIndex | None)
```

記下文件與字型索引。

#### `FallbackFonts.find_face`

```python
def find_face(self, postscript_name: str) -> FontFace | None
```

依 PostScript 名找安裝字型。

#### `FallbackFonts.choose`

```python
def choose(self, postscript_name: str, text: str, preferred_font: str | None=None, looks: str | None=None) -> tuple[FontFace | None, dict[str, float], bool, str]
```

決定缺字時用哪個字型：原字型完整版→使用者偏好→自動替代；回傳字型、寬度、是否替代、失敗原因。

呼叫：`self.find_face`、`measure`、`substitute.substitute`

#### `FallbackFonts.prepare`

```python
def prepare(self, page: pymupdf.Page, face: FontFace, text: str) -> EmbeddedFallback
```

確保替代字型含所需字元並已加入頁面字型資源。

呼叫：`FallbackError`、`EmbeddedFallback`、`self._write`、`self._add_resource`

#### `FallbackFonts._write`

```python
def _write(self, fb: EmbeddedFallback, chars: set[str]) -> None
```

寫入（或更新）字型相關的 PDF 物件。

呼叫：`_subset`、`_tag`、`_tounicode`、`_w_array`

#### `FallbackFonts._add_resource`

```python
def _add_resource(self, page: pymupdf.Page, font_xref: int) -> str
```

在頁面 Resources 加一個新字型名稱（RGFn）。

呼叫：`FallbackError`

### `outlines`

```python
def outlines(face: FontFace, chars: set[str]) -> dict[str, list]
```

取完整字型中指定字元的輪廓。

呼叫：`shape.outline`

### `measure`

```python
def measure(face: FontFace, text: str) -> dict[str, float] | None
```

各字元在完整字型中的前進量；缺字回 None。

呼叫：`_load_full`

## core/src/reglyph_core/fonts/index.py

本機字型索引（SQLite）：就地讀取已安裝字型、絕不複製；增量重建；記錄名稱、字重、嵌入權限、度量與涵蓋字元。

原始碼：[core/src/reglyph_core/fonts/index.py](../../core/src/reglyph_core/fonts/index.py)

### `bundled_font_dir`

```python
def bundled_font_dir() -> Path
```

隨程式附帶的開放授權字型目錄。

### `default_font_dirs`

```python
def default_font_dirs() -> list[Path]
```

要掃描的字型目錄（可用環境變數指定）。

呼叫：`_system_font_dirs`、`bundled_font_dir`

### `_system_font_dirs`

```python
def _system_font_dirs() -> list[Path]
```

各作業系統的系統字型目錄。

### `class FontFace`

一個字型面的索引資料。

欄位：`id`、`path`、`index`、`postscript_name`、`family`、`style`、`weight`、`italic`、`fs_type`、`units_per_em`、`ascender`、`descender`、`cap_height`、`x_height`、`glyph_count`、`is_cff`、`code_pages`

#### `FontFace.embeddable`

```python
def embeddable(self) -> bool
```

授權是否允許子集嵌入。

### `_pack`

```python
def _pack(cps: Iterable[int]) -> bytes
```

壓縮涵蓋字碼清單。

### `_unpack`

```python
def _unpack(blob: bytes) -> set[int]
```

解壓。

### `read_faces`

```python
def read_faces(path: Path) -> list[dict]
```

讀一個字型檔（含 TTC）中所有字型面的資料。

呼叫：`_pack`

### `class FontIndex`

字型索引資料庫。

#### `FontIndex.__init__`

```python
def __init__(self, db_path: Path, dirs: list[Path] | None=None)
```

開啟或建立資料庫（版本不同就重建）。

呼叫：`default_font_dirs`、`self._db`

#### `FontIndex._db`

```python
def _db(self) -> sqlite3.Connection
```

開資料庫連線。

#### `FontIndex.font_files`

```python
def font_files(self) -> list[Path]
```

列出所有字型檔。

#### `FontIndex.rebuild`

```python
def rebuild(self, progress: Callable[[int, int], None] | None=None, cancelled: Callable[[], bool] | None=None) -> dict
```

增量掃描：新增或變動的檔案重讀、移除的刪掉。

呼叫：`self.font_files`、`self._db`、`read_faces`

#### `FontIndex._face`

```python
def _face(r: sqlite3.Row) -> FontFace
```

資料列轉 `FontFace`。

呼叫：`FontFace`

#### `FontIndex.count`

```python
def count(self) -> int
```

字型面總數。

呼叫：`self._db`

#### `FontIndex.by_postscript_name`

```python
def by_postscript_name(self, name: str) -> FontFace | None
```

依 PostScript 名取涵蓋最多的一個。

呼叫：`self._db`、`self._face`

#### `FontIndex.faces_by_postscript_name`

```python
def faces_by_postscript_name(self, name: str) -> list[FontFace]
```

同名的所有安裝副本。

呼叫：`self._db`、`self._face`

#### `FontIndex.faces`

```python
def faces(self) -> list[FontFace]
```

全部字型面。

呼叫：`self._db`、`self._face`

#### `FontIndex.coverage`

```python
def coverage(self, face_id: int) -> set[int]
```

某字型涵蓋的字碼（快取）。

呼叫：`self._db`、`_unpack`

#### `FontIndex.covers`

```python
def covers(self, face: FontFace, text: str) -> bool
```

是否涵蓋整段文字。

呼叫：`self.coverage`

#### `FontIndex.covering`

```python
def covering(self, text: str) -> list[FontFace]
```

所有涵蓋整段文字的字型（排除隱藏系統字型）。

呼叫：`self.faces`、`self.covers`

## core/src/reglyph_core/fonts/match.py

掃描或影像文字的字型比對（層級 1–3）：硬性過濾→少量字快速比較→全部字元比分（SSIM 與 Chamfer 距離）；拉丁文行改以整詞比較。回傳前五名與第一、二名差距。

原始碼：[core/src/reglyph_core/fonts/match.py](../../core/src/reglyph_core/fonts/match.py)

### `class CharBox`

一個字元與其影像像素框。

欄位：`char`、`box`

### `class Candidate`

候選字型與分數。

欄位：`face`、`score`

### `class MatchResult`

比對結果、差距、是否難分、考慮數量與量到的字級。

欄位：`candidates`、`margin`、`close`、`considered`、`px_per_em`

### `_binarize`

```python
def _binarize(gray: np.ndarray) -> np.ndarray
```

Otsu 二值化（墨＝255）。

### `_ink_box`

```python
def _ink_box(b: np.ndarray) -> tuple[int, int, int, int] | None
```

墨跡外接框。

### `_ssim`

```python
def _ssim(a: np.ndarray, b: np.ndarray) -> float
```

結構相似度。

### `_chamfer`

```python
def _chamfer(a: np.ndarray, b: np.ndarray) -> float
```

兩張二值圖邊緣的對稱平均距離。

### `_line_height`

```python
def _line_height(chars: list[CharBox]) -> float
```

字框高度中位數。

### `strip_rules`

```python
def strip_rules(b: np.ndarray, line_h: float) -> np.ndarray
```

去除表格線、底線等長直線。

### `_snap_to_gaps`

```python
def _snap_to_gaps(b: np.ndarray, chars: list[CharBox]) -> list[tuple[float, float, float, float]]
```

把不準的 OCR 字框邊緣吸附到最近的空白欄，使每框只含一個字。

呼叫：`_line_height`、`strip_rules`、`_is_han`、`unicodedata_east_asian_wide`、`edge`、`_assign_runs`

#### `_snap_to_gaps.edge`

```python
def edge(target: float) -> float
```

找最接近目標位置的空白欄。

### `_segments`

```python
def _segments(ink_cols: np.ndarray, lo: float, hi: float) -> list[tuple[int, int]]
```

找出中心落在範圍內的連續墨跡欄段。

### `_assign_runs`

```python
def _assign_runs(ink_cols: np.ndarray, chars: list[CharBox], centres: list[float], out: list) -> None
```

一串窄字元若墨跡段數剛好相符，就依序指派。

呼叫：`wide`、`_segments`

#### `_assign_runs.wide`

```python
def wide(c: str) -> bool
```

是否寬字元。

呼叫：`_is_han`、`unicodedata_east_asian_wide`

### `_is_punct`

```python
def _is_punct(c: str) -> bool
```

是否標點。

### `unicodedata_east_asian_wide`

```python
def unicodedata_east_asian_wide(c: str) -> bool
```

是否東亞寬字元。

### `trim_to_text`

```python
def trim_to_text(gray: np.ndarray, quad: list, chars: list[CharBox]) -> list
```

OCR 行框超出文字（吃進旁邊未辨識符號）時裁回。

呼叫：`_line_height`、`_snap_to_gaps`、`_binarize`、`cut`

#### `trim_to_text.cut`

```python
def cut(a, b, x)
```

在邊上取指定 x 的點。

### `class _Target`

影像端資料：每個字元一塊二值裁切。

#### `_Target.__init__`

```python
def __init__(self, gray: np.ndarray, chars: list[CharBox], snap: bool=False)
```

去線、必要時吸附字框，裁出各字（字夠多時略過標點）。

呼叫：`_binarize`、`strip_rules`、`_line_height`、`_snap_to_gaps`、`_is_punct`、`_ink_box`

#### `_Target.text`

```python
def text(self) -> str
```

實際參與比對的文字。

### `_score_char`

```python
def _score_char(target: np.ndarray, glyph: np.ndarray) -> float
```

以重心對齊後計算單字分數。

呼叫：`_ssim`、`_chamfer`

### `_ink_height_per_em`

```python
def _ink_height_per_em(face: FontFace, ch: str) -> float | None
```

字型中某字墨高與 em 的比例。

呼叫：`raster.render_glyph`、`_ink_box`

### `_face_score`

```python
def _face_score(face: FontFace, target: _Target, sample: list[int] | None=None) -> tuple[float, float] | None
```

以影像估字級，逐字渲染比分。

呼叫：`_ink_height_per_em`、`raster.render_glyph`、`_ink_box`、`_score_char`

### `_script_ok`

```python
def _script_ok(face: FontFace, script: str) -> bool
```

依 OS/2 code page 與名稱過濾繁／簡不合的字型。

### `_is_han`

```python
def _is_han(c: str) -> bool
```

是否漢字。

### `_sample`

```python
def _sample(items: list[tuple[str, np.ndarray]]) -> list[int]
```

挑少量有鑑別力的代表字元。

呼叫：`_is_han`、`_distinct`

### `_distinct`

```python
def _distinct(items: list[tuple[str, np.ndarray]], ids: list[int]) -> list[int]
```

不重複字元排前面。

### `_blur_sigma`

```python
def _blur_sigma(gray: np.ndarray) -> float
```

由最陡邊緣估計影像模糊程度。

### `is_latin_line`

```python
def is_latin_line(chars: list[CharBox]) -> bool
```

是否以拉丁字母為主。

### `_halfwidth`

```python
def _halfwidth(c: str) -> str
```

全形符號轉半形（僅供比對）。

### `class _Words`

拉丁文行的影像端：扶正後依詞裁切並記錄模糊度。

#### `_Words.__init__`

```python
def __init__(self, gray: np.ndarray, chars: list[CharBox])
```

量角度、扶正、依墨跡段切詞並準備縮小版。

呼叫：`inverse.measure`、`_blur_sigma`、`_line_height`、`strip_rules`、`_binarize`、`_segments`、`CharBox`、`_ink_box`

#### `_Words.rendered`

```python
def rendered(self, face: FontFace, text: str, px: float=WORD_PX) -> np.ndarray | None
```

以某字型渲染一個詞（快取）。

呼叫：`text_renderer.render`、`text_renderer.RenderParams`、`text_renderer.FaceRef`、`_ink_box`

### `_render_word`

```python
def _render_word(words: _Words, face: FontFace, text: str, target_h: int, blur: float, px: float=WORD_PX) -> np.ndarray | None
```

把詞縮到影像墨高、加相同模糊後二值化。

呼叫：`_ink_box`

### `_word_score`

```python
def _word_score(face: FontFace, words: _Words, quick: bool=False) -> float | None
```

依詞長加權的整詞分數。

呼叫：`_render_word`、`_score_char`

### `_xheight_ok`

```python
def _xheight_ok(face: FontFace, items: list[tuple[str, np.ndarray]], tol: float=0.12) -> bool
```

x 高／大寫高比例是否與字型宣告相符。

### `match`

```python
def match(index: FontIndex, gray: np.ndarray, chars: list[CharBox], script: str='und', embeddable_only: bool=False, cancelled=None, snap_boxes: bool=False) -> MatchResult
```

主函式：執行三層比對並回傳結果。

呼叫：`_is_han`、`CharBox`、`_halfwidth`、`_Target`、`MatchResult`、`is_latin_line`、`_Words`、`_script_ok`、`_xheight_ok`、`_sample`、`_word_score`、`_face_score`、`Candidate`

## core/src/reglyph_core/fonts/raster.py

字型比對用的小型單字渲染器（FreeType）。文件文字的預覽與匯出不用它。

原始碼：[core/src/reglyph_core/fonts/raster.py](../../core/src/reglyph_core/fonts/raster.py)

### `_ft`

```python
def _ft(path: str, index: int)
```

開啟並快取 FreeType face（限制檔案描述元數量）。

### `has_glyph`

```python
def has_glyph(face: FontFace, ch: str) -> bool
```

字型是否有某字。

呼叫：`_ft`

### `render_glyph`

```python
def render_glyph(face: FontFace, ch: str, px_per_em: float) -> tuple[np.ndarray, float, float] | None
```

渲染單一字形為灰階墨跡圖與偏移；失敗回 None。

呼叫：`_ft`

## core/src/reglyph_core/fonts/shape.py

量測字形輪廓，讓替代字型看起來像原字型：字級縮放、基線位移、以及是明體（橫細直粗）還是黑體。

原始碼：[core/src/reglyph_core/fonts/shape.py](../../core/src/reglyph_core/fonts/shape.py)

### `class _FlattenPen(BasePen)`

把曲線打平成折線的畫筆。

#### `_FlattenPen.__init__`

```python
def __init__(self, glyph_set, scale: float)
```

設定比例。

#### `_FlattenPen._add`

```python
def _add(self, p) -> None
```

加一點。

#### `_FlattenPen._moveTo`

```python
def _moveTo(self, p)
```

開新輪廓。

呼叫：`self._add`

#### `_FlattenPen._lineTo`

```python
def _lineTo(self, p)
```

直線。

呼叫：`self._add`

#### `_FlattenPen._curveToOne`

```python
def _curveToOne(self, p1, p2, p3)
```

三次貝茲取樣成多點。

呼叫：`self._add`

### `outline`

```python
def outline(glyph_set, name: str, scale: float) -> list[Contour]
```

取字形輪廓。

呼叫：`_FlattenPen`

### `bounds`

```python
def bounds(contours: list[Contour]) -> tuple[float, float, float, float] | None
```

輪廓外接框。

### `is_ideograph`

```python
def is_ideograph(ch: str) -> bool
```

是否漢字。

### `is_full_width`

```python
def is_full_width(ch: str) -> bool
```

是否全形。

### `reference_kind`

```python
def reference_kind(text: str)
```

依新文字類型決定拿原字型哪些字當比例基準。

呼叫：`is_ideograph`

### `class SizeMatch`

替代字型的縮放與位移。

欄位：`scale`、`shift`

### `match_size`

```python
def match_size(pairs: Iterable[tuple[list[Contour], list[Contour]]]) -> SizeMatch
```

由成對字形的高度與中心算出縮放與位移（有上下限與忽略小差異）。

呼叫：`bounds`、`SizeMatch`

### `_runs`

```python
def _runs(contours: list[Contour], axis: int) -> list[float]
```

沿掃描線取墨跡連續長度。

呼叫：`bounds`

### `stroke_contrast`

```python
def stroke_contrast(glyphs: Iterable[list[Contour]]) -> float | None
```

直筆畫粗細與橫筆畫粗細的比值；墨太少回 None。

呼叫：`_runs`

### `class_from_strokes`

```python
def class_from_strokes(glyphs: Iterable[tuple[str, list[Contour]]]) -> str | None
```

由原字型自己的字判斷明體（serif）或黑體（sans）。

呼叫：`is_ideograph`、`stroke_contrast`

## core/src/reglyph_core/fonts/substitute.py

原字型未安裝或缺字時挑替代字型：同類別（明／黑／楷；serif／sans／等寬）、同字重、含全部字元且允許嵌入的知名內文字型；只依已安裝字型決定，重播編輯結果一致。

原始碼：[core/src/reglyph_core/fonts/substitute.py](../../core/src/reglyph_core/fonts/substitute.py)

### `_key`

```python
def _key(name: str) -> str
```

名稱正規化（小寫英數）。

### `_is_wide`

```python
def _is_wide(ch: str) -> bool
```

是否全形字。

### `_is_numeric`

```python
def _is_numeric(text: str) -> bool
```

是否只有數字、標點、貨幣符號與空白。

呼叫：`_is_wide`

### `_classify`

```python
def _classify(base_font: str, wide: bool, looks: str | None=None) -> tuple[str, str]
```

由原字型名（或筆畫外形）判斷類別與繁／簡。

呼叫：`_key`

### `usual_faces`

```python
def usual_faces(index: FontIndex, text: str) -> list[FontFace]
```

影像比對時加入的常用宋體與黑體候選。

呼叫：`_is_wide`、`_is_numeric`、`substitute`

### `substitute`

```python
def substitute(index: FontIndex, base_font: str, text: str, looks: str | None=None) -> FontFace | None
```

主函式：依優先清單挑出替代字型。

呼叫：`_is_wide`、`_classify`、`_key`、`_is_numeric`、`rank`

#### `substitute.rank`

```python
def rank(f: FontFace)
```

同一家族內的排序鍵：粗細、斜體、字重接近度。

呼叫：`_key`
