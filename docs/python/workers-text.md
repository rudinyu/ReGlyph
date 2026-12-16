# 工作行程與文字處理

[← 回索引](README.md)｜[導讀](guide.md) | [English](en/workers-text.md)

- [`core/src/reglyph_core/text/__init__.py`](#coresrcreglyph_coretext__init__py)
- [`core/src/reglyph_core/text/normalize.py`](#coresrcreglyph_coretextnormalizepy)
- [`core/src/reglyph_core/text/numbers.py`](#coresrcreglyph_coretextnumberspy)
- [`core/src/reglyph_core/text/pattern.py`](#coresrcreglyph_coretextpatternpy)
- [`core/src/reglyph_core/text/regex_worker.py`](#coresrcreglyph_coretextregex_workerpy)
- [`core/src/reglyph_core/text/script.py`](#coresrcreglyph_coretextscriptpy)
- [`core/src/reglyph_core/workers/__init__.py`](#coresrcreglyph_coreworkers__init__py)
- [`core/src/reglyph_core/workers/ocr.py`](#coresrcreglyph_coreworkersocrpy)
- [`core/src/reglyph_core/workers/tile_cache.py`](#coresrcreglyph_coreworkerstile_cachepy)
- [`core/src/reglyph_core/workers/tiles.py`](#coresrcreglyph_coreworkerstilespy)

## core/src/reglyph_core/text/__init__.py

空的套件標記。

原始碼：[core/src/reglyph_core/text/__init__.py](../../core/src/reglyph_core/text/__init__.py)

## core/src/reglyph_core/text/normalize.py

搜尋用正規化：一對一字元對映（不間斷空白、各式連字號、全形），位置不變；只用於比對，不改儲存內容。

原始碼：[core/src/reglyph_core/text/normalize.py](../../core/src/reglyph_core/text/normalize.py)

### `for_matching`

```python
def for_matching(text: str, case_sensitive: bool=False) -> str
```

回傳可比對的字串（預設不分大小寫）。

## core/src/reglyph_core/text/numbers.py

數字編輯模式：沿用原數字的寫法（千分位、小數位、貨幣符號、百分比、負號樣式、全形）；不默默四捨五入。

原始碼：[core/src/reglyph_core/text/numbers.py](../../core/src/reglyph_core/text/numbers.py)

### `class NumberFormat`

數字書寫樣式。

欄位：`grouping`、`decimals`、`prefix`、`suffix`、`negative_parens`、`minus`、`explicit_plus`、`fullwidth`

### `find_number`

```python
def find_number(text: str, index: int) -> tuple[int, int] | None
```

找出涵蓋某位置的數字運算式範圍。

### `parse_format`

```python
def parse_format(original: str) -> tuple[Decimal, NumberFormat] | None
```

解析原字串的值與樣式。

呼叫：`NumberFormat`

### `parse_input`

```python
def parse_input(text: str) -> Decimal | None
```

解析使用者輸入的數值。

### `apply_format`

```python
def apply_format(value: Decimal, fmt: NumberFormat, group_if_unknown: bool=False) -> str
```

以指定樣式寫出數值。

### `reformat`

```python
def reformat(original: str, typed: str) -> str | None
```

把輸入值改寫成原樣式；任一不是數字回 None。

呼叫：`parse_format`、`parse_input`、`apply_format`

## core/src/reglyph_core/text/pattern.py

規則運算式搜尋與取代範本：在正規化後的文字上比對（樣式中的全形括號不論是否跳脫都是字面字元，不是群組；`^` 與 `$` 錨定在一段相連的文字（`editor.Run`））；取代文字中的 `\1`、`\g<n>`、`\g<name>` 以原始文字填入。

原始碼：[core/src/reglyph_core/text/pattern.py](../../core/src/reglyph_core/text/pattern.py)

### `class PatternError`

樣式或取代範本無效。

### `_translate`

```python
def _translate(query: str) -> str
```

把樣式中會被正規化成別的字元的字，改成跳脫後的該字元；跳脫序列（反斜線與下一個字元）視為一體，所以 `\（` 是字面的 `(`。

### `compile_pattern`

```python
def compile_pattern(query: str, case_sensitive: bool) -> re.Pattern
```

編譯用於正規化文字的樣式；會被正規化成別的字元的字，改成跳脫後的字面字元。無效時丟出 `PatternError`。

呼叫：`_translate`、`PatternError`

### `check_template`

```python
def check_template(template: str, rx: re.Pattern) -> None
```

範本引用了樣式沒有的群組，或有多餘的反斜線時，丟出 `PatternError`。

呼叫：`_parts`

### `_parts`

```python
def _parts(template: str, rx: re.Pattern) -> list[str | int]
```

把範本拆成字面文字與群組編號。

### `expand`

```python
def expand(template: str, m: re.Match, original: str) -> str
```

一處符合的取代文字，群組從原始文字切出（沒有參與比對的群組為空字串）。

呼叫：`expand_spans`

### `expand_spans`

```python
def expand_spans(template: str, rx: re.Pattern, spans: list[tuple[int, int]], original: str) -> str
```

以各群組範圍（群組 0 在前）表示一處符合的 `expand`，即另一個行程中的搜尋傳回的形式。

呼叫：`_parts`

## core/src/reglyph_core/text/regex_worker.py

在有時間限制的子行程中做規則運算式搜尋：Python 的 `re` 無法中斷，比對時又持有直譯器鎖，一個無止盡回溯的樣式會讓整個核心卡住。由一個長駐的子行程處理搜尋；逾時或取消時把它結束，下一次搜尋再啟動新的。子行程只做比對；取代文字由持有原始文字的呼叫端展開。子行程即使在搜尋中也不能比核心活得久：`re` 持有直譯器鎖時，子行程裡的監看執行緒無法執行，所以 POSIX 上由 alarm 結束它，Windows 上由 job object 隨核心一起結束它。

原始碼：[core/src/reglyph_core/text/regex_worker.py](../../core/src/reglyph_core/text/regex_worker.py)

### `class RegexTimeout(Exception)`

搜尋超過時間限制（或子行程已結束）。

### `class RegexCancelled(Exception)`

搜尋進行中請求被取消。

### `_serve`

```python
def _serve(conn) -> None
```

子行程的迴圈：每則訊息（樣式原文、旗標、正規化文字、上限、時間預算）做一次搜尋，直到父行程離開；回傳每處符合的文字索引與各群組範圍，略過長度為零的符合，出錯時回報而不結束。POSIX 上以 alarm 結束超過預算的子行程，即使父行程已不在。

### `_kill_with_core`

```python
def _kill_with_core(pid: int) -> None
```

Windows：把子行程放進 job object（只建立一次，設定關閉即結束），它唯一的 handle 由核心持有，所以核心不論怎麼結束，Windows 都會一起結束子行程。呼叫失敗時拋出 `OSError`。

### `class _Worker`

子行程與通往它的管道；一次只做一個搜尋。

#### `_Worker.__init__`

```python
def __init__(self) -> None
```

還沒有子行程：第一次搜尋時才啟動。

#### `_Worker._start`

```python
def _start(self) -> None
```

啟動子行程（spawn），保留管道的父行程端；Windows 上以 `_kill_with_core` 把它綁在核心上（失敗只記錄，搜尋照常）。

呼叫：`_serve`、`_kill_with_core`

#### `_Worker._kill`

```python
def _kill(self) -> None
```

結束子行程並關閉管道。

#### `_Worker.search`

```python
def search(self, src: str, flags: int, texts: list[str], limit: int, timeout: float=TIMEOUT_S, cancelled=None)
```

`src` 在 `texts` 中的符合：`([(文字索引, 群組範圍)], truncated)`。沒有存活的子行程時先啟動，再輪詢結果；取消時結束子行程並丟出 `RegexCancelled`，超過時間限制或子行程結束時丟出 `RegexTimeout`，子行程無法編譯樣式時丟出 `ValueError`。

呼叫：`self._kill`、`self._start`、`RegexCancelled`、`RegexTimeout`

### `search`

```python
def search(src: str, flags: int, texts: list[str], limit: int, timeout: float=TIMEOUT_S, cancelled=None)
```

用模組唯一的 worker 搜尋（`_Worker.search`）。

## core/src/reglyph_core/text/script.py

判斷文字是繁體或簡體，並把另一字體的字標為低信心（附對應字）；不做任何轉換。

原始碼：[core/src/reglyph_core/text/script.py](../../core/src/reglyph_core/text/script.py)

### `_tables`

```python
def _tables() -> tuple[dict[str, list[str]], dict[str, list[str]]]
```

載入繁／簡專用字對照表。

### `char_script`

```python
def char_script(c: str) -> Script
```

單一字屬於哪一種。

呼叫：`_tables`

### `counterparts`

```python
def counterparts(c: str) -> list[str]
```

另一字體的對應字。

呼叫：`_tables`

### `class ScriptTally`

文件層級的繁簡字計數。

欄位：`hant`、`hans`

#### `ScriptTally.add`

```python
def add(self, text: str) -> None
```

累加一段文字。

呼叫：`char_script`

#### `ScriptTally.script`

```python
def script(self) -> Script
```

依比例判定（證據不足或混合回 und）。

### `detect`

```python
def detect(texts: Iterable[str]) -> Script
```

由多段文字判定字體。

呼叫：`ScriptTally`

### `other_script_chars`

```python
def other_script_chars(text: str, script: Script) -> list[int]
```

屬於另一字體的字元索引。

呼叫：`char_script`

### `suspect_chars`

```python
def suspect_chars(text: str, script: Script) -> list[int]
```

應標為可疑的字元索引。

呼叫：`other_script_chars`、`char_script`

## core/src/reglyph_core/workers/__init__.py

空的套件標記。

原始碼：[core/src/reglyph_core/workers/__init__.py](../../core/src/reglyph_core/workers/__init__.py)

## core/src/reglyph_core/workers/ocr.py

OCR 工作行程：每個 worker 載一次模型；渲染指定頁面區域、辨識，座標轉回 PDF user space。

原始碼：[core/src/reglyph_core/workers/ocr.py](../../core/src/reglyph_core/workers/ocr.py)

### `class OcrJob`

一個 OCR 工作的參數。

欄位：`path`、`page`、`rect_mu`、`scale`、`point_mu`

### `init_worker`

```python
def init_worker() -> None
```

worker 初始化：把 stdout 導到 stderr、父行程結束即退出。

呼叫：`server._exit_with_parent`

### `_pipe`

```python
def _pipe()
```

惰性建立 OCR pipeline。

呼叫：`models.find_models`、`pipeline.OcrPipeline`

### `warm`

```python
def warm() -> dict
```

預先載入模型並跑一次小推論。

呼叫：`_pipe`

### `_doc`

```python
def _doc(path: str)
```

worker 內的文件快取（最多 2 份）。

### `_line_at`

```python
def _line_at(quads, pt, slack_px: float=6.0)
```

取包含（或最接近）某點的偵測行。

### `_native_width`

```python
def _native_width(path: str) -> int
```

影像檔原始寬度（快取）。

### `_scale`

```python
def _scale(doc, page, job: OcrJob) -> float
```

決定 OCR 渲染倍率（影像用原生像素，PDF 用 300 dpi）。

呼叫：`_native_width`

### `_image`

```python
def _image(page, scale: float, clip)
```

把頁面區域渲染成 BGR 陣列。

### `seal_check`

```python
def seal_check(job: OcrJob, quad_user: list | None) -> bool
```

判斷點到的內容是否為印章本身。

呼叫：`_doc`、`_scale`、`px`、`seals.seal_content`、`_image`

#### `seal_check.px`

```python
def px(q)
```

user 座標轉像素。

### `run`

```python
def run(job: OcrJob) -> dict
```

執行 OCR 工作並回傳行、字、信心與耗時。

呼叫：`_doc`、`_scale`、`_image`、`_pipe`、`_line_at`、`quad`

#### `run.to_user`

```python
def to_user(p)
```

像素轉 PDF user space。

#### `run.quad`

```python
def quad(q)
```

四邊形轉換。

呼叫：`to_user`

## core/src/reglyph_core/workers/tile_cache.py

有容量上限的圖磚快取目錄，依最近使用時間（mtime）淘汰。

原始碼：[core/src/reglyph_core/workers/tile_cache.py](../../core/src/reglyph_core/workers/tile_cache.py)

### `default_limit`

```python
def default_limit() -> int
```

快取上限（可用環境變數設定）。

### `class TileCache`

圖磚快取。

#### `TileCache.__init__`

```python
def __init__(self, root: Path, limit_bytes: int | None=None, protect=None)
```

建目錄並統計現有大小。

呼叫：`default_limit`、`self._scan_total`

#### `TileCache.total_bytes`

```python
def total_bytes(self) -> int
```

目前大小。

#### `TileCache._files`

```python
def _files(self)
```

走訪快取檔案（不含 .tmp）。

#### `TileCache._scan_total`

```python
def _scan_total(self) -> int
```

計算總大小。

呼叫：`self._files`

#### `TileCache.path`

```python
def path(self, file_name: str) -> Path
```

檔名對應路徑。

#### `TileCache.hit`

```python
def hit(self, file_name: str) -> Path | None
```

命中就更新使用時間並回傳。

#### `TileCache.added`

```python
def added(self, nbytes: int) -> None
```

記入新檔，超限時背景淘汰。

呼叫：`self.evict`

#### `TileCache.evict`

```python
def evict(self, protect: set[str] | None=None) -> int
```

淘汰最舊檔到低水位（開啟中文件最後淘汰）。

呼叫：`self._files`

#### `TileCache.sweep_tmp`

```python
def sweep_tmp(self, older_than_s: float=3600) -> None
```

清掉殘留暫存檔。

## core/src/reglyph_core/workers/tiles.py

圖磚渲染 worker：PyMuPDF 非執行緒安全，各行程自開文件；結果寫到快取目錄，RPC 只回路徑。

原始碼：[core/src/reglyph_core/workers/tiles.py](../../core/src/reglyph_core/workers/tiles.py)

### `class TileSpec`

一塊圖磚的規格。

欄位：`path`、`doc_key`、`page`、`scale`、`tx`、`ty`、`tile_px`、`fmt`、`rev`、`session`

#### `TileSpec.file_name`

```python
def file_name(self) -> str
```

快取檔名（含版次與 session）。

### `_doc`

```python
def _doc(path: str)
```

worker 內文件快取（最多 4 份）。

### `warm`

```python
def warm(path: str) -> int
```

預先開檔。

呼叫：`_doc`

### `encode_png`

```python
def encode_png(pix) -> bytes
```

PNG 編碼（灰階頁面用 8-bit 加快）。

### `render_tile`

```python
def render_tile(spec: TileSpec, cache_dir: str) -> dict
```

渲染一塊圖磚或整頁縮圖，原子寫入。

呼叫：`_doc`、`encode_png`

## core/src/reglyph_core/text/ocr_search.py

在辨識出的一行內搜尋：與原生文字相同的正規化，另外忽略空白；可選擇也比對不確定字元的其他讀法。繁簡不互相轉換。

- `find_spans`：符合的位置，由左到右、不重疊。
- `span_rect`：符合部分的外框；沒有逐字框時依比例取行框。

原始碼：[core/src/reglyph_core/text/ocr_search.py](../../core/src/reglyph_core/text/ocr_search.py)
