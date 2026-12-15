# 套件入口、命令列與 JSON-RPC 伺服器

[← 回索引](README.md)｜[導讀](guide.md) | [English](en/rpc.md)

- [`core/src/reglyph_core/__init__.py`](#coresrcreglyph_core__init__py)
- [`core/src/reglyph_core/cli.py`](#coresrcreglyph_coreclipy)
- [`core/src/reglyph_core/model.py`](#coresrcreglyph_coremodelpy)
- [`core/src/reglyph_core/rpc/__init__.py`](#coresrcreglyph_corerpc__init__py)
- [`core/src/reglyph_core/rpc/__main__.py`](#coresrcreglyph_corerpc__main__py)
- [`core/src/reglyph_core/rpc/protocol.py`](#coresrcreglyph_corerpcprotocolpy)
- [`core/src/reglyph_core/rpc/schema.py`](#coresrcreglyph_corerpcschemapy)
- [`core/src/reglyph_core/rpc/server.py`](#coresrcreglyph_corerpcserverpy)

## core/src/reglyph_core/__init__.py

套件入口，只定義版本號 `__version__`（由 `tools/version.py` 統一改寫）。

原始碼：[core/src/reglyph_core/__init__.py](../../core/src/reglyph_core/__init__.py)

## core/src/reglyph_core/cli.py

命令列介面 `reglyph find / edit / compare / info / covers / send-behind`。與桌面版用同一核心但沒有視窗；`edit` 絕不寫入輸入檔，先檢查每一筆符合結果，至少一筆可取代才輸出。結束碼：0 全部成功、2 有略過、1 錯誤。

原始碼：[core/src/reglyph_core/cli.py](../../core/src/reglyph_core/cli.py)

### `_font_index`

```python
def _font_index(args)
```

依參數取得字型索引：`--no-font-index` 或索引檔不存在（且未要求重建）時回傳 None；`--rebuild-fonts` 時先掃描系統字型。

呼叫：`server.default_cache_dir`、`index.FontIndex`

### `_session`

```python
def _session(path: Path, args, work: Path)
```

建立 `EditSession`；開檔失敗或檔案不存在時印出訊息並結束程式。

呼叫：`_open`、`_fail`

### `_fail`

```python
def _fail(msg: str) -> int
```

把錯誤訊息印到 stderr，回傳結束碼 1。

### `_pages`

```python
def _pages(args, s) -> list[int] | None
```

把使用者給的 1 起算頁碼轉成 0 起算清單，超出範圍就結束程式。

呼叫：`_fail`

### `cmd_find`

```python
def cmd_find(args) -> int
```

`find` 子命令：在暫存目錄開文件、搜尋文字（`--regex` 為規則運算式），以含 `[ ]` 標記的上下文或 JSON 列出結果。

呼叫：`_session`、`_find`

### `cmd_edit`

```python
def cmd_edit(args) -> int
```

`edit` 子命令。`--regex` 的樣式與取代文字在開啟任何檔案之前檢查一次。單一檔案：改好後寫到 `-o`（`-o` 是已存在的資料夾時，以輸入的檔名寫進其中）。多個檔案或資料夾（其中的 PDF）：批次寫到資料夾 `-o`，每個輸出沿用輸入的檔名；檔名重複（只差大小寫也算）與 `--project` 會被拒絕，一個檔案失敗不影響其他檔案，結束碼取最差的一個；總結把沒通過檢查的檔案與失敗的檔案分開計數。輸出逐筆報告或 JSON。

呼叫：`_inputs`、`_check_pattern`、`_edit_one`、`_print_report`、`_fail`

### `_open`

```python
def _open(path: Path, args, work: Path)
```

開啟 `EditSession`；成功回傳它與 `None`，失敗回傳 `None` 與原因。

呼叫：`edit_session.EditSession`、`_font_index`

### `_find`

```python
def _find(s, args, query: str, replacement: str | None=None)
```

依命令的選項搜尋（`--regex`、`--case-sensitive`、`--page`）；樣式無效時印出訊息並結束。

呼叫：`_pages`、`_fail`

### `_inputs`

```python
def _inputs(args) -> tuple[list[tuple[Path, str]], bool]
```

要修改的檔案（資料夾：直接在其中的 PDF），各附輸出要用的檔名（符號連結用連結本身的名稱，不是目標的），以及是否為批次。

### `_check_pattern`

```python
def _check_pattern(args) -> str | None
```

`--regex` 的樣式或取代文字無法使用的原因，可用時為 `None`。

呼叫：`pattern.compile_pattern`、`pattern.check_template`

### `_edit_one`

```python
def _edit_one(src: Path, out: Path, args, project: Path | None) -> tuple[dict, int]
```

修改一個檔案：拒絕覆寫原檔，搜尋（樣式在這個檔案上執行太久算這個檔案的錯誤）後呼叫 `replace_all`（`--regex` 時每處各有新文字）；非 dry-run 時另存新檔（可附 XMP 紀錄與 `.reglyph` 專案），有 `--verify` 時加以檢查；沒通過檢查的副本留在寫出的位置，錯誤訊息會指名它。回傳該檔的報告與結束碼。可搜尋掃描頁上的隱形文字（壓在影像上的 OCR 文字層）不改：該處記為 `unsupported` 並附原因，結束碼 2；命令列不改影像，要在 App 裡點那一行改圖片。

呼叫：`_open`、`_pages`、`_verify_summary`

### `_print_report`

```python
def _print_report(r: dict, args, prefix: str='') -> None
```

印出一個檔案的逐筆結果與總結（批次時前面加檔名）。

### `_verify_summary`

```python
def _verify_summary(v: dict) -> str
```

以一行文字說明檢查結果：什麼都沒檢查的原因、沒有比對像素的原因、沒有檢查任何修改時的「nothing changed」，或找到的問題。

### `_cover_row`

```python
def _cover_row(pno: int, c: dict) -> dict
```

一個蓋住文字的繪圖整理成輸出的一列（頁碼從 1 起算）。

### `_what`

```python
def _what(row: dict) -> str
```

繪圖種類的文字；色塊與線條附上顏色。

### `_covers`

```python
def _covers(s, args) -> list[tuple[int, dict]]
```

所選頁面（預設全部）上每個蓋住文字的繪圖。

呼叫：`_pages`

### `cmd_covers`

```python
def cmd_covers(args) -> int
```

`covers` 子命令：逐頁列出蓋住文字的影像、色塊、線條與註解，以及能不能移到文字後面。

呼叫：`_session`、`_fail`、`_cover_row`、`_covers`、`_what`

### `_hides`

```python
def _hides(row_text: str, wanted: str, case_sensitive: bool) -> bool
```

被蓋住的字是否包含要找的文字（忽略空白，預設也不分大小寫）。

### `cmd_send_behind`

```python
def cmd_send_behind(args) -> int
```

`send-behind` 子命令：把蓋住 `--text` 的繪圖（或 `--all` 全部，可再以 `--kind`、`--page` 縮小）移到文字後面，寫成新檔；可 `--dry-run`、`--verify`、`--project`。結束碼 0 = 選中的都移了，2 = 有移不了的或沒找到，1 = 錯誤或檢查不過。

呼叫：`_fail`、`_session`、`_covers`、`_hides`、`_cover_row`、`_verify_summary`、`_what`

### `cmd_compare`

```python
def cmd_compare(args) -> int
```

`compare` 子命令：逐頁列出兩個檔案渲染不同的地方（使用者空間座標）；結束碼 0 = 相同，2 = 不同，1 = 無法比對（頁數或形狀不同，或有檔案讀不回來）。

呼叫：`_fail`、`verify.compare`、`verify._open`、`user`

#### `cmd_compare.user`

```python
def user(pno, r)
```

把改變的區塊換成使用者空間座標，取到 0.01 pt。

### `cmd_info`

```python
def cmd_info(args) -> int
```

`info` 子命令：以 JSON 印出文件種類、頁數、是否簽章、首頁尺寸，以及逐頁判斷的掃描頁（`scanned_pages`，從 1 起算；`scanned` 表示每一頁都是掃描）。可搜尋掃描頁（影像上疊隱形 OCR 文字層）也算掃描頁。

呼叫：`opener.probe`、`opener.page_is_scan`、`_fail`

### `parser`

```python
def parser() -> argparse.ArgumentParser
```

命令列參數：`COMMANDS` 中每個子命令各一個（打包版 core 也依 `COMMANDS` 判斷要執行命令列還是 sidecar）。

呼叫：`cmd_find`、`cmd_edit`、`cmd_covers`、`cmd_send_behind`、`cmd_compare`、`cmd_info`

### `_utf8_output`

```python
def _utf8_output() -> None
```

不論系統字碼頁為何都以 UTF-8 輸出：Windows 上輸出到管線或檔案時，否則會用系統字碼頁（cp1252、cp950…），報告裡的中文檔名或文字會讓命令中止。不是合法 UTF-8 的檔名（POSIX）照原本的位元組寫回。

### `main`

```python
def main(argv: list[str] | None=None) -> int
```

解析命令列並執行對應的子命令。

呼叫：`_utf8_output`、`parser`

## core/src/reglyph_core/model.py

早期驗證階段（Spike A）使用的核心資料模型；座標一律為 PDF 使用者空間（pt，原點左下）。

原始碼：[core/src/reglyph_core/model.py](../../core/src/reglyph_core/model.py)

### `class Quad`

四個角點組成的四邊形。

欄位：`pts`

#### `Quad.rect`

```python
def rect(self) -> tuple[float, float, float, float]
```

回傳外接矩形 (x0, y0, x1, y1)。

### `class FontRef`

字型參照：來源、去掉子集前綴的 PostScript 名稱、資源名與 xref。

欄位：`source`、`postscript_name`、`subset_tag`、`pdf_resource`、`xref`

### `class TextStyle`

文字樣式：字型、字級、填色。

欄位：`font`、`size_pt`、`fill`

### `class Glyph`

單一字形：字元、glyph id、位置。

欄位：`char`、`glyph_id`、`quad`

### `class ContentRef`

字碼在頁面內容串流中的位置。

欄位：`stream_xref`、`token_start`、`token_end`、`code_index`、`operator`

### `class HitResult`

點擊命中結果：頁、字形、樣式、所在文字段、數字範圍與內容位置。

欄位：`page`、`glyph`、`style`、`run_text`、`index_in_run`、`number_range`、`content`

### `class EditStatus(Enum)`

編輯結果狀態列舉。

### `class EditResult`

一次單字編輯的結果與寬度變化。

欄位：`status`、`old_char`、`new_char`、`width_delta_pt`、`detail`

## core/src/reglyph_core/rpc/__init__.py

空的套件標記。

原始碼：[core/src/reglyph_core/rpc/__init__.py](../../core/src/reglyph_core/rpc/__init__.py)

## core/src/reglyph_core/rpc/__main__.py

`python -m reglyph_core.rpc` 的入口，呼叫 `server.main()`。

原始碼：[core/src/reglyph_core/rpc/__main__.py](../../core/src/reglyph_core/rpc/__main__.py)

## core/src/reglyph_core/rpc/protocol.py

核心與介面共用的 JSON-RPC 方法目錄。每個方法的參數與結果用 Pydantic 模型只宣告一次；伺服器用它驗證輸入，`schema.py` 用它產生 TypeScript 型別。`METHODS` 列出所有方法及其執行類型（inline／thread／tile），`NOTIFICATIONS` 列出核心主動送出的通知。

原始碼：[core/src/reglyph_core/rpc/protocol.py](../../core/src/reglyph_core/rpc/protocol.py)

### `class ErrorCode(IntEnum)`

JSON-RPC 標準錯誤碼與應用錯誤碼（過期、取消、找不到、不支援、需密碼、未確認簽章、來源檔改變、拒絕）。

### `class RpcFailure(Exception)`

處理函式用來回覆特定錯誤的例外。

#### `RpcFailure.__init__`

```python
def __init__(self, code: ErrorCode, message: str, data: dict | None=None)
```

記下錯誤碼、訊息與附加資料。

### `class Model(BaseModel)`

所有協定模型的基底：禁止多餘欄位、不可變。

### `class Empty(Model)`

無參數。

### `class CoreReady(Model)`

`core.ready` 通知：pid、版本、渲染行程數。

欄位：`pid`、`version`、`render_workers`

### `class Progress(Model)`

`rpc.progress` 通知：長工作的進度。

欄位：`id`、`done`、`total`、`stage`

### `class Pong(Model)`

`ping` 回應。

欄位：`pong`、`t`

### `class CoreStats(Model)`

排程器與快取計數。

欄位：`rendered`、`cached`、`dropped`、`queued`、`inflight`、`open_documents`、`tile_cache_bytes`、`tile_cache_limit_bytes`

### `class CorePaths(Model)`

快取、預覽、工作目錄路徑。

欄位：`tile_dir`、`preview_dir`、`work_dir`

### `class CancelParams(Model)`

要取消的請求 id。

欄位：`id`

### `class Cancelled(Model)`

是否取消成功。

欄位：`cancelled`

### `class LogParams(Model)`

介面寫入核心記錄的訊息。

欄位：`message`、`level`

### `class Ok(Model)`

單純成功回應。

欄位：`ok`

### `class OpenParams(Model)`

開檔路徑。

欄位：`path`

### `class PageSize(Model)`

頁面尺寸與 view↔user 座標轉換矩陣。

欄位：`w`、`h`、`to_user`、`to_view`

### `class DocumentInfo(Model)`

開啟文件的資訊（含簽章、可復原編輯數）。某一頁是否為掃描，以 `page.kind` 逐頁詢問。

欄位：`doc_id`、`name`、`kind`、`page_count`、`pages`、`is_signed`、`file_bytes`、`recovery_edits`

### `class DocParams(Model)`

只帶 `doc_id`。

欄位：`doc_id`

### `class VisibleParams(Model)`

目前畫面可見的頁範圍。

欄位：`doc_id`、`first`、`last`

### `class TileParams(Model)`

要渲染的圖磚（頁、縮放、欄列、版本、格式）。

欄位：`doc_id`、`page`、`scale`、`tx`、`ty`、`tile_px`、`rev`、`fmt`

### `class TileResult(Model)`

圖磚檔路徑與是否命中快取。

欄位：`file`、`cached`、`w`、`h`

### `class Selection(Model)`

一段可編輯的原生文字選取（頁、運算子、字形範圍、字型、預設版面）。

欄位：`page`、`op`、`start`、`end`、`text`、`kind`、`rect`、`font`、`font_size`、`embedded`、`editable`、`reason`、`default_layout`

### `class SelectParams(Model)`

以座標點選文字（字元／詞／行）。

欄位：`doc_id`、`page`、`x`、`y`、`mode`

### `class Cover(Model)`

蓋住點選文字的一個繪圖：目標、種類、填色、範圍、被蓋住的字、能否搬動與原因、搬動時一併改變的事。

欄位：`target`、`kind`、`colour`、`rect`、`text_rect`、`text`、`movable`、`reason`、`notes`

### `class SelectResult(Model)`

點選結果。

欄位：`selection`、`covers`

### `class EditParams(Model)`

編輯內容：選取、新文字、版面、可否溢出、偏好字型。

欄位：`doc_id`、`selection`、`text`、`layout`、`allow_overflow`、`preferred_font`

### `class PreviewParams(EditParams)`

編輯預覽參數（多一個縮放）。

欄位：`scale`

### `class EditCheck(Model)`

編輯可行性檢查結果。

欄位：`status`、`detail`、`text`、`width_delta_pt`、`overflow_pt`、`missing`、`fallback_font`、`substituted`

### `class PreviewResult(EditCheck)`

預覽結果與預覽圖。

欄位：`file`、`rect`、`w`、`h`

### `class EditInfo(Model)`

歷史清單中的一筆編輯。

欄位：`id`、`timestamp`、`page`、`old_text`、`new_text`、`layout`、`allow_overflow`、`enabled`、`kind`、`status`、`engine`、`colour`

### `class History(Model)`

編輯清單與可否復原／重做。

欄位：`edits`、`can_undo`、`can_redo`

### `class Changes(Model)`

各頁新版本號與歷史。

欄位：`page_revs`、`history`

### `class CommitParams(EditParams)`

提交編輯（含簽章確認）。

欄位：`acknowledge_signature`

### `class CommitResult(EditCheck)`

提交結果。

欄位：`edit_id`、`changes`

### `class SendBehindParams(Model)`

要搬動的繪圖。

欄位：`doc_id`、`page`、`target`

### `class SendBehindPreviewParams(SendBehindParams)`

預覽的縮放。

欄位：`scale`

### `class SendBehindPreview(Model)`

預覽結果：狀態與圖檔、範圍、尺寸。

欄位：`status`、`detail`、`file`、`rect`、`w`、`h`

### `class SendBehindCommitParams(SendBehindParams)`

加上簽章確認。

欄位：`acknowledge_signature`

### `class SendBehindResult(Model)`

搬動結果與變更。

欄位：`status`、`detail`、`edit_id`、`changes`

### `class FindParams(Model)`

搜尋條件。

欄位：`doc_id`、`query`、`case_sensitive`、`pages`

### `class FindMatch(Model)`

一筆搜尋結果與上下文。

欄位：`selection`、`context`

### `class FindResult(Model)`

搜尋結果清單與是否截斷。

欄位：`matches`、`truncated`

### `class ReplaceAllParams(Model)`

批次取代參數（預設 dry-run）。

欄位：`doc_id`、`selections`、`text`、`layout`、`allow_overflow`、`dry_run`、`acknowledge_signature`、`preferred_font`

### `class ReplaceOutcome(Model)`

批次取代中單筆結果。

欄位：`index`、`status`、`detail`、`text`、`fallback_font`、`substituted`、`edit_id`

### `class ReplaceAllResult(Model)`

批次取代結果。

欄位：`results`、`changes`

### `class ToggleParams(Model)`

開關某筆編輯。

欄位：`doc_id`、`edit_id`、`enabled`

### `class SaveAsParams(Model)`

另存新檔參數。

欄位：`doc_id`、`path`、`xmp`

### `class ExportReport(Model)`

匯出報告（衝突、溢出、是否增量儲存等）。

欄位：`path`、`edits`、`conflicts`、`overflow`、`incremental`、`xmp`、`is_signed`、`ms`

### `class VerifyParams(Model)`

檢查參數：`session.save_as` 寫出的檔案。

欄位：`doc_id`、`path`

### `class ChangedArea(Model)`

修改以外的一處改變：頁碼與使用者空間的矩形。

欄位：`page`、`rect`

### `class TextIssue(Model)`

舊文字仍可擷取（`old_remains`）或新文字擷取不到（`new_missing`）的修改。

欄位：`page`、`text`、`issue`

### `class VerifyResult(Model)`

檢查結果：已套用修改的區域以外的改變、文字問題、沒有比對像素的原因（`mismatch`）或什麼都沒比對的原因（`unchecked`：有檔案讀不回來），以及副本據以檢查的已套用修改數。

欄位：`ok`、`pages`、`changed_pages`、`outside`、`text`、`mismatch`、`unchecked`、`cancelled`、`edits`

### `class ProjectSaveParams(Model)`

儲存專案參數。

欄位：`doc_id`、`path`

### `class PathResult(Model)`

回傳路徑。

欄位：`path`

### `class ProjectOpenParams(Model)`

開啟專案參數（可指定移動後的原檔）。

欄位：`path`、`source_path`

### `class ProjectOpened(Model)`

開啟專案的結果。

欄位：`info`、`changes`

### `class OcrChar(Model)`

OCR 單字：位置、信心值、旗標與候選字。

欄位：`char`、`quad`、`confidence`、`flags`、`alternatives`

### `class OcrLine(Model)`

OCR 一行文字。

欄位：`text`、`quad`、`confidence`、`chars`、`orientation`、`reading_order`

### `class OcrAtParams(Model)`

辨識某點下方的文字行。

欄位：`doc_id`、`page`、`x`、`y`

### `class OcrAtResult(Model)`

上述結果與原因（含印章、原生文字、缺模型）。

欄位：`line`、`reason`、`script`、`cached`、`ms`

### `class PageParams(Model)`

一頁：`doc_id` 與頁碼。

欄位：`doc_id`、`page`

### `class PageKind(Model)`

這一頁是否為掃描影像、頁上的文字（若有）都沒畫出來（圖片文件一律是）。可搜尋掃描頁（影像上疊隱形 OCR 文字層）也算，介面因此提供「辨識本頁」並以影像方式修改。

欄位：`scanned`

### `class OcrPageParams(Model)`

整頁 OCR 參數。

欄位：`doc_id`、`page`

### `class OcrPageResult(Model)`

整頁 OCR 結果。

欄位：`lines`、`script`、`cached`、`ms`

### `class FontsStatus(Model)`

字型索引狀態。

欄位：`faces`、`building`、`last_ms`、`error`

### `class FontCoveringParams(Model)`

查詢能涵蓋指定文字的字型。

欄位：`text`

### `class FontChoice(Model)`

一個可選字型。

欄位：`postscript_name`、`family`、`style`

### `class FontsCoveringResult(Model)`

可選字型清單。

欄位：`faces`

### `class FontsRebuilt(Model)`

重掃字型的統計。

欄位：`files`、`scanned`、`removed`、`faces`、`ms`

### `class FontMatchParams(Model)`

比對 OCR 行外觀相近字型的參數。

欄位：`doc_id`、`page`、`line`

### `class FontCandidate(Model)`

候選字型與分數。

欄位：`postscript_name`、`family`、`style`、`score`、`embeddable`

### `class FontMatchResult(Model)`

字型比對結果。

欄位：`candidates`、`margin`、`close`、`considered`、`size_pt`、`ms`

### `class RenderFitParams(Model)`

反向渲染（擬合字型參數）輸入。

欄位：`doc_id`、`page`、`line`、`fonts`

### `class RankedFont(Model)`

字型與殘差。

欄位：`postscript_name`、`residual`

### `class RenderFitResult(Model)`

擬合出的字級、寬度、字距、角度、模糊、顏色與品質。

欄位：`file`、`rect`、`w`、`h`、`font`、`size_pt`、`h_scale`、`tracking_pt`、`rotation_deg`、`blur_px`、`color`、`residual`、`quality`、`ranked`、`ms`

### `class RasterEditParams(Model)`

影像文字取代參數（含忽略印章、指定字型）。

欄位：`doc_id`、`page`、`line`、`text`、`layout`、`allow_overflow`、`fonts`、`ignore_stamp`、`font`

### `class RasterCheckParams(Model)`

影像行檢查的參數：文件、頁與 OCR 行。

欄位：`doc_id`、`page`、`line`

### `class RasterCheck(Model)`

影像行能否修改：`editable`，不行時 `reason` 是核心的原文（與 `raster.preview` 失敗時相同）。

欄位：`editable`、`reason`

### `class RasterPreviewParams(RasterEditParams)`

影像預覽參數（可要求草稿品質）。

欄位：`draft`

### `class RasterCommitParams(RasterEditParams)`

影像提交參數（含簽章確認）。

欄位：`acknowledge_signature`

### `class RasterPreviewResult(Model)`

影像預覽結果。

欄位：`status`、`detail`、`overflow_px`、`banked`、`file`、`rect`、`w`、`h`

### `class RasterCommitResult(Model)`

影像提交結果。`status` 為 `ok` 時 `detail` 通常是空的；不是空的時，說明頁面隱形文字層為什麼沒跟著改（介面顯示成提示）。

欄位：`status`、`detail`、`edit_id`、`overflow_px`、`changes`

### `class OcrStatus(Model)`

OCR 模型與執行裝置狀態。

欄位：`available`、`models`、`providers`、`warm`

### `class BenchReportParams(Model)`

效能測試報告參數。

欄位：`path`、`report`

### `class Method`

方法定義：名稱、參數與結果模型、執行類型、說明。

欄位：`name`、`params`、`result`、`kind`、`doc`

## core/src/reglyph_core/rpc/schema.py

由 `protocol.METHODS` 產生介面端的 TypeScript 型別檔；`--check` 可檢查檔案是否過期。遇到不支援的 JSON Schema 寫法會直接失敗。

原始碼：[core/src/reglyph_core/rpc/schema.py](../../core/src/reglyph_core/rpc/schema.py)

### `_ident`

```python
def _ident(name: str) -> str
```

把 Pydantic 產生的名稱（含 `-Input/-Output`）轉成合法識別字。

### `_ts`

```python
def _ts(s: dict, defs: dict) -> str
```

把一段 JSON Schema 轉成 TypeScript 型別字串。

呼叫：`_ident`、`_object`

### `_object`

```python
def _object(s: dict, defs: dict, indent: str='  ') -> str
```

把物件 schema 轉成 `{ 欄位?: 型別 }`，附欄位註解。

呼叫：`_ts`

### `generate`

```python
def generate() -> str
```

彙整所有參數、結果、通知模型，產生完整 `.ts` 內容（錯誤碼、介面、`Methods`、`Notifications`）。

呼叫：`_ident`、`_object`、`_ts`、`ref`

#### `generate.ref`

```python
def ref(model, mode)
```

找出某模型在驗證或序列化模式下的型別名稱。

### `main`

```python
def main() -> None
```

寫出檔案，或在 `--check` 時比對是否過期。

呼叫：`generate`

## core/src/reglyph_core/rpc/server.py

以換行分隔的 JSON-RPC 2.0 stdio 伺服器，作為 Tauri sidecar。主執行緒只讀取、驗證、分派；`thread` 方法在請求執行緒池執行（可回報進度、可取消）；圖磚由排程執行緒送進渲染行程池；OCR 在獨立行程池。stdout 只放 JSON-RPC，記錄寫到 stderr。

原始碼：[core/src/reglyph_core/rpc/server.py](../../core/src/reglyph_core/rpc/server.py)

### `default_cache_dir`

```python
def default_cache_dir() -> Path
```

依作業系統回傳圖磚快取目錄。

### `default_render_workers`

```python
def default_render_workers() -> int
```

決定渲染行程數（可用環境變數指定，否則 1–4）。

### `class _Doc`

伺服器端的一份開啟文件狀態。

欄位：`doc_id`、`path`、`key`、`pages`、`kind`、`visible`、`session`、`lock`、`image_pages`、`script`

#### `_Doc.render_path`

```python
def render_path(self) -> str
```

渲染用的檔案：已開始編輯就用工作副本，否則原檔。

#### `_Doc.rev`

```python
def rev(self, page: int) -> int
```

某頁目前的編輯版本號。

### `class _TileReq`

佇列中的圖磚請求。

欄位：`prio`、`seq`、`msg_id`、`spec`、`doc_id`

### `class RequestContext`

傳給 thread 處理函式的情境物件。

#### `RequestContext.__init__`

```python
def __init__(self, server: Server, msg_id)
```

記下伺服器與請求 id，建立取消旗標。

#### `RequestContext.cancelled`

```python
def cancelled(self) -> bool
```

是否已被要求取消。

#### `RequestContext.check`

```python
def check(self) -> None
```

若已取消就丟出 CANCELLED 錯誤。

呼叫：`protocol.RpcFailure`

#### `RequestContext.progress`

```python
def progress(self, done: int, total: int, stage: str='') -> None
```

送出進度通知，每秒最多約 10 次。

呼叫：`protocol.Progress`

### `class Server`

JSON-RPC 伺服器本體。

#### `Server.__init__`

```python
def __init__(self, cache_dir: Path | None=None, workers: int | None=None, out=None, cache_limit_bytes: int | None=None)
```

建立快取、字型索引（背景掃描）、復原／OCR／工作／預覽目錄（清掉上次的暫存）、渲染行程池、請求執行緒池與排程執行緒。

呼叫：`default_cache_dir`、`tile_cache.TileCache`、`index.FontIndex`、`self._build_fonts`、`default_render_workers`、`_worker_init`、`self._schedule`

#### `Server.send`

```python
def send(self, obj: dict) -> None
```

加鎖後寫出一行 JSON。

#### `Server.notify`

```python
def notify(self, method: str, params: P.Model) -> None
```

送出通知。

呼叫：`self.send`

#### `Server.reply`

```python
def reply(self, msg_id, result: P.Model | dict | None=None, error: tuple[int, str] | tuple[int, str, dict | None] | None=None) -> None
```

回覆某請求的結果或錯誤；無 id 則不回。

呼叫：`self.send`

#### `Server.serve`

```python
def serve(self, stream=None) -> None
```

送出 `core.ready` 後逐行讀取並分派；stdin 關閉時關閉各執行池。

呼叫：`self.notify`、`protocol.CoreReady`、`self.send`、`self.dispatch`

#### `Server.dispatch`

```python
def dispatch(self, msg: dict) -> None
```

查方法表、驗證參數，依類型直接執行或丟到執行緒池。

呼叫：`self.reply`、`_short`、`self._run`、`RequestContext`

#### `Server._run`

```python
def _run(self, mid, handler, params, ctx: RequestContext | None=None) -> None
```

執行處理函式，把例外轉成 JSON-RPC 錯誤；回傳「延後」標記時不立即回覆。

呼叫：`self.reply`

#### `Server._doc`

```python
def _doc(self, doc_id: str) -> _Doc
```

以 id 取文件，不存在回 NOT_FOUND。

呼叫：`protocol.RpcFailure`

#### `Server.rpc_ping`

```python
def rpc_ping(self, mid, p: P.Empty)
```

`ping`：回存活訊號。

呼叫：`protocol.Pong`

#### `Server.rpc_core_stats`

```python
def rpc_core_stats(self, mid, p: P.Empty)
```

`core.stats`：回排程與快取計數。

呼叫：`protocol.CoreStats`

#### `Server.rpc_core_paths`

```python
def rpc_core_paths(self, mid, p: P.Empty)
```

`core.paths`：回快取目錄。

呼叫：`protocol.CorePaths`

#### `Server.rpc_rpc_cancel`

```python
def rpc_rpc_cancel(self, mid, p: P.CancelParams)
```

`rpc.cancel`：對執行中請求設取消旗標，或把排隊中的圖磚移除。

呼叫：`protocol.Cancelled`、`self.reply`

#### `Server.rpc_ui_log`

```python
def rpc_ui_log(self, mid, p: P.LogParams)
```

`ui.log`：把介面訊息寫入核心記錄。

呼叫：`protocol.Ok`

#### `Server.rpc_session_close`

```python
def rpc_session_close(self, mid, p: P.DocParams)
```

`session.close`：移除文件，並在背景關閉其編輯工作階段。

呼叫：`protocol.Ok`

#### `Server.rpc_view_set_visible`

```python
def rpc_view_set_visible(self, mid, p: P.VisibleParams)
```

`view.set_visible`：更新可見頁範圍並喚醒排程器。

呼叫：`self._doc`、`protocol.Ok`

#### `Server.rpc_page_render_tile`

```python
def rpc_page_render_tile(self, mid, p: P.TileParams)
```

`page.render_tile`：版本過舊回 STALE；快取命中立即回覆，否則排入佇列。

呼叫：`self._doc`、`protocol.RpcFailure`、`tiles.TileSpec`、`protocol.TileResult`、`_TileReq`

#### `Server.rpc_page_kind`

```python
def rpc_page_kind(self, p: P.PageParams, ctx: RequestContext)
```

`page.kind`：這一頁是否為掃描影像（逐頁判斷並快取）；介面依此在掃描頁顯示「辨識本頁」。

呼叫：`self._doc`、`self._image_page`、`protocol.RpcFailure`、`protocol.PageKind`

#### `Server.rpc_session_open`

```python
def rpc_session_open(self, p: P.OpenParams, ctx: RequestContext)
```

`session.open`：探測檔案、計算內容雜湊、建立文件（同內容不同路徑視為不同文件）、必要時預熱 OCR 與渲染行程。

呼叫：`opener.probe`、`opener.content_key`、`_Doc`、`self._adopt_legacy_recovery`、`self._ocr_warm`、`tiles.warm`、`self._info`

#### `Server._recovery_path`

```python
def _recovery_path(self, d: _Doc) -> Path
```

該文件的復原檔路徑。

#### `Server._adopt_legacy_recovery`

```python
def _adopt_legacy_recovery(self, d: _Doc) -> None
```

把舊版只以內容命名的復原檔改名給第一個開啟的同內容檔案。

呼叫：`self._recovery_path`

#### `Server._recovery_edits`

```python
def _recovery_edits(self, d: _Doc) -> int
```

回傳可復原的未存編輯筆數；壞檔直接刪除。

呼叫：`self._recovery_path`、`EditSession.read_project`

#### `Server._info`

```python
def _info(self, d: _Doc, path: Path, is_signed: bool, size: int) -> P.DocumentInfo
```

組出 `DocumentInfo`。

呼叫：`protocol.DocumentInfo`、`protocol.PageSize`、`self._recovery_edits`

#### `Server.rpc_project_recover`

```python
def rpc_project_recover(self, p: P.DocParams, ctx: RequestContext)
```

`project.recover`：讀復原檔並重放編輯。

呼叫：`self._doc`、`self._recovery_path`、`protocol.RpcFailure`、`EditSession.read_project`、`self._session`、`self._changes`

#### `Server.rpc_project_discard_recovery`

```python
def rpc_project_discard_recovery(self, p: P.DocParams, ctx: RequestContext)
```

`project.discard_recovery`：丟棄復原資料。

呼叫：`self._doc`、`self._recovery_path`、`protocol.Ok`

#### `Server._session`

```python
def _session(self, doc_id: str) -> tuple[_Doc, EditSession]
```

第一次需要編輯時建立 `EditSession`（加鎖避免重複建立）。

呼叫：`self._doc`、`edit_session.EditSession`、`self._recovery_path`、`_failure`

#### `Server._changes`

```python
def _changes(self, d: _Doc, s: EditSession, page_revs: dict[int, int]) -> P.Changes
```

頁面有變動時讓渲染行程重新開檔，回傳版本與歷史。

呼叫：`tiles.warm`、`protocol.Changes`、`_history`

#### `Server.rpc_edit_select`

```python
def rpc_edit_select(self, p: P.SelectParams, ctx: RequestContext)
```

`edit.select`：回傳座標下的文字選取，以及蓋住那段文字的繪圖。可搜尋掃描頁的隱形文字不回傳選取，介面接著呼叫 `ocr.at` 改影像。

呼叫：`self._session`、`s.covers_at`、`_failure`、`protocol.SelectResult`、`protocol.Selection`、`_sel_dict`、`protocol.Cover`

#### `Server.rpc_edit_send_behind_preview`

```python
def rpc_edit_send_behind_preview(self, p: P.SendBehindPreviewParams, ctx: RequestContext)
```

`edit.send_behind_preview`：渲染移到文字後面的效果但不保留。

呼叫：`self._session`、`_failure`、`self._prune_previews`、`protocol.SendBehindPreview`

#### `Server.rpc_edit_send_behind`

```python
def rpc_edit_send_behind(self, p: P.SendBehindCommitParams, ctx: RequestContext)
```

`edit.send_behind`：把蓋住文字的繪圖移到文字後面（已簽章的文件需先確認）。

呼叫：`self._session`、`RpcFailure`、`_failure`、`protocol.SendBehindResult`、`self._changes`

#### `Server.rpc_edit_preview`

```python
def rpc_edit_preview(self, p: P.PreviewParams, ctx: RequestContext)
```

`edit.preview`：渲染編輯效果但不保留。

呼叫：`self._session`、`_to_sel`、`self._prune_previews`、`protocol.PreviewResult`

#### `Server.rpc_edit_commit`

```python
def rpc_edit_commit(self, p: P.CommitParams, ctx: RequestContext)
```

`edit.commit`：簽章文件需先確認，然後套用編輯。

呼叫：`self._session`、`protocol.RpcFailure`、`_to_sel`、`protocol.CommitResult`、`self._changes`

#### `Server.rpc_edit_undo`

```python
def rpc_edit_undo(self, p: P.DocParams, ctx: RequestContext)
```

`edit.undo`：復原。

呼叫：`self._session`、`self._changes`

#### `Server.rpc_edit_redo`

```python
def rpc_edit_redo(self, p: P.DocParams, ctx: RequestContext)
```

`edit.redo`：重做。

呼叫：`self._session`、`self._changes`

#### `Server.rpc_edit_set_enabled`

```python
def rpc_edit_set_enabled(self, p: P.ToggleParams, ctx: RequestContext)
```

`edit.set_enabled`：開關單筆編輯。

呼叫：`self._session`、`_failure`、`self._changes`

#### `Server.rpc_edit_find`

```python
def rpc_edit_find(self, p: P.FindParams, ctx: RequestContext)
```

`edit.find`：搜尋原生文字（可取消）。

呼叫：`self._session`、`protocol.FindResult`、`protocol.FindMatch`、`protocol.Selection`、`_sel_dict`

#### `Server.rpc_edit_replace_all`

```python
def rpc_edit_replace_all(self, p: P.ReplaceAllParams, ctx: RequestContext)
```

`edit.replace_all`：批次檢查或套用取代（套用簽章文件需確認）。

呼叫：`self._session`、`protocol.RpcFailure`、`_to_sel`、`protocol.ReplaceOutcome`、`self._changes`、`protocol.ReplaceAllResult`

#### `Server.rpc_edit_history`

```python
def rpc_edit_history(self, p: P.DocParams, ctx: RequestContext)
```

`edit.history`：回編輯清單。

呼叫：`self._doc`、`protocol.History`、`_history`

#### `Server.rpc_session_save_as`

```python
def rpc_session_save_as(self, p: P.SaveAsParams, ctx: RequestContext)
```

`session.save_as`：匯出成新檔。

呼叫：`self._session`、`protocol.ExportReport`、`_failure`

#### `Server.rpc_project_save`

```python
def rpc_project_save(self, p: P.ProjectSaveParams, ctx: RequestContext)
```

`project.save`：存 `.reglyph` 專案。

呼叫：`self._session`、`protocol.PathResult`

#### `Server.rpc_project_open`

```python
def rpc_project_open(self, p: P.ProjectOpenParams, ctx: RequestContext)
```

`project.open`：讀專案、確認原檔存在且未被修改，開檔後重放編輯。

呼叫：`EditSession.read_project`、`protocol.RpcFailure`、`self.rpc_session_open`、`protocol.OpenParams`、`self._doc`、`self._session`、`protocol.ProjectOpened`、`self._changes`

#### `Server._build_fonts`

```python
def _build_fonts(self, ctx: RequestContext | None=None) -> dict
```

掃描系統字型建立索引（同時只跑一個）；啟動時的背景掃描會先延後 2 秒。

#### `Server.rpc_fonts_status`

```python
def rpc_fonts_status(self, mid, p: P.Empty)
```

`fonts.status`：字型數與建置狀態。

呼叫：`protocol.FontsStatus`

#### `Server.rpc_fonts_rebuild`

```python
def rpc_fonts_rebuild(self, p: P.Empty, ctx: RequestContext)
```

`fonts.rebuild`：增量重掃。

呼叫：`protocol.FontsRebuilt`、`self._build_fonts`

#### `Server.rpc_fonts_covering`

```python
def rpc_fonts_covering(self, p: P.FontCoveringParams, ctx: RequestContext)
```

`fonts.covering`：列出可嵌入且涵蓋指定文字的字型（依 PostScript 名去重）。

呼叫：`protocol.FontChoice`、`protocol.FontsCoveringResult`

#### `Server._line_crop`

```python
def _line_crop(self, d: _Doc, page: int, line: P.OcrLine, scale: float=300 / 72)
```

以 300 dpi 渲染 OCR 行周圍區域，回影像、裁切框、各字框與比例。

呼叫：`mu`

#### `Server._line_crop.mu`

```python
def mu(pt)
```

把 PDF user 座標點轉成 MuPDF 頁面座標。

#### `Server._clip_to_user`

```python
def _clip_to_user(self, d: _Doc, page: int, clip) -> list[float]
```

把裁切框轉回 PDF 使用者座標。

#### `Server._raster_fit`

```python
def _raster_fit(self, d: _Doc, page: int, line: P.OcrLine, fonts: list[str], ctx: RequestContext, chosen: str='', need: bool=False)
```

在一行所在影像的原始解析度上擬合：頁面影像（影像文件與掃描頁），或原生頁上那一行底下的圖片（例如列印網頁中的 logo，`EditSession.picture_at`）。找候選字型（含中文常用字體）、修剪非文字部分、對齊字框、重排名並快取結果；字比周圍淺（深色底上的淺色字）時在負片上擬合，紀錄記下 `inverted`。沒有可改的影像時回 None；`need` 時，不能就地修改的圖片以 UNSUPPORTED 拒絕並說明原因。

呼叫：`self._session`、`self._image_page`、`self.rpc_fonts_match`、`protocol.FontMatchParams`、`substitute.usual_faces`、`protocol.RpcFailure`、`_light_line`、`match.trim_to_text`、`match.CharBox`、`match._snap_to_gaps`、`match._binarize`、`inverse.rerank`、`raster_edit.params_to_dict`

#### `Server.rpc_render_fit`

```python
def rpc_render_fit(self, p: P.RenderFitParams, ctx: RequestContext)
```

`render.fit`：擬合字型參數並輸出重繪預覽圖。

呼叫：`self._doc`、`protocol.RpcFailure`、`self._raster_fit`、`raster_edit.params_from_dict`、`text_renderer.composite`、`text_renderer.render`、`self._prune_previews`、`self._fit_result`、`self._line_crop`、`match._snap_to_gaps`、`match._binarize`、`match.CharBox`、`inverse.rerank`、`self._clip_to_user`

#### `Server._fit_result`

```python
def _fit_result(self, out, rect, rep, ranked, bp, residual, scale, t) -> P.RenderFitResult
```

把擬合結果整理成回應（字級換算 pt、品質分級）。

呼叫：`protocol.RenderFitResult`、`protocol.RankedFont`

#### `Server._with_donors`

```python
def _with_donors(self, d: _Doc, s: EditSession, page: int, line: P.OcrLine, text: str, base: dict, ctx: RequestContext) -> dict
```

為本行缺少的字元，從同頁其他行（原始像素＋OCR）剪出可借用的字形，必要時先做整頁 OCR；原生頁上的圖片只用落在同一張圖片裡的行，負片擬合的行從負片剪。

呼叫：`models.find_models`、`self._ocr_cache_path`、`self._ocr_page_to`、`raster_edit.donor_glyphs`

#### `Server._raster_args`

```python
def _raster_args(self, p, ctx)
```

影像編輯共用的參數檢查與擬合；沒有圖片時回 UNSUPPORTED（「this page has no image text to edit」），圖片不能就地修改時也回 UNSUPPORTED 並說明原因。

呼叫：`self._doc`、`protocol.RpcFailure`、`self._raster_fit`

#### `Server.rpc_raster_check`

```python
def rpc_raster_check(self, p: P.RasterCheckParams, ctx: RequestContext)
```

`raster.check`：一行所在的影像能否修改，判斷方式與 `_raster_fit` 擬合前相同（很快：不比對字型），讓彈出視窗一開始就說明原因，不提供永遠套用不了的修改。

呼叫：`self._doc`、`protocol.RpcFailure`、`protocol.RasterCheck`、`self._session`、`self._image_page`

#### `Server.rpc_raster_preview`

```python
def rpc_raster_preview(self, p: P.RasterPreviewParams, ctx: RequestContext)
```

`raster.preview`：預覽影像行的新文字（可取消、可草稿）。

呼叫：`self._raster_args`、`self._with_donors`、`protocol.RpcFailure`、`self._prune_previews`、`protocol.RasterPreviewResult`

#### `Server.rpc_raster_commit`

```python
def rpc_raster_commit(self, p: P.RasterCommitParams, ctx: RequestContext)
```

`raster.commit`：套用影像文字取代；頁上有隱形 OCR 文字層時一併修改，讓搜尋與複製跟影像一致（`EditSession.raster_commit`）。

呼叫：`self._raster_args`、`protocol.RpcFailure`、`self._with_donors`、`protocol.RasterCommitResult`、`self._changes`

#### `Server.rpc_fonts_match`

```python
def rpc_fonts_match(self, p: P.FontMatchParams, ctx: RequestContext)
```

`fonts.match`：渲染該行灰階影像，找外觀相近的安裝字型。

呼叫：`self._doc`、`protocol.RpcFailure`、`mu`、`match.CharBox`、`match.match`、`protocol.FontCandidate`、`protocol.FontMatchResult`

#### `Server.rpc_fonts_match.mu`

```python
def mu(pt)
```

使用者座標轉 MuPDF 頁面座標。

#### `Server._ocr`

```python
def _ocr(self) -> cf.ProcessPoolExecutor
```

第一次使用時建立 OCR 行程池。

呼叫：`ocr.init_worker`

#### `Server._ocr_warm`

```python
def _ocr_warm(self) -> None
```

背景預先載入 OCR 模型。

呼叫：`models.find_models`、`self._ocr`、`ocr.warm`

#### `Server._wait`

```python
def _wait(self, fut: cf.Future, ctx: RequestContext)
```

等待 future，期間持續檢查是否取消。

#### `Server._ocr_cache_path`

```python
def _ocr_cache_path(self, d: _Doc, page: int, models: str, original: bool=False) -> Path
```

OCR 結果快取路徑（依內容、頁、編輯版本、模型、流程版本）。

#### `Server._flag`

```python
def _flag(self, d: _Doc, lines: list[dict]) -> tuple[list[P.OcrLine], str]
```

依文件字體傾向（繁／簡）標記可疑異體字與低信心字；絕不自動轉換。

呼叫：`script.detect`、`script.suspect_chars`、`script.counterparts`、`protocol.OcrChar`、`protocol.OcrLine`

#### `Server.rpc_ocr_status`

```python
def rpc_ocr_status(self, mid, p: P.Empty)
```

`ocr.status`：模型是否可用與預熱狀態。

呼叫：`models.find_models`、`protocol.OcrStatus`

#### `Server._ocr_page_to`

```python
def _ocr_page_to(self, d: _Doc, path: str, page: int, cache: Path, ctx: RequestContext) -> dict
```

對指定檔案某頁做整頁 OCR，原子寫入快取並累計字體傾向。

呼叫：`self._wait`、`self._ocr`、`ocr.run`、`ocr.OcrJob`

#### `Server.rpc_ocr_page`

```python
def rpc_ocr_page(self, p: P.OcrPageParams, ctx: RequestContext)
```

`ocr.page`：整頁 OCR（有快取就直接用）。

呼叫：`self._doc`、`protocol.RpcFailure`、`models.find_models`、`self._ocr_cache_path`、`self._ocr_page_to`、`self._flag`、`protocol.OcrPageResult`

#### `Server.rpc_ocr_at`

```python
def rpc_ocr_at(self, p: P.OcrAtParams, ctx: RequestContext)
```

`ocr.at`：辨識點擊處的一行；原生文字頁不做 OCR、印章內容回報 seal；斜行時改讀整頁。

呼叫：`self._doc`、`protocol.RpcFailure`、`models.find_models`、`done`、`self._ocr_cache_path`、`_contains`、`answer`、`ocr.OcrJob`、`self._wait`、`self._ocr`、`ocr.run`、`_tilt`、`self._ocr_page_to`

#### `Server.rpc_ocr_at.done`

```python
def done(line, reason, cached=False)
```

組出回應並加上旗標。

呼叫：`self._flag`、`protocol.OcrAtResult`

#### `Server.rpc_ocr_at.answer`

```python
def answer(line, reason, cached=False)
```

回覆前先檢查是否為印章自身內容。

呼叫：`ocr.OcrJob`、`self._wait`、`self._ocr`、`ocr.seal_check`、`done`

#### `Server._prune_previews`

```python
def _prune_previews(self, keep: int=40) -> None
```

只保留最新 40 張預覽圖。

#### `Server.rpc_bench_write_report`

```python
def rpc_bench_write_report(self, p: P.BenchReportParams, ctx: RequestContext)
```

`bench.write_report`：只允許寫到啟動時 `REGLYPH_BENCH_OUT` 指定的檔案，且不得是開啟中的文件。

呼叫：`protocol.RpcFailure`、`self.rpc_core_stats`、`protocol.Empty`、`protocol.Ok`

#### `Server._priority`

```python
def _priority(self, r: _TileReq) -> tuple | None
```

圖磚優先序：離可見範圍越近越先、縮圖優先；太遠或文件已關回 None。

#### `Server._schedule`

```python
def _schedule(self) -> None
```

排程執行緒：丟棄過期請求，依優先序把圖磚送進行程池。

呼叫：`self._priority`、`self.reply`、`tiles.render_tile`、`self._done`

#### `Server._done`

```python
def _done(self, r: _TileReq, fut: cf.Future) -> None
```

圖磚完成後更新計數與快取並回覆。

呼叫：`self.reply`、`protocol.TileResult`

### `_tilt`

```python
def _tilt(quad) -> float
```

一行文字上緣偏離水平的角度。

### `_contains`

```python
def _contains(quad, pt) -> bool
```

判斷點是否在凸四邊形內。

### `_failure`

```python
def _failure(e: SessionError) -> RpcFailure
```

把 `SessionError` 轉成對應的 RPC 錯誤。

呼叫：`protocol.RpcFailure`

### `NO_IMAGE_TEXT`、`PICTURE_REFUSED`

影像行不能修改的原因（介面在 `ui/src/edit/rasterErrors.ts` 翻譯）：`NO_IMAGE_TEXT`（沒有可改的影像）與 `PICTURE_REFUSED`（後接圖片不能就地修改的原因）。

### `_light_line`

```python
def _light_line(pixels, quad, light_text) -> bool
```

一行（影像像素中的四角）的字是否比周圍淺。

### `_history`

```python
def _history(s: EditSession) -> P.History
```

把工作階段歷史轉成協定模型。

呼叫：`protocol.History`、`protocol.EditInfo`

### `_sel_dict`

```python
def _sel_dict(sel) -> dict
```

選取物件轉字典。

### `_to_sel`

```python
def _to_sel(m: P.Selection)
```

協定選取模型轉回 `Selection`。

呼叫：`edit_session.Selection`

### `_short`

```python
def _short(e: ValidationError) -> str
```

把驗證錯誤濃縮成一行訊息。

### `_worker_init`

```python
def _worker_init() -> None
```

渲染行程初始化：把 fd 1 指向 stderr，避免污染 RPC，並監看父行程。

呼叫：`_exit_with_parent`

### `_exit_with_parent`

```python
def _exit_with_parent(poll_s: float=0.5) -> None
```

啟動監看執行緒，父行程消失就結束自己。Windows 的 core 一律以 `os._exit` 結束、不會關閉工作池，且 Windows 不會改掛孤兒行程（`os.getppid` 不變），所以另外看 `multiprocessing` 給的父行程 sentinel（Windows 是行程 handle，POSIX 是管線）。

呼叫：`watch`

#### `_exit_with_parent.watch`

```python
def watch() -> None
```

定期檢查父行程是否還在，不在就 `os._exit(0)`。

呼叫：`gone`

#### `_exit_with_parent.gone`

```python
def gone() -> bool
```

父行程 id 變了，或父行程的 sentinel 表示它已結束。

### `main`

```python
def main() -> None
```

啟動伺服器：stderr 設 UTF-8，把真正的 stdin／stdout 移到私有 fd 後再執行 `serve`。

呼叫：`Server`
