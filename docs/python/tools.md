# 工具與打包腳本

[← 回索引](README.md)｜[導讀](guide.md) | [English](en/tools.md)

- [`packaging/reglyph_core_main.py`](#packagingreglyph_core_mainpy)
- [`packaging/smoke_sidecar.py`](#packagingsmoke_sidecarpy)
- [`packaging/windows_cross/entry.py`](#packagingwindows_crossentrypy)
- [`packaging/windows_cross/sitecustomize.py`](#packagingwindows_crosssitecustomizepy)
- [`tools/bench.py`](#toolsbenchpy)
- [`tools/check_local_paths.py`](#toolscheck_local_pathspy)
- [`tools/convert_models/convert.py`](#toolsconvert_modelsconvertpy)
- [`tools/convert_models/verify.py`](#toolsconvert_modelsverifypy)
- [`tools/fetch_fonts.py`](#toolsfetch_fontspy)
- [`tools/fetch_vc_runtime.py`](#toolsfetch_vc_runtimepy)
- [`tools/gen_script_tables/gen_script_tables.py`](#toolsgen_script_tablesgen_script_tablespy)
- [`tools/gen_testset/gen_dataset.py`](#toolsgen_testsetgen_datasetpy)
- [`tools/gen_testset/gen_spike_a.py`](#toolsgen_testsetgen_spike_apy)
- [`tools/gen_testset/gen_spike_b.py`](#toolsgen_testsetgen_spike_bpy)
- [`tools/gen_testset/gen_spike_c.py`](#toolsgen_testsetgen_spike_cpy)
- [`tools/gen_testset/gen_spike_d.py`](#toolsgen_testsetgen_spike_dpy)
- [`tools/license_audit.py`](#toolslicense_auditpy)
- [`tools/updater_manifest.py`](#toolsupdater_manifestpy)
- [`tools/version.py`](#toolsversionpy)

## packaging/reglyph_core_main.py

macOS 打包版 core 的進入點（由 `packaging/macos/reglyph-core.sh` 以內附的 CPython 啟動）：無參數是 JSON-RPC sidecar，帶 `cli.COMMANDS` 中的子命令（find／edit／compare／info／covers／send-behind）是命令列工具。

原始碼：[packaging/reglyph_core_main.py](../../packaging/reglyph_core_main.py)

## packaging/smoke_sidecar.py

建好的 sidecar 冒煙測試，所有檔案放在中文名稱、含空格的資料夾：開一個產生的 PDF 並渲染圖磚；改原生文字的數字、另存、重開確認；把渲染的頁面當圖片做 OCR、改圖中的數字、存成 PNG 再以 OCR 讀回；執行命令列 `find` 與 `info`；正常結束。只用標準函式庫。

原始碼：[packaging/smoke_sidecar.py](../../packaging/smoke_sidecar.py)

### `tiny_pdf`

```python
def tiny_pdf(path: Path, content: bytes=b'BT /F1 24 Tf 72 720 Td (Invoice total 2026) Tj ET') -> None
```

手寫一個最小 PDF（可指定內容串流）。

### `class Core`

受測 sidecar 行程包裝。

#### `Core.__init__`

```python
def __init__(self, exe: Path, env: dict, log: Path)
```

啟動行程、log 寫檔、開讀取執行緒。

呼叫：`self._read`

#### `Core._read`

```python
def _read(self) -> None
```

把輸出行放入佇列。

#### `Core.fail`

```python
def fail(self, why: str)
```

結束行程並印 log 尾端後失敗。

#### `Core.read_until`

```python
def read_until(self, pred, what: str) -> dict
```

讀到符合條件的訊息，逾時即失敗。

呼叫：`self.fail`

#### `Core.call`

```python
def call(self, method: str, **params)
```

送 JSON-RPC 請求並取結果。

呼叫：`self.read_until`、`self.fail`

### `main`

```python
def main() -> None
```

執行整個測試流程。

呼叫：`tiny_pdf`、`Core`、`descendants`、`alive`、`kill`、`cli`

### `descendants`

```python
def descendants(pid: int) -> set[int]
```

列出 `pid` 直接或間接啟動的所有行程（即 core 的工作程序）；Windows 用 PowerShell 的 `Get-CimInstance`，其他系統用 `ps`。

### `alive`

```python
def alive(pid: int) -> bool
```

行程是否還在；Windows 用行程 handle 查結束碼（`os.kill(pid, 0)` 在 Windows 會結束該行程）。

### `kill`

```python
def kill(pid: int) -> None
```

結束殘留的行程。

### `cli`

```python
def cli(exe: Path, env: dict, *args: str) -> str
```

執行打包好的命令列（不給輸入），結束碼不是 0，或啟動的是 sidecar 而不是命令，就失敗；輸出以 UTF-8 讀回。

## packaging/windows_cross/entry.py

空檔：供 py2bin 分析用；實際啟動由 sitecustomize.py 負責。

原始碼：[packaging/windows_cross/entry.py](../../packaging/windows_cross/entry.py)

## packaging/windows_cross/sitecustomize.py

在 macOS 組出的 Windows 資料夾中啟動 core（ADR 0005）：嵌入式 Python 啟動時匯入此檔；worker 行程則照常當一般 Python。

原始碼：[packaging/windows_cross/sitecustomize.py](../../packaging/windows_cross/sitecustomize.py)

### `is_worker`

```python
def is_worker(args: list[str]) -> bool
```

由命令列判斷是否 worker 行程。

### `run`

```python
def run(args: list[str]) -> int
```

第一個參數是 `cli.COMMANDS` 中的子命令就執行 CLI，否則執行 core；任何錯誤都印出並回傳碼（缺 VC++ 執行庫時提示下載）。

呼叫：`cli.main`、`server.main`

## tools/bench.py

core 熱點效能基準（圖磚、反向渲染、中文與拉丁字型比對）；可存本機基準，慢超過 15% 回傳 3。

原始碼：[tools/bench.py](../../tools/bench.py)

### `_median_ms`

```python
def _median_ms(f, n: int) -> float
```

暖身後取多次中位數耗時。

### `bench_tile`

```python
def bench_tile(work: Path) -> float
```

量圖磚渲染。

呼叫：`_median_ms`、`once`

#### `bench_tile.once`

```python
def once()
```

渲染一塊新版次圖磚。

呼叫：`tiles.render_tile`、`tiles.TileSpec`

### `_scene`

```python
def _scene(truth: RenderParams, at=(30.3, 72.6), text: str=TEXT)
```

合成含雜訊的一行影像與字框。

呼叫：`text_renderer.render`、`text_renderer.composite`

### `bench_fit`

```python
def bench_fit() -> float
```

量反向渲染。

呼叫：`text_renderer.RenderParams`、`text_renderer.FaceRef`、`_scene`、`_median_ms`、`inverse.fit`

### `bench_match`

```python
def bench_match(work: Path) -> tuple[float, float]
```

量字型比對。

呼叫：`index.FontIndex`、`_scene`、`text_renderer.RenderParams`、`text_renderer.FaceRef`、`match.CharBox`、`_median_ms`、`match.match`

### `main`

```python
def main() -> int
```

執行、比較基準、輸出。

呼叫：`bench_match`、`bench_tile`、`bench_fit`、`server.default_cache_dir`

## tools/check_local_paths.py

發佈檔若含建置機器的家目錄或專案路徑就失敗；會看資料夾、zip 與 tar.gz 內部。

原始碼：[tools/check_local_paths.py](../../tools/check_local_paths.py)

### `private_folders`

```python
def private_folders() -> list[str]
```

要查的私人路徑（排除通用建置帳號）。

### `needles`

```python
def needles(folders: list[str]) -> list[bytes]
```

路徑的各種位元組寫法。

### `_scan`

```python
def _scan(name: str, data: bytes, wanted: list[bytes])
```

遞迴檢查一個檔案內容。

### `find`

```python
def find(paths: list[str], folders: list[str]) -> list[str]
```

檢查多個路徑，回傳命中清單。

呼叫：`needles`、`_scan`

### `main`

```python
def main() -> int
```

命令列進入點。

呼叫：`private_folders`、`find`

## tools/convert_models/convert.py

建置期：下載 PP-OCRv5 Paddle 模型並轉 ONNX，寫入 manifest（來源、版本、SHA-256、授權）。

原始碼：[tools/convert_models/convert.py](../../tools/convert_models/convert.py)

### `sha256`

```python
def sha256(p: Path) -> str
```

檔案雜湊。

### `fetch_json`

```python
def fetch_json(url: str) -> dict
```

下載 JSON。

### `download`

```python
def download(name: str) -> tuple[Path, str]
```

下載某模型固定 revision 的檔案。

呼叫：`fetch_json`

### `convert`

```python
def convert(name: str, src: Path) -> Path
```

paddle2onnx 轉換。

### `main`

```python
def main() -> None
```

逐一下載、轉換、記錄。

呼叫：`download`、`convert`、`sha256`

## tools/convert_models/verify.py

腳本（無函式）：用隨機輸入比較 Paddle 與 ONNX 輸出差異。

原始碼：[tools/convert_models/verify.py](../../tools/convert_models/verify.py)

## tools/fetch_fonts.py

下載隨程式附帶的開放授權字型到 `fonts/bundled/`，依 manifest 固定的 SHA-256 驗證。

原始碼：[tools/fetch_fonts.py](../../tools/fetch_fonts.py)

### `_ok`

```python
def _ok(path: Path, sha: str) -> bool
```

檔案存在且雜湊正確。

### `_download`

```python
def _download(url: str, sha: str) -> bytes
```

下載並驗證。

### `_write`

```python
def _write(name: str, data: bytes, sha: str) -> None
```

驗證後原子寫入。

### `fetch`

```python
def fetch() -> None
```

依 manifest 取得所有字型（含從壓縮包取成員）。

呼叫：`_ok`、`_download`、`_write`

## tools/fetch_vc_runtime.py

從微軟可轉散發安裝檔取出 VC++ 執行庫 DLL（不執行安裝檔，雜湊固定），供 macOS 組 Windows 版。

原始碼：[tools/fetch_vc_runtime.py](../../tools/fetch_vc_runtime.py)

### `_sha`

```python
def _sha(data: bytes) -> str
```

資料雜湊。

### `cabinets`

```python
def cabinets(data: bytes)
```

找出安裝檔內所有 cabinet。

### `unpack`

```python
def unpack(cab: bytes, into: Path) -> None
```

用 bsdtar 解開 cabinet。

### `extract`

```python
def extract(installer: bytes, dest: Path) -> None
```

取出指定 DLL 與授權檔並驗證。

呼叫：`cabinets`、`unpack`、`_sha`

### `installer`

```python
def installer(cache: Path) -> bytes
```

取得安裝檔（快取或下載並驗證）。

呼叫：`_sha`

### `main`

```python
def main() -> None
```

命令列進入點。

呼叫：`extract`、`installer`

## tools/gen_script_tables/gen_script_tables.py

由 OpenCC 字表產生繁／簡專用字對照 `script_tables.json`（只用於偵測，不轉換）。

原始碼：[tools/gen_script_tables/gen_script_tables.py](../../tools/gen_script_tables/gen_script_tables.py)

### `_dictionary`

```python
def _dictionary(name: str) -> dict[str, list[str]]
```

匯出 OpenCC 字典為 dict。

### `main`

```python
def main() -> None
```

篩掉兩邊通用字後寫檔。

呼叫：`_dictionary`

## tools/gen_testset/gen_dataset.py

產生第 10 階段合成測試資料集（掃描行、原生 PDF、理想編輯結果與標註）。

原始碼：[tools/gen_testset/gen_dataset.py](../../tools/gen_testset/gen_dataset.py)

### `_number`

```python
def _number(rng: random.Random) -> str
```

隨機數字字串。

### `line_text`

```python
def line_text(kind: str, rng: random.Random) -> str
```

依類型組一行文字。

呼叫：`_number`

### `_ps_name`

```python
def _ps_name(path: Path, index: int) -> tuple[str, str]
```

讀字型名稱。

### `edit_text`

```python
def edit_text(text: str, words: list[str]) -> tuple[str, list[int]] | None
```

決定性的模擬編輯（改最後一個數字或換一個詞）。

### `scan_sample`

```python
def scan_sample(text: str, face: FaceRef, size_pt: float, dpi: int, rng: random.Random, script: str, edited: str | None=None)
```

產生一張劣化掃描行（及其編輯版）與標註。

呼叫：`text_renderer.RenderParams`、`text_renderer.render`、`text_renderer.composite`、`boxes`

#### `scan_sample.boxes`

```python
def boxes(t: str, rr) -> list
```

逐字框。

### `gen_scans`

```python
def gen_scans(out: Path, n: int, rng: random.Random) -> list[dict]
```

產生所有掃描樣本。

呼叫：`line_text`、`text_renderer.FaceRef`、`edit_text`、`scan_sample`、`_ps_name`

### `_subset`

```python
def _subset(src: Path, text: str, dst: Path) -> Path
```

用 fontTools 子集化字型。

### `gen_native`

```python
def gen_native(out: Path, rng: random.Random) -> list[dict]
```

產生含書籤、連結、圖片、旋轉頁的原生 PDF。

呼叫：`line_text`、`_subset`

### `main`

```python
def main() -> int
```

命令列進入點。

呼叫：`gen_scans`、`gen_native`

## tools/gen_testset/gen_spike_a.py

Spike A 用合成 PDF：同內容兩種字型嵌入方式（TrueType 簡單字型、CFF Identity-H），刻意不含數字 9。

原始碼：[tools/gen_testset/gen_spike_a.py](../../tools/gen_testset/gen_spike_a.py)

### `class Line`

一行文字與位置。

欄位：`text`、`x`、`y`、`size`、`font`

### `page_lines`

```python
def page_lines(page_no: int) -> list[Line]
```

某頁的內容。

呼叫：`Line`

### `make_png`

```python
def make_png() -> bytes
```

產生測試圖片。

### `gen_truetype_simple`

```python
def gen_truetype_simple(path: Path, font_dir: Path) -> dict
```

用 ReportLab 產生。

呼叫：`make_png`、`page_lines`、`annotate`

### `gen_cff_identity_h`

```python
def gen_cff_identity_h(path: Path, font_dir: Path) -> dict
```

用 PyMuPDF 產生。

呼叫：`page_lines`、`subset_otf`、`make_png`、`annotate`

### `subset_otf`

```python
def subset_otf(src: Path, text: str, dst: Path) -> Path
```

子集化 OTF。

### `annotate`

```python
def annotate(ln: Line, font_name: str, advance) -> dict
```

產生逐字標註。

### `generate`

```python
def generate(out_dir: Path, font_dir: Path=Path(DEFAULT_FONT_DIR)) -> dict[str, Path]
```

產生兩份 PDF 與 JSON。

呼叫：`gen_truetype_simple`、`gen_cff_identity_h`

### `main`

```python
def main() -> None
```

命令列進入點。

呼叫：`generate`

## tools/gen_testset/gen_spike_b.py

Spike B 用 300 頁合成 PDF（文字、表格、向量圖、圖片）。

原始碼：[tools/gen_testset/gen_spike_b.py](../../tools/gen_testset/gen_spike_b.py)

### `sentence`

```python
def sentence(rng: random.Random) -> str
```

隨機句子。

### `photo`

```python
def photo(rng: random.Random) -> bytes
```

產生類照片 JPEG。

### `generate`

```python
def generate(out: Path, pages: int=300, seed: int=7) -> Path
```

產生 PDF。

呼叫：`photo`、`sentence`

### `main`

```python
def main() -> None
```

命令列進入點。

呼叫：`generate`

## tools/gen_testset/gen_spike_c.py

Spike C 用合成文字行影像（繁／簡、多字型、多 dpi、可劣化），供 OCR 準確度測試。

原始碼：[tools/gen_testset/gen_spike_c.py](../../tools/gen_testset/gen_spike_c.py)

### `make_line`

```python
def make_line(rng: random.Random) -> str
```

隨機組行。

### `covers`

```python
def covers(font_path: Path, index: int, text: str) -> bool
```

字型是否涵蓋文字。

### `render`

```python
def render(text: str, font_path: Path, index: int, px: int, rng: random.Random, degrade: bool)
```

用 Pillow 畫一行並可選劣化。

### `generate`

```python
def generate(out: Path, lines: int=60, seed: int=3) -> Path
```

產生影像與 labels.json。

呼叫：`make_line`、`covers`、`render`

### `main`

```python
def main() -> None
```

命令列進入點。

呼叫：`generate`

## tools/gen_testset/gen_spike_d.py

Spike D 用合成掃描頁與標準答案：繁中報價單（表格、印章）、英文信（標誌）、花紋紙上的繳費通知。

原始碼：[tools/gen_testset/gen_spike_d.py](../../tools/gen_testset/gen_spike_d.py)

### `class Page`

合成頁：畫文字、表格線與印章，並記下每行的標準答案。

### `degrade`

```python
def degrade(img: np.ndarray, rng: random.Random, angle: float) -> np.ndarray
```

像掃描一樣劣化：傾斜、模糊、雜訊。

### `quote`

```python
def quote(dpi: int) -> Page
```

繁中報價單：標題、表格、壓在文字上的紅色印章。

### `letter`

```python
def letter(dpi: int) -> Page
```

英文信：Times／Helvetica 與彩色標誌。

### `textured`

```python
def textured(dpi: int) -> Page
```

花紋紙上的藍色宋體／楷體繳費通知。

### `main`

```python
def main() -> int
```

命令列進入點：寫出影像與標準答案 JSON。

呼叫：`quote`、`letter`、`textured`、`degrade`

## tools/license_audit.py

授權稽核與 SBOM：收集 Python、Rust、JS、模型等出貨元件，檢查是否與 AGPL-3.0 相容，並產生第三方授權文字。

原始碼：[tools/license_audit.py](../../tools/license_audit.py)

### `spdx_ok`

```python
def spdx_ok(expr: str) -> bool
```

評估 SPDX 運算式是否可接受。

呼叫：`or_expr`

#### `spdx_ok.peek`

```python
def peek()
```

看下一個 token。

#### `spdx_ok.take`

```python
def take()
```

取 token。

#### `spdx_ok.primary`

```python
def primary() -> bool
```

解析單一授權或括號（含 WITH）。

呼叫：`take`、`or_expr`、`peek`

#### `spdx_ok.and_expr`

```python
def and_expr() -> bool
```

解析 AND。

呼叫：`primary`、`peek`、`take`

#### `spdx_ok.or_expr`

```python
def or_expr() -> bool
```

解析 OR。

呼叫：`and_expr`、`peek`、`take`

### `_run`

```python
def _run(cmd: list[str], cwd: Path) -> str
```

執行外部指令。

### `python_components`

```python
def python_components() -> list[dict]
```

列出 Python 執行期相依與授權。

呼叫：`_run`

### `host_triple`

```python
def host_triple() -> str
```

本機 Rust target。

呼叫：`_run`

### `rust_components`

```python
def rust_components(target: str) -> list[dict]
```

列出出貨的 Rust crate。

呼叫：`_run`

### `js_components`

```python
def js_components() -> list[dict]
```

列出 UI 的正式相依。

呼叫：`_run`

### `model_components`

```python
def model_components() -> list[dict]
```

列出 OCR 模型。

### `audit`

```python
def audit(comps: list[dict], overrides: dict) -> list[str]
```

套用覆寫並回報不相容項目。

呼叫：`spdx_ok`

### `_standard_texts`

```python
def _standard_texts(comps: list[dict]) -> dict[str, str]
```

收集各 SPDX 授權全文。

### `notices`

```python
def notices(comps: list[dict], version: str) -> str
```

產生 THIRD_PARTY_LICENSES.txt。

呼叫：`_standard_texts`

### `sbom`

```python
def sbom(comps: list[dict], version: str) -> dict
```

產生 CycloneDX SBOM。

呼叫：`comp`

#### `sbom.comp`

```python
def comp(c)
```

單一元件條目。

### `main`

```python
def main() -> int
```

命令列進入點。

呼叫：`python_components`、`rust_components`、`host_triple`、`js_components`、`model_components`、`audit`、`sbom`、`notices`

## tools/updater_manifest.py

寫更新清單 latest.json（每平台一筆下載網址與簽章）。

原始碼：[tools/updater_manifest.py](../../tools/updater_manifest.py)

### `add`

```python
def add(manifest: dict, version: str, platform: str, asset: str, signature: str, repo: str, notes: str | None=None) -> dict
```

加入或取代某平台條目。

### `main`

```python
def main() -> int
```

命令列進入點。

呼叫：`add`

## tools/version.py

全專案單一版本號：檢查一致或一次寫入所有檔案。

原始碼：[tools/version.py](../../tools/version.py)

### `read`

```python
def read() -> dict[str, str | None]
```

讀各處版本號。

### `write`

```python
def write(version: str) -> None
```

寫入新版本號。

### `main`

```python
def main() -> int
```

命令列進入點。

呼叫：`write`、`read`
