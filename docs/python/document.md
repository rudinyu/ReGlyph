# 文件開啟、PDF 原生編輯與影像文件

[← 回索引](README.md)｜[導讀](guide.md) | [English](en/document.md)

- [`core/src/reglyph_core/document/__init__.py`](#coresrcreglyph_coredocument__init__py)
- [`core/src/reglyph_core/document/opener.py`](#coresrcreglyph_coredocumentopenerpy)
- [`core/src/reglyph_core/document/pdf/__init__.py`](#coresrcreglyph_coredocumentpdf__init__py)
- [`core/src/reglyph_core/document/pdf/content_stream.py`](#coresrcreglyph_coredocumentpdfcontent_streampy)
- [`core/src/reglyph_core/document/pdf/editor.py`](#coresrcreglyph_coredocumentpdfeditorpy)
- [`core/src/reglyph_core/document/pdf/font_codec.py`](#coresrcreglyph_coredocumentpdffont_codecpy)
- [`core/src/reglyph_core/document/pdf/forms.py`](#coresrcreglyph_coredocumentpdfformspy)
- [`core/src/reglyph_core/document/pdf/mupdf_backend.py`](#coresrcreglyph_coredocumentpdfmupdf_backendpy)
- [`core/src/reglyph_core/document/pdf/zorder.py`](#coresrcreglyph_coredocumentpdfzorderpy)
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
def probe(path: Path, password: str | None=None) -> dict
```

檢查檔案類型與密碼，回傳各頁尺寸與座標矩陣、是否簽章，以及第一頁是否為掃描（只用來提早預熱 OCR）；不支援時丟 `RpcFailure`。需要密碼的 PDF 用 `password` 開啟：沒有或不對時丟 `NEEDS_PASSWORD`（`data.wrong`），成功時多回傳 `locked` 與 `permissions`。見 [有密碼的 PDF](../pdf-password.md)。

呼叫：`protocol.RpcFailure`、`page_is_scan`

### `unlock`

```python
def unlock(path: Path, password: str, out: Path) -> None
```

把有密碼的 PDF 存成沒有加密的工作副本 `out`（先寫暫存檔再換名），編輯時用它代替原檔；原檔永不寫入。

呼叫：`protocol.RpcFailure`

### `page_is_scan`

```python
def page_is_scan(page) -> bool
```

一頁 PDF 是否為掃描影像，且頁上的文字（若有）都沒有畫出來。每一頁各自判斷：PDF 可以混合原生頁與掃描頁。可搜尋的掃描頁（整頁影像上疊一層隱形的 OCR 文字，描繪模式 3，Acrobat 或掃描器軟體會這樣寫）算掃描頁：頁面顯示的是影像，所以要改的是影像；頁上只要有畫出來的文字，就算原生頁。先看 `get_text`，有文字時才逐 span 用 `span_painted` 判斷。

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

原生 PDF 文字編輯。單位是一個文字繪製運算子：改寫其中一段連續字形，未改的字串保留原位元組，用 TJ 字距依版面模式定位。寧可拒絕也不猜：串流與 texttrace 不一致、缺字、超出可用空間。例外只有一個，在任何錨點存在之前：開啟文件時，使用 Type3 字型的頁面會把只用 `x 0 Td` 隔開的單字形運算子合併成一個 TJ（`_join_runs`），每個字形位置不變，之後的內容也不移動，讓整個詞或數字能被找到和編輯。

原始碼：[core/src/reglyph_core/document/pdf/editor.py](../../core/src/reglyph_core/document/pdf/editor.py)

### `class Layout(str, Enum)`

新文字相對舊文字的放置方式（靠左、靠右、置中、對齊小數點、塞入原框）。

### `class EditStatus(str, Enum)`

編輯結果狀態。

### `class NotEditable(Exception)`

頁面或運算子無法安全編輯。

### `class GlyphInfo`

頁面上的一個字形（運算子、字碼、字元、邊框、原點）。

欄位：`op`、`index`、`code`、`char`、`bbox`、`origin`、`painted`（False：隱形文字，描繪模式 3 或不透明度為 0）

### `class PageModel`

一頁的解析結果。

欄位：`ops`、`stream_xrefs`、`glyphs`、`by_op`、`span_of`、`problem`

### `class Run`

相鄰、畫法相同且前後相接的運算子，讀起來是一段文字。

欄位：`ops`、`glyphs`、`starts`

### `class Anchor`

以（頁、運算子、字形範圍、預期文字）定位；文字跨運算子時，`end_op` 是最後一個運算子，`end` 沿著 Run 的字形往下數。

欄位：`page`、`op`、`start`、`end`、`text`、`end_op`

### `class EditOutcome`

取代結果：狀態、寬度差、溢出、缺字、使用的替代字型、新位置。

欄位：`status`、`detail`、`width_delta_pt`、`overflow_pt`、`missing`、`fallback_font`、`substituted`、`anchor`、`rect_mu`

### `span_painted`

```python
def span_painted(span: dict) -> bool
```

texttrace 的一個 span 是否在頁面上留下墨跡。描繪模式 3（MuPDF 的 span type 3）或不透明度為 0 的文字只供搜尋與複製：例如可搜尋掃描頁的 OCR 文字層。

### `_drawn_spans`

```python
def _drawn_spans(trace: list[dict]) -> list[tuple[int, dict]]
```

texttrace 的 span，每段文字只算一次：描邊模式 2（填色加描邊，常見的假粗體）MuPDF 會回報兩次（填色 span 與字形相同的描邊 span），去掉描邊那一半；前面沒有對應填色的描邊 span（模式 1，空心字）保留。

### `_fmt_num`

```python
def _fmt_num(x: float) -> bytes
```

把數字格式化成精簡的 PDF 位元組。

### `_fmt_kern`

```python
def _fmt_kern(x: float) -> bytes
```

合併後的字距或 `Td` 值，精確到字級的百萬分之一，讓每個字形留在原位。

### `_glyph_origins`

```python
def _glyph_origins(page: pymupdf.Page) -> list[tuple[int, tuple[float, float]]]
```

頁面上每個字形的字碼與原點（MuPDF 的 texttrace），用來確認合併後畫在原處。

### `_num_of`

```python
def _num_of(tok) -> float | None
```

數字 token 的值；不是數字時為 None。

### `class PdfEditor`

就地編輯一份開啟中的 PyMuPDF 文件；呼叫端需持有鎖。

#### `PdfEditor.__init__`

```python
def __init__(self, doc: pymupdf.Document, fallback=None)
```

設定文件、替代字型、鎖、字型編碼快取、頁面模型 LRU 快取與原始串流備份。使用 Type3 字型的頁面接著合併單字形運算子（`joined_runs` 記下合併了幾段）。

呼叫：`self._join_runs`

#### `PdfEditor._join_runs`

```python
def _join_runs(self, pno: int) -> int
```

把 Type3 字型中只用 `x 0 Td` 隔開的文字運算子合併成一個 `TJ`。一段從畫在行首的 `Tj` 或 `TJ` 開始（上次畫字後出現過 `Td`、`TD`、`Tm`、`T*` 或 `BT`），之後每個成員前面只有水平的 `Td`，所以字型和文字狀態都一樣。TJ 字距用字寬算出，讓每個字形在原處；後面接同樣總量的 `Td` 和只有數字的 `TJ`，讓行首與目前位置和原本一樣，之後的內容不會移動。字寬不是整數（以字級的 1/1000 計）或 MuPDF 算出的字寬（32 位元浮點後取整）不同的段落不合併，因為合併後的位置取決於字寬，而 MuPDF 和其他閱讀器取整方式不同。合併後逐一比對字形原點，有任何移動就還原整頁。回傳合併的段數。

呼叫：`text_ops`、`tokenize`、`_num_of`、`self._codec`、`_fmt_kern`、`_glyph_origins`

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

解析頁面：配對內容串流字碼與 texttrace 字形；最多快取 32 頁。不能編輯的文字連同原因放在 `PageModel.locked`，同頁其他文字照常可編輯。

呼叫：`content_stream.text_ops`、`_drawn_spans`、`self.op_codes`、`self._glyphs_by_colour`、`GlyphInfo`、`PageModel`

#### `PdfEditor._glyphs_by_colour`

```python
def _glyphs_by_colour(self, pno: int, xrefs: list[int], streams: list[bytes], ops: list[TextOp], flat) -> list[list[int]] | None
```

光靠數字數無法配對時（表單、註解、表單欄位、隱藏圖層的文字，或讀不了的字型），找出每個文字運算子畫了哪些字形：暫時替每個運算子塗上獨有的顏色，重新取得 texttrace 讀回顏色，再把串流還原。結果與原頁不是同樣的文字時回傳 None。

呼叫：`_drawn_spans`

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

#### `PdfEditor.runs`

```python
def runs(self, pno: int) -> list[Run]
```

本頁可編輯的文字，依繪製順序；前後相接的運算子合為一段。

#### `PdfEditor._merge`

```python
def _merge(self, pno: int, m: PageModel, a: Anchor) -> tuple[bytes, Anchor]
```

把跨運算子的選取字形全部移到第一個運算子，位置不變；每個運算子的前進量也不變，其他文字不受影響。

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

#### `PdfEditor.keep_stream`

```python
def keep_stream(self, pno: int, xref: int) -> None
```

page 的編輯第一次改動某個串流前記下它的位元組：頁面自己的內容串流，或頁面畫的表單（之後 `restore_page` 也會還原它）。

呼叫：`self._save_original`

#### `PdfEditor.keep_key`

```python
def keep_key(self, pno: int, xref: int, key: str) -> None
```

page 的編輯第一次改動某物件的鍵（註解的旗標）前記下它的值，之後 `restore_page` 會還原。

#### `PdfEditor.restore_page`

```python
def restore_page(self, pno: int) -> None
```

把頁面內容串流、它的編輯改過的表單與設過的鍵，還原成未編輯狀態。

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

對 PDF 宣告寬度為 0 或缺漏的字形補上字型程式中的真實寬度，並清 MuPDF 字型快取。Type0 字型的 `/W` 以 CID 寫入。

呼叫：`_fmt_num`、`font_codec.descendant_font`、`self.invalidate`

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

## core/src/reglyph_core/document/pdf/forms.py

把 Form XObject 裡的文字變成頁面自己的文字：頁面第一次使用時，把畫出含文字表單的 `Do` 換成表單的內容（儲存狀態、套用 Matrix、以 BBox 裁切、內容、還原），資源以自己的名稱加進頁面。表單本身不變，所以共用它的其他頁不受影響。字形與畫面前後不同就還原；圖樣、預設色彩空間與選擇性內容的表單保持原狀。

#### `inline_forms`

```python
def inline_forms(doc: pymupdf.Document, pno: int) -> bool
```

把這一頁含文字的表單換成其內容；頁面有改變時回傳 True，外觀不變。

原始碼：[core/src/reglyph_core/document/pdf/forms.py](../../core/src/reglyph_core/document/pdf/forms.py)

## core/src/reglyph_core/document/pdf/font_codec.py

每個字型的編碼輔助：位元組↔字碼↔Unicode、字形是否存在、寬度。支援簡單 TrueType、Type0 Identity、MuPDF 認得的其他 CMap 的 Type0（預先定義的中日韓 CMap，如 UniCNS-UTF16-H、90ms-RKSJ-H、ETen-B5-H，以及嵌入的 CMap；字型程式嵌入與否皆可）、嵌入 CFF 的 Type1、未嵌入的標準拉丁字型，以及 Type3（Chrome／Skia 把無法嵌入的字型寫成 Type3，每個字形範圍一個字型）；其他一律拒絕。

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

解析 ToUnicode CMap（bfchar、bfrange）。損壞的單一項目只跳過該項，不會讓整個字型無法讀取。

呼叫：`_utf16`

### `_utf16`

```python
def _utf16(hexstr: bytes) -> str | None
```

ToUnicode 的目的字串（十六進位 UTF-16BE）轉文字。PyMuPDF 把 BMP 以外的字元寫成 5～6 位的碼位（如 `<1f10b>`）而不是代理對，這種寫法當碼位讀；兩者都不是則回傳 None。

### `class _CMap`

MuPDF 讀到的 Type0 字型 CMap：字串怎麼切成字碼、每個字碼的 CID。用 MuPDF 自己的 CMap（預先定義的中日韓 CMap 內建於 MuPDF，嵌入的 CMap 從串流解析），字碼就和 MuPDF 畫出的字形一致。

#### `_CMap.load`

```python
def load(cls, doc: pymupdf.Document, t: str, v: str) -> _CMap
```

依 `/Encoding` 的名稱（預先定義）或串流參照（嵌入）載入 CMap。

#### `_CMap.split`

```python
def split(self, raw: bytes) -> list[tuple[int, int]]
```

字串中每個字碼與其位元組數，用 MuPDF 的 `pdf_decode_cmap` 依 codespace 切開（1～4 位元組、混合長度皆可）。

#### `_CMap.encode`

```python
def encode(self, code: int) -> bytes
```

一個字碼的位元組：CMap 讀回仍是同一字碼的最短寫法。

呼叫：`self.split`

#### `_CMap.cid`

```python
def cid(self, code: int) -> int | None
```

字碼對應的 CID；CMap 沒有對應則為 None。

#### `_CMap.unicode_encoding`

```python
def unicode_encoding(self) -> str | None
```

Uni… CMap 的字碼所用的 Unicode 形式（UCS2／UTF16／UTF32／UTF8）。

### `class FontCodec`

一個字型的編碼與字形資訊。

欄位：`xref`、`resource`、`base_font`、`subtype`、`code_len`、`to_unicode`、`widths`（簡單字型以字碼、Type0 以 CID 為鍵）、`default_width`、`_glyphs`、`_order`、`_is_cid_cff`、`_cmaps`、`_cid_to_gid`、`_enc_unicode`、`_symbolic`、`_hmtx`、`_upem`、`_names`、`_matrix`、`first_char`、`last_char`、`program_kind`、`_cmap`（非 Identity 的 CMap）、`_cid_unicode`（Adobe-<ordering>-UCS2，CID→Unicode）

#### `FontCodec.codes`

```python
def codes(self, raw: bytes) -> list[int]
```

位元組切成字碼。非 Identity 的 CMap 由 `_CMap.split` 切；CMap 對應不到 CID 的字碼 MuPDF 不畫也不前進，因此不算字形。

#### `FontCodec.encode`

```python
def encode(self, codes: list[int]) -> bytes
```

字碼轉位元組。

#### `FontCodec.mupdf_width`

```python
def mupdf_width(self, code: int) -> float | None
```

Type3 字形在 MuPDF 裡的字寬：`a * W * 1000` 以 32 位元浮點計算後取整（`pdf_add_hmtx` 只存整數）；其他字型回傳 None。

#### `FontCodec.width`

```python
def width(self, code: int) -> float
```

字碼寬度（1/1000 em）：Type0 字型先換成 CID 再查 `/W`。

呼叫：`self.cid`

#### `FontCodec.cid`

```python
def cid(self, code: int) -> int | None
```

Type0 字型的字碼所選的 CID（Identity 時即字碼本身）；簡單字型回傳字碼本身；CMap 對應不到則為 None。

#### `FontCodec.is_word_space`

```python
def is_word_space(self, code: int) -> bool
```

字距（Tw）只作用於單一位元組的字碼 32（PDF 32000 9.3.3）；混合長度的 CMap（如 ETen-B5-H）也適用。

#### `FontCodec.char_of`

```python
def char_of(self, code: int) -> str | None
```

字碼代表的文字：先看 /ToUnicode（或簡單字型的 /Encoding），否則依 CMap：Uni… CMap 本身就是 Unicode，其他經 Adobe-<ordering>-UCS2 由 CID 轉換。

#### `FontCodec._cmap_codes`

```python
def _cmap_codes(self, ch: str) -> list[int]
```

CMap 字型中代表 `ch` 的字碼：依常見編碼（UTF-16、Shift-JIS、Big5、GBK、UHC 等）猜，每個猜測都須是 CMap 的完整字碼、對應到真的 CID，且讀回正是 `ch`。

呼叫：`self.char_of`

#### `FontCodec.code_for`

```python
def code_for(self, ch: str) -> int | None
```

找出對應某字元且嵌入字型中確實有輪廓的字碼。候選字碼來自 ToUnicode，CMap 字型再加上 `_cmap_codes`。

呼叫：`self._cmap_codes`、`self.glyph_has_outline`

#### `FontCodec._glyph_name`

```python
def _glyph_name(self, code: int) -> str | None
```

依字型類型把字碼對應到字形名稱（CMap、CIDToGIDMap、差異編碼等）。Type0 字型先由字碼換成 CID。

呼叫：`self.cid`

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

呼叫：`self.program_width`、`self.cid`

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

### `class _Type3Glyph`

Type3 字形程序當成 fontTools 字形：`draw(pen)` 依 `/FontMatrix` 換成 1/1000 em、y 向上，重放其中的路徑（moveto、lineto、曲線、矩形，含 `q`／`Q`／`cm`）。只有有填色或描邊的路徑才算；影像、漸層與裁切不畫。

### `_load_type3`

```python
def _load_type3(doc: pymupdf.Document, xref: int, resource: str, tu: dict[int, str]) -> FontCodec
```

建立 Type3 字型編碼器：字碼與字元來自 `/Encoding /Differences` 與 ToUnicode；寬度是 `/Widths` 乘上 `/FontMatrix`，換成和其他字型相同的 1/1000 字級；字形來自 `/CharProcs`，有畫出路徑才算有字形（只畫影像的字形算沒有，需要它的新字改用補字字型）。名稱取字型描述的 `/FontName`，讓已安裝的同名字型可以補字。`/FontMatrix` 有旋轉或傾斜時拒絕並說明原因。

呼叫：`_resolve`、`_simple_widths`、`FontCodec`、`_encoding_entry`、`_Type3Glyph`

### `descendant_font`

```python
def descendant_font(doc: pymupdf.Document, xref: int) -> int | None
```

Type0 字型的 CIDFont xref。`/DescendantFonts` 是陣列，可直接寫在字型裡（`[33 0 R]`），也可以是獨立物件（`34 0 R`，Acrobat 的寫法）；後者不能把參照本身當成字型，否則讀不到 `/W`，每個字都變成預設寬度。

### `load_codec`

```python
def load_codec(doc: pymupdf.Document, xref: int, resource: str) -> FontCodec
```

依字型子類型（Type0、Type1、TrueType、Type3）建立 `FontCodec` 並掛上嵌入程式；不支援就丟例外。Type0 的 `/Encoding` 不是 Identity 時載入其 CMap（`_CMap`），讀不到才拒絕。

呼叫：`parse_tounicode`、`_CMap.load`、`UnsupportedFont`、`descendant_font`、`_resolve`、`_parse_w_array`、`FontCodec`、`_load_type1`、`_simple_widths`、`_simple_encoding`、`_load_type3`、`_attach_program`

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

## core/src/reglyph_core/document/pdf/zorder.py

把蓋住文字的繪圖移到文字後面（Word 的「移到文字後面」）。PDF 依內容串流的順序繪製，後畫的蓋住先畫的；被之後畫的影像、不透明色塊或粗線蓋住的字仍在（可選取、可抽出），只是看不見。把該繪圖搬到它蓋住的字之前，字就露出來，其他一切照舊。註解（批註、印章、文字方塊、畫在頁面上的形狀）畫在整頁之後，頁面裡沒有東西能移到它上面；蓋住文字的註解是把它的外觀畫進頁面、放在那段字之前，並設定註解的隱藏旗標：註解仍留在檔案裡（批註內容、作者等），但已成為頁面的一部分。蓋住的判定：字框至少 60% 落在繪圖實際畫到的範圍內（影像的框、填色路徑的內部、描邊路徑的線帶，都要在裁切之內）；會透出底下內容的不算（透明度低於 0.99，或 ExtGState 設了其他混合模式、軟遮罩），虛線也不算。搬動發生在被蓋住的字與繪圖共同所在的串流（頁面或兩者同在的表單）；搬的是包住它、不含其他繪製的最外層 `q…Q`／`BDC…EMC`（連同標記、裁切、顏色與 ExtGState），否則是單獨的 `Do`、行內影像或路徑；原處填成空白（長度不變），複本以 `cm` 還原原本的轉換，並補上新位置缺少的裁切、ExtGState、顏色、線條設定、文字狀態與選用內容標記，新位置設過而原處沒設的則改回預設值。新位置才有的裁切，只有在是矩形且不切到繪圖時才接受；ExtGState 只有在透明度不變時才接受。註解在頁面的暫存副本裡分析：所有註解都先隱藏，與文字重疊的註解各以 `/Artifact BMC q <矩陣> cm /名稱 Do Q EMC` 畫在內容之後（內容外包 `q…Q`，讓它們從初始繪圖狀態開始，和註解一樣）。遮蓋編輯標記、附檔或播放媒體的註解、鎖定的註解、縮放或旋轉時保持大小角度的註解，以及只在某些圖層顯示的註解，會列出原因但不搬。不能重現的一律拒絕並說明原因，不猜。

原始碼：[core/src/reglyph_core/document/pdf/zorder.py](../../core/src/reglyph_core/document/pdf/zorder.py)

### `class GState`

搬動的繪圖必須保留的繪圖狀態：CTM、裁切、ExtGState（名稱，以及它們設的混合模式、軟遮罩、填色與描邊透明度）、填色與描邊色、線條設定、文字狀態。

欄位：`ctm`、`clips`、`gs`、`fill`、`stroke`、`line`、`text`、`ext`

#### `GState.see_fill`

```python
def see_fill(self) -> bool
```

此時畫的填色或影像會不會透出底下的內容（混合模式不是 Normal、有軟遮罩或填色透明度低於 0.99）。

#### `GState.see_stroke`

```python
def see_stroke(self) -> bool
```

同上，看描邊透明度。

### `_snap`

```python
def _snap(st: GState) -> GState
```

複製一份狀態（之後的修改不影響它）。

呼叫：`GState`

### `class _Mark`

一段標記內容（BDC/BMC）：標籤、屬性、起點與當時狀態。

欄位：`tag`、`props`、`offset`、`st`、`outer`、`in_text`

### `class _Place`

串流中兩個運算子之間的一點，及該處的狀態與標記。

欄位：`offset`、`st`、`marked`

### `class _Draw`

某個串流畫的一張影像、一條填色或描邊路徑，或一個表單；記下自身位元組、要搬的單位與狀態，路徑另記點、點的外框，以及 MuPDF 記錄的實際著墨範圍（填色加描邊）。

欄位：`kind`、`name`、`xref`、`stream`、`chain`、`own`、`unit`、`at`、`in_text`、`draw_st`、`wrapped`、`sets_clip`、`groups`、`pts`、`mu_any`、`mu_rect`、`mu_ink`

### `class _Show`

一個文字繪製運算子：所屬文字物件的位置、第一個字的原點與文字方向。

欄位：`bt`、`origin`、`axis`、`chain`

### `class _Container`

走訪時開著的 `q`／`BDC`：畫了哪些東西、是否只有無害運算子。

欄位：`kind`、`place`、`draws`、`pure`

### `class _Cand`

可能蓋住文字的一個繪圖：它在 MuPDF 繪圖記錄中的位置（之前記錄的字才可能被蓋住）、種類（image、shape、line）、顏色，以及它畫到的範圍：填色的子路徑與填色規則、描邊的子路徑（是否封閉）、半線寬與線端。

欄位：`d`、`li`、`kind`、`colour`、`subs`、`even_odd`、`lines`、`half`、`cap`

### `class _Annot`

可能蓋住文字的一個註解：xref、子類型、正常外觀串流、/Rect（PDF 使用者空間）、把外觀對應到 /Rect 的矩陣，以及不能變成頁面一部分的原因。

欄位：`xref`、`subtype`、`ap`、`rect`、`matrix`、`reason`

### `_nums`

```python
def _nums(ops) -> list[float] | None
```

運算元轉成數字；有非數字則回 None。

### `_array`

```python
def _array(v: tuple) -> list[float] | None
```

`xref_get_key` 取得的陣列值轉成數字；不是數字陣列則回 None。

### `_number`

```python
def _number(v: tuple) -> float | None
```

`xref_get_key` 取得的數值；不是數字則回 None。

### `_matrix`

```python
def _matrix(doc, xref: int) -> pymupdf.Matrix
```

表單的 /Matrix（沒有或壞掉則為單位矩陣）。

呼叫：`_array`

### `_res`

```python
def _res(doc, xref: int, page: bool=False) -> tuple[int, str] | None
```

物件的 Resources 字典在哪裡：（xref, 鍵前綴）；頁面會沿頁面樹往上找，沒有則回 None。

### `_xobjects`

```python
def _xobjects(doc, owner: int, inherited: dict) -> dict[str, tuple[str, int]]
```

表單的 XObject 資源名稱 → （種類, xref）；沒有自己的資源就沿用上層。

呼叫：`_kind`

### `_kind`

```python
def _kind(doc, x: int) -> tuple[str, int]
```

XObject 的種類：form、image、imagemask 或 unknown。

### `_page_xobjects`

```python
def _page_xobjects(doc, page) -> dict[str, tuple[str, int]]
```

頁面自己的 XObject（含從頁面樹繼承的資源）。

呼叫：`_kind`

### `_gs_info`

```python
def _gs_info(doc, res, name: str) -> dict[str, str]
```

ExtGState 中與透明度有關的項目：BM、SMask、ca、CA（有的才列）。

### `_normal_blend`

```python
def _normal_blend(v: str) -> bool
```

混合模式（名稱或陣列的第一項）是否為 Normal 或 Compatible。

### `_apply_ext`

```python
def _apply_ext(ext: tuple, info: dict) -> tuple
```

把一個 ExtGState 的透明度項目套到目前的（混合模式正常、無軟遮罩、填色透明度、描邊透明度）。

呼叫：`_normal_blend`

### `class _Walker`

依繪製順序走訪頁面與其中的表單。

#### `_Walker.__init__`

```python
def __init__(self, doc, page)
```

把頁面的內容串流接起來走訪，記下頁面資源的位置。

呼叫：`_res`、`self._walk`、`_page_xobjects`、`GState`

#### `_Walker.gs_info`

```python
def gs_info(self, sid, name: str) -> dict[str, str]
```

某串流中一個 ExtGState 名稱的透明度項目（快取）。

呼叫：`_gs_info`

#### `_Walker._walk`

```python
def _walk(self, data: bytes, sid, xobjects: dict, st0: GState, chain: tuple, depth: int) -> None
```

走訪一個串流：追蹤 CTM、裁切、ExtGState（含透明度）、顏色、線條與文字狀態、標記與文字矩陣，記下每個繪圖（含單位）與每個文字運算子；遇到表單就進去。

呼叫：`tokenize`、`_Draw`、`_snap`、`_Container`、`_nums`、`_apply_ext`、`self.gs_info`、`_Mark`、`_Show`、`self._enter_form`

#### `_Walker._walk.here`

```python
def here(off: int) -> _Place
```

目前位置與狀態。

呼叫：`_Place`、`_snap`

#### `_Walker._walk.add`

```python
def add(d: _Draw) -> None
```

記下一個繪圖，並告知所有開著的容器。

#### `_Walker._walk.close`

```python
def close(kind: str, end: int) -> None
```

關閉 `Q`／`EMC`：只畫了一個東西的純容器成為它的單位；只有路徑的純 `q…Q` 記為路徑群組；巢狀錯亂則外層都不純。

#### `_Walker._enter_form`

```python
def _enter_form(self, x: int, index: int, st: GState, xobjects: dict, sid, chain: tuple, depth: int) -> None
```

進入表單：套上 /Matrix，把 /BBox 當作裁切，記下它的資源（沒有就用畫它的串流的），深度有上限。

呼叫：`_snap`、`_matrix`、`_array`、`_res`、`self._walk`、`_xobjects`

### `class Cover`

蓋住先畫的文字的一個繪圖：目標、種類（image、shape、line、annotation）、顏色、範圍、被蓋住的字，以及不能搬的原因和搬動時一併改變的事。

欄位：`target`、`kind`、`colour`、`area`、`text`、`char_rects`、`reason`、`notes`、`_seqnos`、`_hit`、`_plan`

### `class _Plan`

一次搬動：在哪個串流、清空哪段、插入哪裡與插入什麼、頁面改變的範圍；註解則另記註解與它在頁面資源中的名稱（不清空任何東西）。

欄位：`stream`、`blank`、`insert_at`、`insert`、`area`、`annot`

### `class MoveOutcome`

搬動結果：ok、conflict（目標不在或不再蓋住文字）或 unsupported，及改變的範圍。

欄位：`status`、`detail`、`area`

### `_chars`

```python
def _chars(page) -> list[tuple[int, str, pymupdf.Rect]]
```

頁面上看得見的字（略過不可見文字），附繪製序號與字框。

### `_drawings_may_cover`

```python
def _drawings_may_cover(page, chars) -> bool
```

只看 MuPDF 的繪圖記錄：有沒有文字被之後畫的影像或路徑（填色或描邊）蓋到。

### `may_cover`

```python
def may_cover(page) -> bool
```

只看 MuPDF 的記錄的快速判斷：有沒有文字被之後畫的影像、路徑或註解蓋到；False 表示 `find_covers` 什麼都找不到。

呼叫：`_chars`、`_drawings_may_cover`、`_annotations`

### `_annotations`

```python
def _annotations(doc, page, chars) -> list[_Annot]
```

頁面上會顯示、不透明且與文字重疊的註解（略過連結、表單欄位、彈出視窗、隱藏的、透明度低於 0.99 或混合模式不是 Normal 的），附上不能變成頁面一部分的原因。

呼叫：`_number`、`_normal_blend`、`_appearance`、`_array`、`_ap_matrix`、`_Annot`

### `_appearance`

```python
def _appearance(doc, x: int) -> int
```

註解目前狀態的正常外觀串流的 xref，沒有則回 0。

### `_ap_matrix`

```python
def _ap_matrix(doc, ap: int, rect: pymupdf.Rect) -> pymupdf.Matrix | None
```

把外觀的框（經 /Matrix 轉換後）對應到註解 /Rect 的矩陣（PDF 32000-1，12.5.5）。

呼叫：`_array`、`_matrix`

### `_subpaths`

```python
def _subpaths(drawing) -> list[tuple[list[pymupdf.Point], bool]]
```

`get_drawings` 路徑的子路徑轉成點列（曲線攤平），並標明是否封閉。

### `_shape`

```python
def _shape(drawing) -> list[list[pymupdf.Point]]
```

`get_drawings` 路徑的子路徑轉成點列（曲線攤平）。

呼叫：`_subpaths`

### `_inside`

```python
def _inside(pt: pymupdf.Point, subs, even_odd: bool) -> bool
```

點是否在形狀內（奇偶或非零規則）。

### `_on_line`

```python
def _on_line(pt: pymupdf.Point, lines, half: float, cap: int) -> bool
```

點是否落在描邊畫出的線帶內（依線寬、線端；接合處當作圓角，因此尖角不算、斜切角多算一點）。

### `_covered_share`

```python
def _covered_share(r: pymupdf.Rect, c: _Cand, clip: pymupdf.Rect) -> float
```

在字框內取 5×3 個點，算有幾成落在繪圖畫到的範圍內（填色內部或描邊線帶，且在裁切內）。

#### `_covered_share.painted`

```python
def painted(p)
```

一個點是否被填色或描邊畫到。

呼叫：`_inside`、`_on_line`

### `_clip_rect`

```python
def _clip_rect(st: GState) -> pymupdf.Rect
```

所有裁切的外框交集。

### `_poly`

```python
def _poly(pts, inv: pymupdf.Matrix) -> bytes
```

把使用者空間的裁切多邊形寫成新位置座標下的 `W n` 路徑。

### `_prefix`

```python
def _prefix(a: tuple, b: tuple) -> bool
```

a 是否為 b 的開頭。

### `_common`

```python
def _common(a: tuple, b: tuple) -> tuple
```

兩條表單鏈的共同開頭。

### `_same_box`

```python
def _same_box(a, b) -> bool
```

兩個框的每一邊相差都不超過 1 pt。

### `_solid`

```python
def _solid(drawing) -> bool
```

路徑是不是實線（沒有虛線）。

### `class _Analysis`

對一頁的一次分析：它的繪圖、各自蓋住的字，以及怎麼搬；附 `limit` 時是註解畫進去的暫存頁，只算之前記錄的字為頁面文字、之後的繪圖為註解，也不規劃搬動。

#### `_Analysis.__init__`

```python
def __init__(self, doc, pno: int, limit: int | None=None)
```

頁面有字時，先找繪圖（快速判斷可能時），再找蓋住文字的註解。

呼叫：`_chars`、`self._look`、`_drawings_may_cover`、`_annotations`、`_annot_covers`

#### `_Analysis._look`

```python
def _look(self, chars) -> None
```

走訪頁面，把影像與路徑和 MuPDF 的記錄配對，找出每個蓋住先畫文字（且之後沒有在同一處重畫）的繪圖，並規劃搬動。

呼叫：`_Walker`、`_Cand`、`self._match_paths`、`self._visible`、`_covered_share`、`self._fingerprint`、`Cover`、`self._plan`

#### `_Analysis._look.hidden`

```python
def hidden(sq, ch, r, li)
```

這個字在這個繪圖之後有沒有在同一處再畫一次。

#### `_Analysis._match_paths`

```python
def _match_paths(self, log, cands: list) -> None
```

把每條上色的路徑依序與 MuPDF 外框相同的路徑配對（MuPDF 把同一路徑的填色與緊接的描邊合為一筆 "fs"：填色記在 seqno，描邊在 seqno + 1），記下實際著墨範圍，並把不透明的填色（shape）或實線粗描邊（line）列為候選。

呼叫：`_same_box`、`_solid`、`_subpaths`、`_Cand`

#### `_Analysis._visible`

```python
def _visible(self, d: _Draw) -> pymupdf.Rect
```

繪圖能蓋住的範圍：外框與裁切的交集（MuPDF 頁面座標）。

呼叫：`_matrix`、`_clip_rect`

#### `_Analysis._user_box`

```python
def _user_box(self, d: _Draw) -> list[float]
```

繪圖在使用者空間的外框（目標指紋用）。

#### `_Analysis._fingerprint`

```python
def _fingerprint(self, d: _Draw, kind: str, seen: dict) -> dict
```

目標：所在串流、種類、自身位元組的 SHA-1、外框與同樣者中的序號。

呼叫：`self._user_box`

#### `_Analysis.find`

```python
def find(self, target: dict) -> Cover | None
```

目標所指的 cover。

呼叫：`match`

#### `_Analysis._plan`

```python
def _plan(self, cover: Cover, d: _Draw)
```

規劃把繪圖搬到它蓋住的字之前，或說明為何不行：找出共同串流與要搬的物件（表單、路徑群組），檢查文字物件內、裁切（新位置才有的矩形裁切不能切到繪圖）、透明度、轉換與其他頁共用的表單，組出插入內容（補上裁切、ExtGState、顏色、線條與文字狀態，新位置多設的改回預設）。

呼叫：`_common`、`_Place`、`_Draw`、`self._visible`、`_inside`、`_apply_ext`、`_poly`、`_Plan`

#### `_Analysis._plan.along`

```python
def along(s, o=o)
```

點沿著文字方向的距離與到基線的距離。

#### `_Analysis._by_annotation`

```python
def _by_annotation(self, annots: list[_Annot], base_len: int) -> list[tuple[_Annot, Cover, object]]
```

在註解畫進去的暫存頁上：把每個註解外觀裡蓋住文字的繪圖合成一個 Cover，並規劃把它畫在那段字之前（或說明原因）。

呼叫：`Cover`、`self._plan`

#### `_Analysis.apply`

```python
def apply(self, cover: Cover, keep, keep_key) -> pymupdf.Rect
```

執行規劃好的搬動：清空原處、插入複本，寫回串流（頁面串流合併到第一個）；註解則交給 `_flatten`。寫入前先呼叫 `keep`。

呼叫：`_flatten`

### `_xobject_name`

```python
def _xobject_name(doc, res, ap: int) -> str
```

外觀串流在頁面 XObject 資源中的名稱：空著的，或已經指向它的。

### `_add_xobject`

```python
def _add_xobject(doc, res, name: str, ap: int) -> None
```

把外觀串流以該名稱加入 XObject 資源（沒有 XObject 字典就建立一個）。

### `_annot_covers`

```python
def _annot_covers(doc, pno: int, annots: list[_Annot]) -> list[Cover]
```

在頁面的暫存副本裡（所有註解隱藏、與文字重疊的註解畫在內容之後）看每個註解蓋住了什麼，並把規劃換算回真正的頁面。

呼叫：`_res`、`_xobject_name`、`_appearance`、`_add_xobject`、`_Analysis`、`_Plan`

### `_flatten`

```python
def _flatten(doc, page, plan: _Plan, keep, keep_key) -> pymupdf.Rect
```

把註解畫進頁面、放在它蓋住的字之前，加入 XObject 資源，並設定註解的隱藏旗標（先以 `keep`／`keep_key` 告知）。

呼叫：`_add_xobject`、`_res`

### `match`

```python
def match(covers: list[Cover], target: dict) -> Cover | None
```

在 covers 中找目標所指的那個；不在或不再蓋住文字則回 None。

### `find_covers`

```python
def find_covers(doc, pno: int) -> list[Cover]
```

頁面上每個蓋住先畫文字的繪圖：影像、色塊、線條依繪製順序，接著是註解；各附 `target`，不能搬時附 `reason`。

呼叫：`_Analysis`

### `send_behind`

```python
def send_behind(doc, pno: int, target: dict, keep=lambda xref: None, keep_key=lambda xref, key: None) -> MoveOutcome
```

把 `target` 指的繪圖搬到它蓋住的字後面；寫入串流前呼叫 `keep(xref)`，改變物件的鍵前呼叫 `keep_key(xref, key)`。

呼叫：`_Analysis`、`MoveOutcome`

## core/src/reglyph_core/document/raster.py

存取以像素承載文字的影像：影像文件（整頁就是影像）、掃描 PDF 頁（覆蓋大半頁面的影像物件），以及原生 PDF 頁上的一張圖片（例如 Chrome 列印網頁時的 logo，由 `find_picture` 依點選的那一行找出）。在影像原解析度上編輯；PDF 保留原影像物件位元組以便完全還原。

原始碼：[core/src/reglyph_core/document/raster.py](../../core/src/reglyph_core/document/raster.py)

### `class RasterError(Exception)`

影像處理錯誤；訊息說明原因（例如圖片為何不能就地修改）。

### `class Picture`

原生頁上的圖片寫回時，除了像素之外還需要的資料：依影像自己的色彩空間解碼的原始樣本（沒改到的像素逐一照原樣寫回，不論色彩空間），以及它的軟遮罩。透明圖片另存合成前的顏色與頁面上它底下的內容。

欄位：`native`、`bpc`、`colorspace`、`alpha`、`colour`、`under`、`smask_xref`、`smask_bpc`、`smask_object`、`smask_stream`

### `class PageImage`

頁面影像：目前與原始像素、座標矩陣、PDF 影像物件資訊；原生頁上的圖片另有 `picture`。

欄位：`pixels`、`original`、`gray`、`to_page`、`xref`、`jpeg`、`orig_object`、`orig_stream`、`picture`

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
def load(doc: pymupdf.Document, pno: int, source_path: str | None=None, xref: int=0) -> PageImage
```

載入頁面影像；PDF 頁需有覆蓋過半頁面的影像。給 `xref` 時載入原生頁上的那張圖片（`load_picture`）。

呼叫：`load_picture`、`_to_bgr`、`PageImage`、`RasterError`

### `_put_stored`

```python
def _put_stored(doc: pymupdf.Document, xref: int, obj: str, stream: bytes) -> None
```

照原樣（編碼後的位元組）放回物件與串流。MuPDF 收到不壓縮的串流時會刪掉 /Filter 與 /DecodeParms，所以之後再補回。

### `write_back`

```python
def write_back(doc: pymupdf.Document, pno: int, im: PageImage) -> None
```

把編輯後像素寫回同一個影像物件（掃描頁：JPEG 仍用 JPEG，其他無損）；原生頁上的圖片交給 `_write_picture`。

呼叫：`_write_picture`、`RasterError`、`_put_stored`

### `restore`

```python
def restore(doc: pymupdf.Document, pno: int, im: PageImage) -> None
```

逐位元組還原原始影像物件（圖片的軟遮罩也一併還原）。

呼叫：`_put_stored`

### `_key`

```python
def _key(doc: pymupdf.Document, xref: int, key: str) -> tuple[str, str]
```

讀物件字典的一個鍵。

### `_colorspace_text`

```python
def _colorspace_text(doc: pymupdf.Document, xref: int) -> str
```

/ColorSpace 的內容；指向陣列的參照追一層，足以看出調色盤、特別色或 Lab。

呼叫：`_key`

### `picture_problem`

```python
def picture_problem(doc: pymupdf.Document, xref: int) -> str
```

這個影像物件為何不能修改後照原樣寫回，可以則回空字串：模板遮罩（ImageMask）、色鍵或模板 /Mask、JPEG 2000 內含透明度、特別色（Separation／DeviceN）、Lab、Pattern、每色 16 位元、預乘透明度（/Matte）、軟遮罩尺寸與圖片不同。

呼叫：`_key`、`_colorspace_text`

### `find_picture`

```python
def find_picture(doc: pymupdf.Document, pno: int, pts, page_cache: dict | None=None) -> int
```

原生頁上那一行（MuPDF 頁面座標的四角）底下圖片的影像物件。沒有圖片、或不能安全就地修改時丟 `RasterError` 說明原因：行內影像、同頁畫了不只一次、其他頁也用到（同一個物件，改了會一起變）、旋轉／鏡像／歪斜、那一行超出圖片邊緣，或 `picture_problem` 的原因。`page_cache` 記下每個影像物件由哪些頁面畫出。

呼叫：`RasterError`、`picture_pages`、`picture_problem`

### `picture_pages`

```python
def picture_pages(doc: pymupdf.Document, xref: int, cache: dict | None=None) -> list[int]
```

畫出某個影像物件的頁面：先看資源（便宜），再以實際畫出的內容確認。

### `_background`

```python
def _background(doc: pymupdf.Document, pno: int, xref: int, to_pixel: pymupdf.Matrix, w: int, h: int) -> np.ndarray
```

透明圖片底下的頁面內容，與圖片像素對齊（BGR）：在單頁副本中把圖片設為全透明後渲染。副本裡的圖片以儲存的位元組找出、不先畫頁面：否則 MuPDF 會留著解碼過的圖片（含遮罩），改了遮罩後仍畫舊的。

呼叫：`RasterError`

### `_samples`

```python
def _samples(pix: pymupdf.Pixmap) -> np.ndarray
```

pixmap 的樣本（去掉 alpha），形狀 (h, w, n)。

### `load_picture`

```python
def load_picture(doc: pymupdf.Document, pno: int, xref: int) -> PageImage
```

以原解析度載入原生頁上的一張圖片。CMYK 轉 RGB 供編輯，原始樣本留在 `Picture.native`；調色盤（或沒有 /ColorSpace 的 JPEG 2000）改以它代表的顏色、每色 8 位元寫回。透明圖片依頁面上看到的樣子編輯：疊在它底下的內容上（`_background`）。

呼叫：`picture_problem`、`RasterError`、`_samples`、`_colorspace_text`、`_key`、`Picture`、`_background`、`PageImage`

### `_to_native`

```python
def _to_native(bgr: np.ndarray, n: int) -> np.ndarray
```

BGR 像素 (k, 3) 轉成影像自己的色彩空間 (k, n)：灰階、RGB 或 CMYK。

### `_pack`

```python
def _pack(samples: np.ndarray, bpc: int) -> bytes
```

把 0–255 的樣本 (h, w, n) 依 `bpc` 位元逐列打包。

### `_rewrite`

```python
def _rewrite(doc: pymupdf.Document, xref: int, original: str, data: bytes, colorspace: str | None=None, bpc: int | None=None) -> None
```

以 Flate 壓縮寫入影像物件的新樣本：保留原字典（色彩空間、位元數、軟遮罩等），只去掉描述舊編碼的鍵（/Filter、/DecodeParms、/Decode）。

### `_write_picture`

```python
def _write_picture(doc: pymupdf.Document, im: PageImage) -> None
```

把修改後的圖片存回它自己的影像物件：改到的像素轉成圖片的色彩空間與位元數，其他樣本完全照舊；什麼都沒改（編輯關閉）時放回原物件。透明圖片：結果若是圖片本身顏色的某個不透明度（舊字抹成底下的內容、新筆畫是 logo 的顏色），只改軟遮罩，圖片在那裡仍透明，縮小顯示時（MuPDF 分開縮放顏色與遮罩）也不會出現抹掉的字的輪廓；其他改到的像素變成不透明。JPEG 也無損寫回，讓另存後的檢查看到沒改的像素完全相同。

呼叫：`_put_stored`、`_to_native`、`_rewrite`、`_pack`

## core/src/reglyph_core/document/pdf/outline_text.py

編輯「用圖形畫的文字」（轉成外框、沒有字型與字元的文字）。找出一行的圖形、與 OCR 讀出的字配對，再改寫路徑。

- `read_paints`：頁面內容串流畫出的每個路徑。
- `find_line`：一行的圖形，每個字一組；無法配對時丟出 `OutlineError`。
- `fit_face`：外框尺寸最接近的字型，以及字級、字寬、基線與字距。
- `edit_line`：改成新文字所需的修改；空間不足時回報 `overflow`。
- `write`：套用修改，得到新的內容串流。

原始碼：[core/src/reglyph_core/document/pdf/outline_text.py](../../core/src/reglyph_core/document/pdf/outline_text.py)
