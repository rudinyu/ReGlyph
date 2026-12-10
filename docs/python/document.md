# 文件開啟、PDF 原生編輯與影像文件

[← 回索引](README.md)｜[導讀](guide.md) | [English](en/document.md)

- [`core/src/reglyph_core/document/__init__.py`](#coresrcreglyph_coredocument__init__py)
- [`core/src/reglyph_core/document/opener.py`](#coresrcreglyph_coredocumentopenerpy)
- [`core/src/reglyph_core/document/pdf/__init__.py`](#coresrcreglyph_coredocumentpdf__init__py)
- [`core/src/reglyph_core/document/pdf/content_stream.py`](#coresrcreglyph_coredocumentpdfcontent_streampy)
- [`core/src/reglyph_core/document/pdf/editor.py`](#coresrcreglyph_coredocumentpdfeditorpy)
- [`core/src/reglyph_core/document/pdf/font_codec.py`](#coresrcreglyph_coredocumentpdffont_codecpy)
- [`core/src/reglyph_core/document/pdf/mupdf_backend.py`](#coresrcreglyph_coredocumentpdfmupdf_backendpy)
- [`core/src/reglyph_core/document/raster.py`](#coresrcreglyph_coredocumentrasterpy)

## core/src/reglyph_core/document/__init__.py

空的套件標記。

原始碼：[core/src/reglyph_core/document/__init__.py](../../core/src/reglyph_core/document/__init__.py)

## core/src/reglyph_core/document/opener.py

把檔案開成可檢視文件（PDF 或影像）。在請求執行緒池執行，因為大檔雜湊需要時間。

原始碼：[core/src/reglyph_core/document/opener.py](../../core/src/reglyph_core/document/opener.py)

### `content_key`

```python
def content_key(path: Path, progress: Callable[[int, int], None] | None=None, cancelled: Callable[[], bool] | None=None) -> str
```

分段計算檔案內容 SHA-256 前綴作為快取鍵，可回報進度與取消。

呼叫：`protocol.RpcFailure`

### `probe`

```python
def probe(path: Path) -> dict
```

檢查檔案類型與密碼，回傳各頁尺寸與座標矩陣、是否簽章，以及第一頁是否為掃描（只用來提早預熱 OCR）；不支援時丟 `RpcFailure`。

呼叫：`protocol.RpcFailure`、`page_is_scan`

### `page_is_scan`

```python
def page_is_scan(page) -> bool
```

一頁 PDF 是否為沒有文字層的掃描影像。每一頁各自判斷：PDF 可以混合原生頁與掃描頁；帶 OCR 文字層的掃描頁算原生文字。

## core/src/reglyph_core/document/pdf/__init__.py

空的套件標記。

原始碼：[core/src/reglyph_core/document/pdf/__init__.py](../../core/src/reglyph_core/document/pdf/__init__.py)

## core/src/reglyph_core/document/pdf/content_stream.py

精簡的 PDF 內容串流斷詞器：找出文字繪製運算子（Tj、TJ、'、"）的字串運算元、精確位元組範圍與當時文字狀態，讓編輯器只改幾個位元組。

原始碼：[core/src/reglyph_core/document/pdf/content_stream.py](../../core/src/reglyph_core/document/pdf/content_stream.py)

### `class Token`

一個語彙單元：種類、位元組起訖、解碼值。

欄位：`kind`、`start`、`end`、`value`

### `class ShowString`

文字繪製運算子的一個字串運算元。

欄位：`stream_index`、`token`、`font_resource`、`operator`

### `_read_literal`

```python
def _read_literal(data: bytes, i: int) -> tuple[bytes, int]
```

解碼 `( )` 字串（跳脫、八進位、巢狀括號、續行）。

### `tokenize`

```python
def tokenize(data: bytes) -> Iterator[Token]
```

把內容串流切成 Token（含註解、十六進位字串、名稱、行內影像跳過）；容忍散落的分隔字元。

呼叫：`_read_literal`、`Token`

### `show_strings`

```python
def show_strings(streams: list[bytes]) -> tuple[list[ShowString], list[str]]
```

依繪製順序列出所有文字字串與其字型，並記錄未追入的構造（如 Form XObject）。

呼叫：`tokenize`、`ShowString`

### `encode_string_token`

```python
def encode_string_token(original: Token, raw: bytes) -> bytes
```

以原本的語法（字面或十六進位）序列化新位元組。

### `class TextState`

影響字距的文字狀態（字型、字級、Tc、Tw、Tz、Ts）。

欄位：`font`、`size`、`char_spacing`、`word_spacing`、`h_scale`、`rise`

### `class TextOp`

一個文字繪製運算子及改寫所需的位元組範圍。

欄位：`ordinal`、`stream_index`、`operator`、`operand_span`、`operator_span`、`members`、`state`

#### `TextOp.strings`

```python
def strings(self) -> list[Token]
```

運算元中的字串成員。

### `_num`

```python
def _num(tok) -> float | None
```

取數值 Token 的浮點值。

### `text_ops`

```python
def text_ops(streams: list[bytes]) -> tuple[list[TextOp], list[str]]
```

走訪頁面所有串流，追蹤 q/Q 與文字狀態，回傳全部 `TextOp` 與備註。

呼叫：`TextState`、`tokenize`、`_num`、`TextOp`

## core/src/reglyph_core/document/pdf/editor.py

原生 PDF 文字編輯。單位是一個文字繪製運算子：改寫其中一段連續字形，未改的字串保留原位元組，用 TJ 字距依版面模式定位。寧可拒絕也不猜：串流與 texttrace 不一致、缺字、超出可用空間。

原始碼：[core/src/reglyph_core/document/pdf/editor.py](../../core/src/reglyph_core/document/pdf/editor.py)

### `class Layout(str, Enum)`

新文字相對舊文字的放置方式（靠左、靠右、置中、對齊小數點、塞入原框）。

### `class EditStatus(str, Enum)`

編輯結果狀態。

### `class NotEditable(Exception)`

頁面或運算子無法安全編輯。

### `class GlyphInfo`

頁面上的一個字形（運算子、字碼、字元、邊框、原點）。

欄位：`op`、`index`、`code`、`char`、`bbox`、`origin`

### `class PageModel`

一頁的解析結果。

欄位：`ops`、`stream_xrefs`、`glyphs`、`by_op`、`span_of`、`problem`

### `class Anchor`

以（頁、運算子、字形範圍、預期文字）定位。

欄位：`page`、`op`、`start`、`end`、`text`

### `class EditOutcome`

取代結果：狀態、寬度差、溢出、缺字、使用的替代字型、新位置。

欄位：`status`、`detail`、`width_delta_pt`、`overflow_pt`、`missing`、`fallback_font`、`substituted`、`anchor`、`rect_mu`

### `_fmt_num`

```python
def _fmt_num(x: float) -> bytes
```

把數字格式化成精簡的 PDF 位元組。

### `class PdfEditor`

就地編輯一份開啟中的 PyMuPDF 文件；呼叫端需持有鎖。

#### `PdfEditor.__init__`

```python
def __init__(self, doc: pymupdf.Document, fallback=None)
```

設定文件、替代字型、鎖、字型編碼快取、頁面模型 LRU 快取與原始串流備份。

#### `PdfEditor._codec`

```python
def _codec(self, page: pymupdf.Page, resource: str) -> FontCodec
```

取得並快取頁面某字型資源的 `FontCodec`。

呼叫：`font_codec.UnsupportedFont`、`font_codec.load_codec`

#### `PdfEditor.codec_for`

```python
def codec_for(self, pno: int, op: TextOp) -> FontCodec
```

取得某運算子所用字型的編碼器。

呼叫：`NotEditable`、`self._codec`

#### `PdfEditor.op_codes`

```python
def op_codes(self, pno: int, op: TextOp) -> list[int]
```

運算子中所有字碼。

呼叫：`self.codec_for`

#### `PdfEditor.page_model`

```python
def page_model(self, pno: int) -> PageModel
```

解析頁面：配對內容串流字碼與 texttrace 字形；最多快取 32 頁。

呼叫：`content_stream.text_ops`、`self.op_codes`、`GlyphInfo`、`PageModel`

#### `PdfEditor.invalidate`

```python
def invalidate(self, pno: int) -> None
```

丟棄某頁快取。

#### `PdfEditor.glyph_at`

```python
def glyph_at(self, pno: int, x_mu: float, y_mu: float) -> tuple[PageModel, int] | None
```

找出座標下最接近中心的字形。

呼叫：`self.page_model`

#### `PdfEditor.op_text`

```python
def op_text(self, pno: int, op: int) -> str
```

某運算子畫出的文字。

呼叫：`self.page_model`

#### `PdfEditor._own_glyphs`

```python
def _own_glyphs(self, pno: int, resource: str) -> dict[str, list]
```

蒐集本頁以原字型畫出的字元輪廓（供替代字型比大小與判類別）。

呼叫：`self.page_model`、`self.codec_for`

#### `PdfEditor._match_size`

```python
def _match_size(self, own: dict[str, list], face, new_text: str) -> SizeMatch
```

比較原字型與替代字型輪廓，算出縮放與基線位移。

呼叫：`shape.reference_kind`、`embed.outlines`、`shape.match_size`

#### `PdfEditor._save_original`

```python
def _save_original(self, xref: int) -> None
```

第一次修改前備份串流。

#### `PdfEditor.restore_page`

```python
def restore_page(self, pno: int) -> None
```

把頁面內容串流還原成未編輯狀態。

呼叫：`self.invalidate`

#### `PdfEditor.touched_pages`

```python
def touched_pages(self) -> set[int]
```

改過的頁。

#### `PdfEditor.resolve`

```python
def resolve(self, anchor: Anchor) -> Anchor | None
```

依錨點重新找到原文字（容許先前編輯造成的偏移）；不唯一則回 None。

呼叫：`self.page_model`、`self.op_text`、`Anchor`

#### `PdfEditor.replace`

```python
def replace(self, anchor: Anchor, new_text: str, layout: Layout=Layout.ALIGN_LEFT, allow_overflow: bool=False, dry_run: bool=False, preferred_font: str | None=None) -> EditOutcome
```

核心取代函式：檢查缺字（必要時選替代字型）、計算字寬差與版面位移、檢查可用空間；dry-run 只回報，否則改寫串流。

呼叫：`self.page_model`、`EditOutcome`、`self.resolve`、`self.codec_for`、`shape.SizeMatch`、`self._own_glyphs`、`shape.class_from_strokes`、`self._match_size`、`adv`、`fb_adv`、`upto_dot`、`self._free_space`、`Anchor`、`self._replace_with_fallback`、`self._fill_widths`、`self._build_operand`、`self._write`

#### `PdfEditor.replace.adv`

```python
def adv(code: int) -> float
```

原字型某字碼的前進量（含字距）。

#### `PdfEditor.replace.fb_adv`

```python
def fb_adv(ch: str) -> float
```

替代字型某字元的前進量（全形保持節距）。

呼叫：`shape.is_full_width`

#### `PdfEditor.replace.upto_dot`

```python
def upto_dot(codes, text, width=None)
```

小數點之前的總寬。

呼叫：`adv`

#### `PdfEditor._fill_widths`

```python
def _fill_widths(self, codec: FontCodec, fill: dict[int, float]) -> None
```

對 PDF 宣告寬度為 0 或缺漏的字形補上字型程式中的真實寬度，並清 MuPDF 字型快取。

呼叫：`_fmt_num`、`self.invalidate`

#### `PdfEditor._free_space`

```python
def _free_space(self, m: PageModel, a: Anchor, sx0: float, sx1: float) -> tuple[float, float]
```

選取範圍到同一行左右鄰字（或頁緣）的距離。

#### `PdfEditor._build_operand`

```python
def _build_operand(self, data: bytes, op: TextOp, codec: FontCodec, items, first: int, last: int, new_codes: list[int], pre: float, post: float, gap: float, as_array: bool) -> bytes
```

組出新的運算元位元組：保留未動成員、切開起訖字串、插入字距。

呼叫：`content_stream.encode_string_token`、`raw`、`string`、`_fmt_num`

#### `PdfEditor._build_operand.raw`

```python
def raw(tok) -> bytes
```

取原位元組。

#### `PdfEditor._build_operand.string`

```python
def string(codes: list[int], like) -> list[bytes]
```

把字碼編成字串。

呼叫：`content_stream.encode_string_token`

#### `PdfEditor._replace_with_fallback`

```python
def _replace_with_fallback(self, pno, m, op, a, codec, items, first, last, new_text, face, widths, pre, post, gap, delta_pt, over, changed, match: SizeMatch) -> EditOutcome
```

把運算子拆成「前段｜切換到替代字型畫新文字｜切回｜後段」，其餘文字位置不動。

呼叫：`EditOutcome`、`self._save_original`、`raw`、`string`、`_fmt_num`、`shape.is_full_width`、`self.invalidate`、`Anchor`

#### `PdfEditor._replace_with_fallback.raw`

```python
def raw(tok) -> bytes
```

取原位元組。

#### `PdfEditor._replace_with_fallback.string`

```python
def string(codes, like) -> list[bytes]
```

把字碼編成字串。

呼叫：`content_stream.encode_string_token`

#### `PdfEditor._write`

```python
def _write(self, pno: int, op: TextOp, operand: bytes, operator: str) -> None
```

把新運算元寫回串流。

呼叫：`self.page_model`、`self._save_original`、`self.invalidate`

#### `PdfEditor.save_copy`

```python
def save_copy(self, path: Path, **kw) -> None
```

加鎖存一份副本。

## core/src/reglyph_core/document/pdf/font_codec.py

每個字型的編碼輔助：位元組↔字碼↔Unicode、字形是否存在、寬度。支援簡單 TrueType、Type0 Identity、嵌入 CFF 的 Type1、未嵌入的標準拉丁字型；其他一律拒絕。

原始碼：[core/src/reglyph_core/document/pdf/font_codec.py](../../core/src/reglyph_core/document/pdf/font_codec.py)

### `class UnsupportedFont(Exception)`

不支援的字型。

### `_resolve`

```python
def _resolve(doc: pymupdf.Document, xref: int, key: str) -> tuple[str, str]
```

取物件的鍵值，遇間接參照就解開。

### `_parse_w_array`

```python
def _parse_w_array(text: str) -> dict[int, float]
```

解析 CIDFont `/W` 寬度陣列，容忍損壞並限制範圍大小。

### `parse_tounicode`

```python
def parse_tounicode(data: bytes) -> dict[int, str]
```

解析 ToUnicode CMap（bfchar、bfrange）。

呼叫：`u`

#### `parse_tounicode.u`

```python
def u(hexstr: bytes) -> str
```

十六進位轉 UTF-16BE 文字。

### `class FontCodec`

一個字型的編碼與字形資訊。

欄位：`xref`、`resource`、`base_font`、`subtype`、`code_len`、`to_unicode`、`widths`、`default_width`、`_glyphs`、`_order`、`_is_cid_cff`、`_cmaps`、`_cid_to_gid`、`_enc_unicode`、`_symbolic`、`_hmtx`、`_upem`、`_names`、`_matrix`、`first_char`、`last_char`、`program_kind`

#### `FontCodec.codes`

```python
def codes(self, raw: bytes) -> list[int]
```

位元組切成字碼。

#### `FontCodec.encode`

```python
def encode(self, codes: list[int]) -> bytes
```

字碼轉位元組。

#### `FontCodec.width`

```python
def width(self, code: int) -> float
```

字碼寬度。

#### `FontCodec.code_for`

```python
def code_for(self, ch: str) -> int | None
```

找出對應某字元且嵌入字型中確實有輪廓的字碼。

呼叫：`self.glyph_has_outline`

#### `FontCodec._glyph_name`

```python
def _glyph_name(self, code: int) -> str | None
```

依字型類型把字碼對應到字形名稱（CMap、CIDToGIDMap、差異編碼等）。

#### `FontCodec.program_width`

```python
def program_width(self, code: int) -> float | None
```

字型程式中的字形前進量。

呼叫：`self._glyph_name`

#### `FontCodec.width_is_missing`

```python
def width_is_missing(self, code: int) -> bool
```

判斷 PDF 是否沒給該字形真實寬度（Word 常見）。

呼叫：`self.program_width`

#### `FontCodec.outline`

```python
def outline(self, code: int) -> list[list[tuple[float, float]]] | None
```

字形輪廓（1/1000 em）。

呼叫：`self._glyph_name`、`shape.outline`

#### `FontCodec.glyph_has_outline`

```python
def glyph_has_outline(self, code: int) -> bool
```

字形是否非空。

呼叫：`self._glyph_name`

### `_attach_program`

```python
def _attach_program(codec: FontCodec, buf: bytes, ext: str) -> None
```

載入嵌入字型程式（TrueType／OpenType 或裸 CFF）到編碼器。

### `_encoding_entry`

```python
def _encoding_entry(doc: pymupdf.Document, xref: int) -> tuple[str | None, dict[int, str]]
```

讀簡單字型的 `/Encoding`：基底編碼名稱與 `/Differences` 對照。

### `_base_chars`

```python
def _base_chars(base: str | None) -> dict[int, str]
```

指定基底編碼的字碼→字元表。

### `_simple_encoding`

```python
def _simple_encoding(doc: pymupdf.Document, xref: int) -> dict[int, str]
```

合併基底與差異，得到簡單字型的字碼→字元。

呼叫：`_encoding_entry`、`_base_chars`

### `_simple_widths`

```python
def _simple_widths(doc: pymupdf.Document, xref: int) -> tuple[int, dict[int, float]]
```

讀 `/FirstChar` 與 `/Widths`。

呼叫：`_resolve`

### `_load_type1`

```python
def _load_type1(doc: pymupdf.Document, xref: int, resource: str, base: str, tu: dict[int, str]) -> FontCodec
```

建立 Type1 字型編碼器（嵌入 CFF 或標準字型），整合內建編碼、/Encoding 與 ToUnicode。

呼叫：`_simple_widths`、`FontCodec`、`_attach_program`、`UnsupportedFont`、`_encoding_entry`、`_base_chars`

### `load_codec`

```python
def load_codec(doc: pymupdf.Document, xref: int, resource: str) -> FontCodec
```

依字型子類型（Type0、Type1、TrueType）建立 `FontCodec` 並掛上嵌入程式；不支援就丟例外。

呼叫：`parse_tounicode`、`UnsupportedFont`、`_resolve`、`_parse_w_array`、`FontCodec`、`_load_type1`、`_simple_widths`、`_simple_encoding`、`_attach_program`

## core/src/reglyph_core/document/pdf/mupdf_backend.py

早期驗證階段的 PyMuPDF 後端：點擊→字元與字型→改一個字→另存。只改一個字串運算元的位元組，不用 redaction。

原始碼：[core/src/reglyph_core/document/pdf/mupdf_backend.py](../../core/src/reglyph_core/document/pdf/mupdf_backend.py)

### `class EditError(Exception)`

編輯錯誤。

### `class _GlyphSlot`

一個字碼在內容串流中的位置。

欄位：`show`、`code_index`、`code`、`codec`

### `class _PageIndex`

頁面字碼索引。

欄位：`stream_xrefs`、`slots`、`notes`

### `class PdfDocument`

單字編輯用的文件包裝。

#### `PdfDocument.__init__`

```python
def __init__(self, path: str | Path)
```

開啟文件並建立快取。

#### `PdfDocument.page_count`

```python
def page_count(self) -> int
```

頁數。

#### `PdfDocument.is_signed`

```python
def is_signed(self) -> bool
```

是否簽章。

#### `PdfDocument.page_size`

```python
def page_size(self, page: int) -> tuple[float, float]
```

頁面尺寸。

#### `PdfDocument._to_mu`

```python
def _to_mu(self, page: pymupdf.Page, x: float, y: float) -> pymupdf.Point
```

使用者座標轉 MuPDF。

#### `PdfDocument._to_user_quad`

```python
def _to_user_quad(self, page: pymupdf.Page, bbox) -> Quad
```

邊框轉使用者座標四邊形。

呼叫：`model.Quad`

#### `PdfDocument._codec`

```python
def _codec(self, page: pymupdf.Page, resource: str) -> FontCodec
```

取得字型編碼器（快取）。

呼叫：`font_codec.UnsupportedFont`、`font_codec.load_codec`

#### `PdfDocument._page_index`

```python
def _page_index(self, pno: int) -> _PageIndex
```

建立頁面字碼索引。

呼叫：`content_stream.show_strings`、`font_codec.UnsupportedFont`、`self._codec`、`_GlyphSlot`、`_PageIndex`

#### `PdfDocument.hit_test`

```python
def hit_test(self, pno: int, x: float, y: float) -> HitResult | None
```

回傳座標下的字形、樣式、所在數字範圍；對不上時丟錯。

呼叫：`self._to_mu`、`self._page_index`、`EditError`、`model.FontRef`、`model.TextStyle`、`model.HitResult`、`model.Glyph`、`self._to_user_quad`、`model.ContentRef`

#### `PdfDocument.replace_char`

```python
def replace_char(self, hit: HitResult, new_char: str, allow_wider: bool=False) -> EditResult
```

以同字型取代一個字；缺字或變寬時回報而不套用。

呼叫：`self._page_index`、`EditError`、`model.EditResult`、`content_stream.encode_string_token`

#### `PdfDocument.render_clip`

```python
def render_clip(self, pno: int, rect_user: tuple[float, float, float, float], dpi: int=144) -> pymupdf.Pixmap
```

渲染指定區域。

呼叫：`self._to_mu`

#### `PdfDocument.save_as`

```python
def save_as(self, path: str | Path) -> Path
```

另存新檔，拒絕覆寫原檔。

呼叫：`EditError`

#### `PdfDocument.close`

```python
def close(self) -> None
```

關閉文件。

## core/src/reglyph_core/document/raster.py

存取頁面背後影像的像素（影像文件或掃描 PDF）。在影像原解析度上編輯；PDF 保留原影像物件位元組以便完全還原。

原始碼：[core/src/reglyph_core/document/raster.py](../../core/src/reglyph_core/document/raster.py)

### `class RasterError(Exception)`

影像處理錯誤。

### `class PageImage`

頁面影像：目前與原始像素、座標矩陣、PDF 影像物件資訊。

欄位：`pixels`、`original`、`gray`、`to_page`、`xref`、`jpeg`、`orig_object`、`orig_stream`

#### `PageImage.to_pixel`

```python
def to_pixel(self) -> pymupdf.Matrix
```

頁面座標轉像素矩陣。

### `_to_bgr`

```python
def _to_bgr(pix: pymupdf.Pixmap) -> tuple[np.ndarray, bool]
```

pixmap 轉 BGR 陣列並回報是否灰階。

### `load`

```python
def load(doc: pymupdf.Document, pno: int, source_path: str | None=None) -> PageImage
```

載入頁面影像；PDF 頁需有覆蓋過半頁面的影像。

呼叫：`_to_bgr`、`PageImage`、`RasterError`

### `write_back`

```python
def write_back(doc: pymupdf.Document, pno: int, im: PageImage) -> None
```

把編輯後像素寫回同一個影像物件（JPEG 仍用 JPEG，其他無損）。

呼叫：`RasterError`

### `restore`

```python
def restore(doc: pymupdf.Document, pno: int, im: PageImage) -> None
```

逐位元組還原原始影像物件。
