# 編輯工作階段

[← 回索引](README.md)｜[導讀](guide.md) | [English](en/session.md)

- [`core/src/reglyph_core/session/__init__.py`](#coresrcreglyph_coresession__init__py)
- [`core/src/reglyph_core/session/edit_session.py`](#coresrcreglyph_coresessionedit_sessionpy)
- [`core/src/reglyph_core/session/verify.py`](#coresrcreglyph_coresessionverifypy)
- [`core/src/reglyph_core/session/xmp.py`](#coresrcreglyph_coresessionxmppy)

## core/src/reglyph_core/session/__init__.py

空的套件標記。

原始碼：[core/src/reglyph_core/session/__init__.py](../../core/src/reglyph_core/session/__init__.py)

## core/src/reglyph_core/session/edit_session.py

`EditSession` 是介面做編輯的唯一入口。狀態是「原始文件＋有序的編輯紀錄」：任何變動都先把受影響頁面還原成原始內容，再依序重放已啟用的編輯，所以結果與操作路徑無關。原始檔永不寫入；渲染行程讀工作副本，頁面版本號告訴介面哪些圖磚要重抓。

原始碼：[core/src/reglyph_core/session/edit_session.py](../../core/src/reglyph_core/session/edit_session.py)

### `class SessionError(Exception)`

工作階段錯誤，帶錯誤代碼。

#### `SessionError.__init__`

```python
def __init__(self, code: str, message: str)
```

記下代碼與訊息。

### `class EditRecord`

一筆編輯紀錄（PDF 文字或影像兩種引擎），可存進專案檔。

欄位：`id`、`timestamp`、`page`、`op`、`start`、`end`、`old_text`、`new_text`、`layout`、`allow_overflow`、`enabled`、`kind`、`engine`、`raster`、`preferred_font`、`target`

影像編輯（engine `raster`）的 `raster` 可帶 `text_layer`（`op`、`start`、`end`、`old`、`new`）：同時對頁面隱形文字層做的修改，重放時與文字修改依紀錄順序一起套用。

移到文字後面的編輯（engine `send_behind`）：`kind` 是 `image` 或 `shape`，`target` 指出要搬的繪圖（及顯示用的填色），`old_text` 與 `new_text` 都是被蓋住的字。

#### `EditRecord.anchor`

```python
def anchor(self) -> Anchor
```

回傳在內容串流中定位原文字用的 `Anchor`。

呼叫：`editor.Anchor`

### `class Selection`

使用者選到的一段文字及其屬性。

欄位：`page`、`op`、`start`、`end`、`text`、`kind`、`rect`、`font`、`font_size`、`embedded`、`editable`、`reason`、`default_layout`

### `class _Cmd`

復原／重做用的指令（新增、取代、開關、批次）。

欄位：`kind`、`before`、`after`、`batch`

### `class Match`

搜尋結果與上下文。

欄位：`selection`、`context`

### `class ApplyReport`

重放後各編輯狀態與頁面新版本。

欄位：`statuses`、`page_revs`

### `_plain`

```python
def _plain(v)
```

把 NumPy 純量與 tuple 轉成可存 JSON 的一般值。

### `_now`

```python
def _now() -> str
```

目前 UTC 時間字串。

### `_sha256`

```python
def _sha256(path: Path) -> str
```

分段計算檔案 SHA-256。

### `_raster_step`

```python
def _raster_step(raster: dict, old_text: str, new_text: str, layout: str) -> str
```

把一筆影像編輯序列化成快取鍵材料；`text_layer` 不改像素，不列入。

### `_xref`

```python
def _xref(rec: EditRecord) -> int
```

影像編輯改的是哪張原生頁上的圖片（影像物件），掃描頁或影像文件的影像為 0。

### `_chain_seed`

```python
def _chain_seed(source_sha256: str, pno: int, xref: int=0) -> str
```

影像編輯快取鏈的起點：原檔、頁與圖片。

### `_changed_words`

```python
def _changed_words(old: str, new: str) -> tuple[int, int, int] | None
```

一行的兩個版本不同之處，擴大到整個詞（連續的非空白字元）：回傳（起點、在 `old` 的終點、在 `new` 的終點），相同時回傳 None。

### `class RasterCache`

影像編輯鏈中各狀態頁面影像的 LRU 快取，有記憶體上限（預設 512 MB）。

#### `RasterCache.__init__`

```python
def __init__(self, budget_bytes: int=512 << 20)
```

設定上限。

#### `RasterCache.get`

```python
def get(self, key: str)
```

取快取並標為最近使用。

#### `RasterCache.put`

```python
def put(self, key: str, pixels, status: str) -> None
```

存入唯讀陣列，超出上限時淘汰最久未用者（共用陣列只計一次）。

#### `RasterCache.clear`

```python
def clear(self) -> None
```

清空。

### `class EditSession`

一份文件的編輯工作階段。

#### `EditSession.__init__`

```python
def __init__(self, source: Path, work_dir: Path, source_sha256: str | None=None, font_index=None, recovery_path: Path | None=None)
```

開啟文件、建立 `PdfEditor` 與各種快取、設定工作目錄與復原檔。

呼叫：`_sha256`、`RasterCache`、`editor.PdfEditor`、`self._fallbacks`

#### `EditSession._fallbacks`

```python
def _fallbacks(self, doc)
```

有字型索引時建立缺字替代字型提供者。

呼叫：`embed.FallbackFonts`

#### `EditSession.is_signed`

```python
def is_signed(self) -> bool
```

PDF 是否含數位簽章。

#### `EditSession._open`

```python
def _open(self)
```

context manager：持有文件鎖，文件已關閉時拒絕。

呼叫：`SessionError`

#### `EditSession.close`

```python
def close(self) -> None
```

等進行中的工作完成後關閉文件並刪工作檔。

呼叫：`self._prefix`

#### `EditSession.page_image`

```python
def page_image(self, pno: int, doc=None, cache=None, xref: int=0)
```

載入並快取某頁的底層影像（掃描檔或圖片）；給 `xref` 時是原生頁上的那張圖片（快取鍵為 `(頁, xref)`）。

呼叫：`raster.load`、`SessionError`

#### `EditSession.picture_at`

```python
def picture_at(self, pno: int, quad_user) -> int
```

原生頁上一行（使用者座標四角）底下圖片的影像物件，並確認可以就地修改：交給 `raster.find_picture`，另外拒絕頁面自己畫在圖片上的文字（那不是圖片的像素）；不行時丟 `SessionError` 說明原因。持文件鎖載入圖片。

呼叫：`self._open`、`self._to_mu`、`raster.find_picture`、`SessionError`、`self.page_image`

#### `EditSession.user_to_px`

```python
def user_to_px(self, pno: int, pts, xref: int=0)
```

PDF 使用者座標轉頁面影像（或圖片 `xref`）的像素。

呼叫：`self.page_image`

#### `EditSession.px_rect_to_user`

```python
def px_rect_to_user(self, pno: int, bbox, xref: int=0) -> tuple[float, float, float, float]
```

影像（或圖片 `xref`）的像素矩形轉使用者座標。

呼叫：`self.page_image`

#### `EditSession.raster_geometry`

```python
def raster_geometry(self, pno: int, quad_user, chars_user, xref: int=0) -> dict
```

把 OCR 行與字框轉成影像像素幾何（存入編輯紀錄的格式）；原生頁上的圖片另記影像物件 `xref`。

呼叫：`self.user_to_px`

#### `EditSession._raster_apply`

```python
def _raster_apply(self, im, rec_raster: dict, old_text: str, new_text: str, layout: str, allow_overflow: bool, dry_run: bool=False)
```

由紀錄重建幾何與參數，呼叫 `render.raster_edit.apply`。

呼叫：`raster_edit.LineGeometry`、`raster_edit.apply`、`raster_edit.params_from_dict`

#### `EditSession.raster_preview`

```python
def raster_preview(self, pno: int, rec_raster: dict, old_text: str, new_text: str, layout: str, allow_overflow: bool, out_dir: Path, cancelled=None, draft: bool=False) -> dict
```

產生影像編輯預覽圖；完整品質且未溢出時順便快取，供提交重用。

呼叫：`_plain`、`self._open`、`interrupt.scope`、`self.page_image`、`self._raster_apply`、`self._next_key`、`self.px_rect_to_user`

#### `EditSession.raster_commit`

```python
def raster_commit(self, pno: int, rec_raster: dict, old_text: str, new_text: str, layout: str, allow_overflow: bool) -> tuple[dict, ApplyReport]
```

檢查（或重用預覽結果）後新增影像編輯紀錄並重放。頁上有隱形文字層時，同一筆紀錄也帶上 `_text_layer_edit` 算出的文字層修改，結果的 `detail` 說明文字層沒能跟上的原因（通常是空的）。

呼叫：`_plain`、`self._open`、`self.page_image`、`self._next_key`、`self._raster_apply`、`self._text_layer_edit`、`ApplyReport`、`EditRecord`、`_now`、`_Cmd`、`self._do`、`self._replay`

#### `EditSession._text_layer_edit`

```python
def _text_layer_edit(self, pno: int, im, rec_raster: dict, old_text: str, new_text: str) -> tuple[dict | None, str]
```

影像編輯對頁面隱形文字層（可搜尋掃描頁的 OCR 文字）的對應修改，讓搜尋與複製找到影像現在顯示的內容。用 `_changed_words` 取出這一行改動的整個詞，在壓在這一行上的隱形文字裡找，取位置最接近的一處，先 dry-run。找不到時（OCR 常省略文字層有的空格，例如讀成「NT$21,950元」而文字層是「NT$ 21,950 元」），改用 `_spaceless_layer_edit` 忽略空格再找一次，只換掉不同的字，文字層保留自己的空格。回傳（錨點與新文字，或 None；文字層沒能跟上時的說明）。這一行上沒有文字層時不做任何事也不說明；有文字層，但讀法不同或把這些詞拆開，或放不進新字時，回傳說明。

呼叫：`_changed_words`、`editor.Anchor`、`editor.Layout`、`self._spaceless_layer_edit`

#### `EditSession._spaceless_layer_edit`

```python
def _spaceless_layer_edit(m, line, want_x: float, old_seg: str, new_seg: str) -> tuple[int, int, int, str] | None
```

（靜態方法）兩邊都忽略空格，在壓在 `line` 上的一個運算子的隱形文字裡找 `old_seg`，回傳（運算子、起點、終點、新文字），只涵蓋不同的字，所以文字層保留自己的空格（「NT$ 21,950 元」變成「NT$ 22,950 元」，不會變成「NT$22,950元」）。只有增加或只有刪除字時，連同旁邊一個字一起換，兩邊都不會是空的。取最接近 `want_x` 的一處；找不到或只改了空格時回傳 None。

#### `EditSession._next_key`

```python
def _next_key(self, pno: int, rec_raster: dict, old_text: str, new_text: str, layout: str) -> str
```

計算「目前啟用的影像編輯再加這一筆」的快取鍵。

呼叫：`_xref`、`self._chain`、`_chain_seed`、`_raster_step`、`_plain`

#### `EditSession._prefix`

```python
def _prefix(self) -> str
```

本工作階段工作檔檔名前綴。

#### `EditSession._to_mu`

```python
def _to_mu(self, pno: int, x: float, y: float) -> tuple[float, float]
```

使用者座標點轉 MuPDF 座標。

#### `EditSession._rect_to_user`

```python
def _rect_to_user(self, pno: int, r) -> tuple[float, float, float, float]
```

MuPDF 矩形轉使用者座標。

#### `EditSession.page_is_scan`

```python
def page_is_scan(self, pno: int) -> bool
```

這一頁是否為掃描影像、頁上的文字（若有）都沒有畫出來（`opener.page_is_scan`）；以原始檔判斷並逐頁快取，編輯不會改變一頁的種類。圖片文件一律是。

呼叫：`opener.page_is_scan`

#### `EditSession._hidden_reason`

```python
def _hidden_reason(self, pno: int, op: int, start: int, end: int) -> str
```

某運算子 [start, end) 的字形為什麼不當文字改；可以改時回傳空字串。其中有隱形字形（描繪模式 3）且壓在影像上時，就是可搜尋掃描頁的 OCR 文字層：只改它會讓搜尋與複製跟頁面顯示的不一致。整頁是掃描時回傳 `HIDDEN_ON_SCAN`（請改影像），頁上還有畫出來的文字時回傳 `HIDDEN_ON_MIXED`（ReGlyph 只在整頁是一張掃描影像時改影像）。底下沒有影像的隱形文字照常可改。

呼叫：`self.page_is_scan`

#### `EditSession._refuse_hidden`

```python
def _refuse_hidden(self, sel: Selection) -> dict | None
```

選取是壓在影像上的隱形文字時，回傳 `unsupported` 結果與原因（格式同 `_outcome_dict`）；否則回傳 None。`preview`、`commit`、`replace_all` 都先用它檢查。

呼叫：`self._hidden_reason`

#### `EditSession.select`

```python
def select(self, pno: int, x: float, y: float, mode: str='word') -> Selection | None
```

依座標選字／詞／行；頁面不可編輯時回傳唯讀選取與原因；數字整段選取時預設靠右或小數點對齊。點到可搜尋掃描頁的隱形文字時回傳 None，介面改從影像讀這一行（`ocr.at`）走影像編輯；頁上還有畫出來的文字時，回傳唯讀選取與 `_hidden_reason` 的原因。

呼叫：`self._open`、`SessionError`、`self._to_mu`、`self._raw_hit`、`Selection`、`self._rect_to_user`、`self._expand`

#### `EditSession._raw_hit`

```python
def _raw_hit(self, pno, xm, ym)
```

不可編輯頁面上直接從 texttrace 找點到的字。

#### `EditSession._expand`

```python
def _expand(text: str, i: int, mode: str) -> tuple[int, int, str]
```

由點到的字元向外擴成詞、數字、中文連段或整行。

呼叫：`numbers.parse_format`、`numbers.find_number`、`cls`

#### `EditSession._expand.cls`

```python
def cls(c: str) -> str
```

字元分類（空白、漢字、英數詞、標點）。

#### `EditSession._prepare`

```python
def _prepare(self, sel: Selection, new_text: str) -> tuple[str, str]
```

數字模式下依原格式重排使用者輸入。

呼叫：`numbers.reformat`

#### `EditSession.preview`

```python
def preview(self, sel: Selection, new_text: str, layout: str | None, scale: float, out_dir: Path, allow_overflow: bool=False, preferred_font: str | None=None) -> dict
```

暫時套用編輯、渲染該區域成 PNG，再還原內容串流。壓在影像上的隱形文字不預覽（`_refuse_hidden`）。

呼叫：`self._prepare`、`editor.Layout`、`self._open`、`editor.Anchor`、`self._outcome_dict`、`self._user_rect_to_mu`、`self._rect_to_user`

#### `EditSession._user_rect_to_mu`

```python
def _user_rect_to_mu(self, pno, rect)
```

使用者座標矩形轉 MuPDF 矩形。

#### `EditSession._outcome_dict`

```python
def _outcome_dict(o: EditOutcome, text: str) -> dict
```

把 `EditOutcome` 轉成回應字典。

#### `EditSession.commit`

```python
def commit(self, sel: Selection, new_text: str, layout: str | None=None, allow_overflow: bool=False, preferred_font: str | None=None) -> tuple[dict, ApplyReport]
```

先拒絕壓在影像上的隱形文字（`_refuse_hidden`），再 dry-run；若是修改先前編輯產生的文字就改寫該筆，否則新增，然後重放。

呼叫：`self._prepare`、`editor.Layout`、`self._open`、`editor.Anchor`、`self._outcome_dict`、`ApplyReport`、`_now`、`_Cmd`、`EditRecord`、`self._do`、`self._replay`

#### `EditSession._do`

```python
def _do(self, cmd: _Cmd) -> None
```

把指令套到紀錄清單。

#### `EditSession._undo_cmd`

```python
def _undo_cmd(self, cmd: _Cmd) -> None
```

反向套用指令。

#### `EditSession.undo`

```python
def undo(self) -> ApplyReport
```

復原一步並重放。

呼叫：`self._open`、`ApplyReport`、`self._undo_cmd`、`self._replay`、`self._cmd_pages`

#### `EditSession.redo`

```python
def redo(self) -> ApplyReport
```

重做一步並重放。

呼叫：`self._open`、`ApplyReport`、`self._do`、`self._replay`、`self._cmd_pages`

#### `EditSession._cmd_pages`

```python
def _cmd_pages(cmd: _Cmd) -> set[int]
```

指令影響的頁。

#### `EditSession.find`

```python
def find(self, query: str, case_sensitive: bool=False, pages: list[int] | None=None, limit: int=2000, cancelled=None, regex: bool=False, replacement: str | None=None) -> tuple[list[Match], bool]
```

逐頁搜尋原生文字（正規化比對，限單一文字運算子內），最多 2000 筆、可取消。`regex` 時查詢字串是規則運算式（略過長度為零的符合），在影像文件回傳無結果之前就先檢查，並在有時間限制的子行程中執行（`regex_worker.search`）；`replacement` 範本逐處展開到 `Match.replacement`。樣式或範本無效、或執行太久時丟出 `invalid_params`。壓在影像上的隱形文字照樣找得到，但選取標為不可編輯並附原因（`_hidden_reason`）。

呼叫：`normalize.for_matching`、`pattern.compile_pattern`、`pattern.check_template`、`SessionError`、`self._open`、`regex_worker.search`、`pattern.expand_spans`、`Selection`、`self._rect_to_user`、`Match`

#### `EditSession.replace_all`

```python
def replace_all(self, selections: list[Selection], new_text: str, layout: str | None=None, allow_overflow: bool=False, dry_run: bool=False, preferred_font: str | None=None, texts: list[str] | None=None) -> tuple[list[dict], ApplyReport]
```

批次取代：先逐筆 dry-run（壓在影像上的隱形文字回 `unsupported` 與原因）；實際套用時通過的併成一個復原步驟。`texts` 讓每處選取各有自己的新文字（規則運算式的取代）。

呼叫：`self._open`、`editor.Layout`、`editor.Anchor`、`self._outcome_dict`、`ApplyReport`、`EditRecord`、`_now`、`_Cmd`、`self._do`、`self._replay`

#### `EditSession._covers`

```python
def _covers(self, pno: int) -> list
```

頁面上蓋住文字的繪圖（zorder covers），依頁面版本快取。

呼叫：`zorder.find_covers`

#### `EditSession._cover_dict`

```python
def _cover_dict(self, pno: int, c) -> dict
```

一個 cover 轉成 RPC 用的內容（目標序列化成字串、範圍轉成使用者空間）。

呼叫：`self._rect_to_user`

#### `EditSession._target`

```python
def _target(target) -> dict
```

讀回目標（字串或 dict）；不是 `covers_at` 給的就拒絕。

呼叫：`SessionError`

#### `EditSession.covers_on`

```python
def covers_on(self, pno: int) -> list[dict]
```

頁面上每個蓋住文字的繪圖（影像、色塊、線條依繪製順序，接著是註解），格式同 `covers_at`。

呼叫：`self._open`、`SessionError`、`self._cover_dict`、`self._covers`

#### `EditSession.covers_at`

```python
def covers_at(self, pno: int, x: float, y: float) -> list[dict]
```

使用者空間 (x, y) 下的文字被哪些繪圖蓋住（之後畫的影像、不透明色塊或線條，或註解），附 `send_behind` 需要的目標與不能搬的原因。

呼叫：`self._open`、`SessionError`、`self._to_mu`、`self._covers`、`self._cover_dict`

#### `EditSession.send_behind_preview`

```python
def send_behind_preview(self, pno: int, target, scale: float, out_dir: Path) -> dict
```

渲染移到文字後面會改變的區域，不保留這次修改（改過的串流與鍵都還原）。

呼叫：`self._target`、`self._open`、`zorder.send_behind`、`self.editor.invalidate`、`self._rect_to_user`

#### `EditSession.send_behind`

```python
def send_behind(self, pno: int, target) -> tuple[dict, ApplyReport]
```

把蓋住文字的繪圖移到那段文字後面，作為一筆獨立的編輯（可復原、可關閉）。

呼叫：`self._target`、`self._open`、`zorder.match`、`self._covers`、`EditRecord`、`_Cmd`、`self._do`、`self._replay`

#### `EditSession.set_enabled`

```python
def set_enabled(self, edit_id: str, enabled: bool) -> ApplyReport
```

開關單筆編輯。

呼叫：`self._open`、`SessionError`、`ApplyReport`、`_Cmd`、`self._do`、`self._replay`

#### `EditSession.history`

```python
def history(self) -> dict
```

回傳紀錄、狀態與可否復原／重做。

#### `EditSession._apply_records`

```python
def _apply_records(self, editor: PdfEditor, pages: set[int], images: dict | None=None) -> dict[str, str]
```

還原指定頁面後依序套用影像與文字編輯：頁上每張有影像編輯（或已載入）的影像各自還原、重放（掃描頁影像為 0，原生頁上的圖片以 `xref` 區分），圖片無法再就地修改時（例如專案開在別的檔案上）它的編輯記為 `conflict`；影像編輯帶的 `text_layer` 依紀錄順序套用在隱形文字層，結果記在 `self.layer_statuses`；文字編輯後寫回影像，最後套用移到文字後面的編輯，回各筆狀態。用工作階段自己的編輯器時，記下每筆 PDF 文字修改改變的區域（`self.areas`，MuPDF 頁面座標），供檢查另存的檔案。

呼叫：`_xref`、`self.page_image`、`raster.restore`、`self._replay_raster`、`editor.Layout`、`raster.write_back`、`self._apply_send_behind`

#### `EditSession._apply_send_behind`

```python
def _apply_send_behind(self, editor: PdfEditor, pno: int) -> dict[str, str]
```

依序搬動頁面上移到文字後面的編輯，在文字編輯之後（搬動不新增文字運算子，文字錨點不受影響）；記下各筆改變的區域。

呼叫：`zorder.send_behind`、`editor.keep_stream`、`editor.keep_key`、`editor.invalidate`

#### `EditSession._chain`

```python
def _chain(self, pno: int, recs, xref: int=0) -> list[str]
```

每筆影像編輯後頁面影像（或圖片 `xref`）狀態的內容雜湊鍵。

呼叫：`_chain_seed`、`_raster_step`

#### `EditSession._replay_raster`

```python
def _replay_raster(self, pno: int, im, recs, xref: int=0) -> dict[str, str]
```

從已快取的最長前綴開始重放頁上一張影像的影像編輯。

呼叫：`self._chain`、`self._raster_apply`

#### `EditSession._replay`

```python
def _replay(self, pages: set[int]) -> ApplyReport
```

重放、增加頁面版本、寫工作副本、自動存復原檔。

呼叫：`self._apply_records`、`self._write_working_copy`、`self._autosave`、`ApplyReport`

#### `EditSession._autosave`

```python
def _autosave(self) -> None
```

有紀錄就存復原專案，沒有就刪除；失敗只記錄不阻擋編輯。

呼叫：`self.save_project`

#### `EditSession.discard_recovery`

```python
def discard_recovery(self) -> None
```

刪除復原檔。

#### `EditSession._write_working_copy`

```python
def _write_working_copy(self) -> None
```

寫出給渲染行程讀的工作副本，保留目前與前一份。

呼叫：`self._prefix`、`self._image_pixmap`

#### `EditSession._image_pixmap`

```python
def _image_pixmap(self) -> pymupdf.Pixmap
```

影像文件編輯後的 pixmap，保留原 dpi。

呼叫：`self.page_image`

#### `EditSession.save_as`

```python
def save_as(self, out: Path, xmp: bool=True, text_lines: list | None=None) -> dict
```

另存新檔：拒絕覆寫原檔（有密碼時也拒絕使用者的檔案 `shown`）；有密碼時以同一個密碼加密（`_encryption`，見[有密碼的 PDF](../pdf-password.md)）；簽章 PDF 用增量更新保留原簽章版本，其他寫副本後整理壓縮；可寫 XMP 紀錄。記下這份副本應有的樣子（`_verify_plan`）供 `verify_saved` 使用。

呼叫：`SessionError`、`self._save_image_as`、`self._open`、`self.is_signed`、`editor.PdfEditor`、`self._fallbacks`、`self._apply_records`、`xmp.add_edit_record`、`_now`、`self._verify_plan`、`self.discard_recovery`

#### `EditSession._verify_plan`

```python
def _verify_plan(self) -> tuple[list, list, int]
```

現在寫出的副本應有的樣子（呼叫時須持有文件鎖）：各個已套用修改的區域（PDF 文字修改記下的區域，或影像那一行的四邊形）、PDF 文字修改與影像編輯對隱形文字層的修改的文字檢查，以及已套用的修改數。

呼叫：`verify.Band`、`verify.TextCheck`、`self.page_image`

#### `EditSession.verify_saved`

```python
def verify_saved(self, saved: Path, cancelled=None) -> dict
```

比對 `save_as` 寫出的檔案與原檔，依據的是寫出那份副本時記下的計畫（之後再修改或復原不影響檢查；其他檔案用目前的計畫）；回傳的矩形為使用者空間座標。只有讀取計畫與轉換結果時持有文件鎖，渲染兩個檔案期間文件仍可使用。結果另有 `unchecked` 與據以檢查的修改數 `edits`。

呼叫：`self._open`、`self._verify_plan`、`verify.compare`、`self._rect_to_user`

#### `EditSession._save_image_as`

```python
def _save_image_as(self, out: Path, tmp: Path, enabled, xmp: bool, t0: float) -> dict
```

影像文件存成 PNG／JPEG／TIFF／WebP／BMP 或 PDF。

呼叫：`self._open`、`self._image_pixmap`、`self.page_image`、`SessionError`、`xmp.add_edit_record`、`_now`、`self._verify_plan`、`self.discard_recovery`

#### `EditSession.save_project`

```python
def save_project(self, path: Path) -> str
```

把原檔路徑、雜湊與編輯紀錄寫成 `.reglyph`（zip）。原檔以相對於專案檔的路徑記錄（`project_source_ref`），分享的專案不透露製作者電腦的資料夾，專案連同原檔一起搬移後仍可開啟。

呼叫：`project_source_ref`、`_now`

#### `EditSession.project_source`

```python
def project_source(project: Path, manifest: dict) -> Path
```

專案所指的原檔：`source_path` 接在專案檔的資料夾之後（0.1.6 之前存的專案是絕對路徑，接上後不變）。

#### `EditSession.read_project`

```python
def read_project(path: Path) -> tuple[dict, list[EditRecord]]
```

讀取並驗證專案檔。

呼叫：`SessionError`、`EditRecord`

#### `EditSession.load_records`

```python
def load_records(self, records: list[EditRecord], acknowledged: bool=False) -> ApplyReport
```

以專案紀錄取代目前狀態並重放。

呼叫：`self._open`、`self._replay`、`ApplyReport`

## core/src/reglyph_core/session/verify.py

比對另存的檔案與原檔：以彩色渲染兩個檔案的每一頁，回報已套用修改所改變的區域以外的改變（容許些許反鋸齒）；PDF 文字的修改則檢查舊文字可擷取的次數變少、新文字可擷取的次數符合寫入的數量，空白寬鬆比對。MuPDF 開不了的副本（WebP）改用 OpenCV 讀取；兩者都讀不了才回報為未檢查。

原始碼：[core/src/reglyph_core/session/verify.py](../../core/src/reglyph_core/session/verify.py)

### `class Band`

一處修改改變的區域（未旋轉 MuPDF 頁面座標的 x0、y0、x1、y1）。

#### `Band.padded`

```python
def padded(self) -> pymupdf.Rect
```

留出反鋸齒與字形略超出字框空間的區域：上下各四分之一行高、左右各半個行高，至少 2 pt。

### `class TextCheck`

一處要檢查的 PDF 文字修改：頁碼、舊文字與新文字。

### `class Report`

結果：頁數、有改變的頁、修改以外的改變、文字問題、沒有比對像素的原因（`mismatch`）、什麼都沒比對的原因（`unchecked`：有檔案讀不回來）、是否取消；沒有可回報的事時 `ok`。

### `_render`

```python
def _render(page: pymupdf.Page, zoom: float) -> np.ndarray
```

以指定倍率把一頁渲染成彩色（RGB）。

### `changed_boxes`

```python
def changed_boxes(a: pymupdf.Page, b: pymupdf.Page, expected: list[pymupdf.Rect]=(), threshold: int=THRESHOLD) -> tuple[bool, list[tuple[float, float, float, float]]]
```

兩次渲染是否有任何不同（任一色版差距超過 `threshold`），以及在 `expected` 區域以外不同的區塊（第一頁的未旋轉 MuPDF 頁面座標）；`expected` 隨頁面旋轉後遮去。第二頁渲染成相同的像素大小。

呼叫：`_render`

### `_open`

```python
def _open(path: Path) -> pymupdf.Document
```

以 MuPDF 開啟檔案；MuPDF 不讀的影像格式（WebP）改由 OpenCV 解碼，成為單頁的影像文件。

### `_squash`

```python
def _squash(s: str) -> str
```

把連續的空白合併成一個空格。

### `_count`

```python
def _count(page_text: str, s: str) -> int
```

一段文字在頁面擷取文字中出現的次數，空白先合併。

呼叫：`_squash`

### `compare`

```python
def compare(original: Path, saved: Path, bands: list[Band]=(), texts: list[TextCheck]=(), cancelled=None) -> Report
```

逐頁比對兩個檔案：頁數與形狀、給定區域（加上邊距）以外的改變區塊（存成 JPEG 的副本用較寬的門檻），以及文字檢查。讀不回來的檔案回報為 `unchecked`，不會猜測。

呼叫：`Report`、`_open`、`changed_boxes`、`_squash`、`text_of`、`_count`

#### `compare.text_of`

```python
def text_of(doc, cache, pno)
```

一頁的擷取文字，空白已合併，每個檔案只讀一次。

呼叫：`_squash`

## core/src/reglyph_core/session/xmp.py

匯出檔的 XMP 編輯紀錄：只記版本、編輯次數與時間，不含文件內容；使用自有命名空間。

原始碼：[core/src/reglyph_core/session/xmp.py](../../core/src/reglyph_core/session/xmp.py)

### `_description`

```python
def _description(version: str, edits: int, when: str) -> str
```

產生一段 RDF 描述。

### `add_edit_record`

```python
def add_edit_record(existing: str, version: str, edits: int, when: str) -> str
```

加入（或替換舊的）ReGlyph 紀錄，保留其他 XMP 內容。

呼叫：`_description`
