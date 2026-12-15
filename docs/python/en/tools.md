# Tools and packaging scripts

[← Index](README.md) | [Guide](guide.md) | [中文](../tools.md)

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

Entry point of the packaged macOS core (started with the bundled CPython by `packaging/macos/reglyph-core.sh`): JSON-RPC sidecar without arguments, command line with a subcommand of `cli.COMMANDS` (find / edit / compare / info / covers / send-behind).

Source: [packaging/reglyph_core_main.py](../../../packaging/reglyph_core_main.py)

## packaging/smoke_sidecar.py

Smoke test of a built sidecar, with every file in a folder whose name holds Chinese characters and a space: open a generated PDF and render a tile; change a number in the native text, Save As, reopen and check; OCR the rendered page as an image, change the number in the image, save a PNG and read it back with OCR; run the command line's `find` and `info`; exit cleanly. Standard library only.

Source: [packaging/smoke_sidecar.py](../../../packaging/smoke_sidecar.py)

### `tiny_pdf`

```python
def tiny_pdf(path: Path, content: bytes=b'BT /F1 24 Tf 72 720 Td (Invoice total 2026) Tj ET') -> None
```

Hand-write a minimal PDF (its content stream can be given).

### `class Core`

Wrapper of the sidecar under test.

#### `Core.__init__`

```python
def __init__(self, exe: Path, env: dict, log: Path)
```

Start the process, log to a file, start the reader thread.

Calls: `self._read`

#### `Core._read`

```python
def _read(self) -> None
```

Put output lines into a queue.

#### `Core.fail`

```python
def fail(self, why: str)
```

Kill the process, print the log tail and fail.

#### `Core.read_until`

```python
def read_until(self, pred, what: str) -> dict
```

Read until a matching message; fail on timeout.

Calls: `self.fail`

#### `Core.call`

```python
def call(self, method: str, **params)
```

Send a JSON-RPC request and return the result.

Calls: `self.read_until`, `self.fail`

### `main`

```python
def main() -> None
```

Run the whole test.

Calls: `tiny_pdf`, `Core`, `descendants`, `alive`, `kill`, `cli`

### `descendants`

```python
def descendants(pid: int) -> set[int]
```

Every process `pid` started, directly or not (the core's workers); PowerShell's `Get-CimInstance` on Windows, `ps` elsewhere.

### `alive`

```python
def alive(pid: int) -> bool
```

Whether the process is still running; on Windows from its exit code through a process handle (`os.kill(pid, 0)` would end the process there).

### `kill`

```python
def kill(pid: int) -> None
```

End a leftover process.

### `cli`

```python
def cli(exe: Path, env: dict, *args: str) -> str
```

Run the packaged command line (with no input); fail on a non-zero exit code, or if it started the sidecar instead of the command. Its output is read back as UTF-8.

## packaging/windows_cross/entry.py

Empty file for py2bin to analyse; real startup is in sitecustomize.py.

Source: [packaging/windows_cross/entry.py](../../../packaging/windows_cross/entry.py)

## packaging/windows_cross/sitecustomize.py

Starts the core in the Windows folder assembled on macOS (ADR 0005): the embedded Python imports this at startup; worker processes stay ordinary Python.

Source: [packaging/windows_cross/sitecustomize.py](../../../packaging/windows_cross/sitecustomize.py)

### `is_worker`

```python
def is_worker(args: list[str]) -> bool
```

Tell from the command line whether this is a worker process.

### `run`

```python
def run(args: list[str]) -> int
```

Run the CLI when the first argument is a subcommand of `cli.COMMANDS`, else the core; print any error and return a code (suggest the VC++ runtime download if missing).

Calls: `cli.main`, `server.main`

## tools/bench.py

Performance benchmark of the core's hot paths (tile rendering, inverse rendering, Chinese and Latin font matching); can store a per-machine baseline; exit 3 if more than 15 % slower.

Source: [tools/bench.py](../../../tools/bench.py)

### `_median_ms`

```python
def _median_ms(f, n: int) -> float
```

Warm up, then median time of several runs.

### `bench_tile`

```python
def bench_tile(work: Path) -> float
```

Time tile rendering.

Calls: `_median_ms`, `once`

#### `bench_tile.once`

```python
def once()
```

Render a tile at a new revision.

Calls: `tiles.render_tile`, `tiles.TileSpec`

### `_scene`

```python
def _scene(truth: RenderParams, at=(30.3, 72.6), text: str=TEXT)
```

Synthesise a noisy line image with character boxes.

Calls: `text_renderer.render`, `text_renderer.composite`

### `bench_fit`

```python
def bench_fit() -> float
```

Time inverse rendering.

Calls: `text_renderer.RenderParams`, `text_renderer.FaceRef`, `_scene`, `_median_ms`, `inverse.fit`

### `bench_match`

```python
def bench_match(work: Path) -> tuple[float, float]
```

Time font matching.

Calls: `index.FontIndex`, `_scene`, `text_renderer.RenderParams`, `text_renderer.FaceRef`, `match.CharBox`, `_median_ms`, `match.match`

### `main`

```python
def main() -> int
```

Run, compare with the baseline, print.

Calls: `bench_match`, `bench_tile`, `bench_fit`, `server.default_cache_dir`

## tools/check_local_paths.py

Fails if files to be published name the build machine's home or project folder; looks inside folders, zip and tar.gz.

Source: [tools/check_local_paths.py](../../../tools/check_local_paths.py)

### `private_folders`

```python
def private_folders() -> list[str]
```

Private paths to look for (generic build accounts excluded).

### `needles`

```python
def needles(folders: list[str]) -> list[bytes]
```

Byte forms of the paths.

### `_scan`

```python
def _scan(name: str, data: bytes, wanted: list[bytes])
```

Recursively check one file's content.

### `find`

```python
def find(paths: list[str], folders: list[str]) -> list[str]
```

Check several paths and return hits.

Calls: `needles`, `_scan`

### `main`

```python
def main() -> int
```

Command-line entry.

Calls: `private_folders`, `find`

## tools/convert_models/convert.py

Build time: download PP-OCRv5 Paddle models and convert to ONNX, writing a manifest (source, revision, SHA-256, licence).

Source: [tools/convert_models/convert.py](../../../tools/convert_models/convert.py)

### `sha256`

```python
def sha256(p: Path) -> str
```

File hash.

### `fetch_json`

```python
def fetch_json(url: str) -> dict
```

Download JSON.

### `download`

```python
def download(name: str) -> tuple[Path, str]
```

Download a model's files at a fixed revision.

Calls: `fetch_json`

### `convert`

```python
def convert(name: str, src: Path) -> Path
```

Convert with paddle2onnx.

### `main`

```python
def main() -> None
```

Download, convert and record each model.

Calls: `download`, `convert`, `sha256`

## tools/convert_models/verify.py

Script (no functions): compares Paddle and ONNX outputs on random inputs.

Source: [tools/convert_models/verify.py](../../../tools/convert_models/verify.py)

## tools/fetch_fonts.py

Downloads the open-licensed bundled fonts into `fonts/bundled/`, verified against SHA-256 pinned in the manifest.

Source: [tools/fetch_fonts.py](../../../tools/fetch_fonts.py)

### `_ok`

```python
def _ok(path: Path, sha: str) -> bool
```

File exists with the right hash.

### `_download`

```python
def _download(url: str, sha: str) -> bytes
```

Download and verify.

### `_write`

```python
def _write(name: str, data: bytes, sha: str) -> None
```

Verify and write atomically.

### `fetch`

```python
def fetch() -> None
```

Fetch all fonts in the manifest (including archive members).

Calls: `_ok`, `_download`, `_write`

## tools/fetch_vc_runtime.py

Takes the VC++ runtime DLLs out of Microsoft's redistributable (installer never run, hashes pinned) for the Windows folder built on macOS.

Source: [tools/fetch_vc_runtime.py](../../../tools/fetch_vc_runtime.py)

### `_sha`

```python
def _sha(data: bytes) -> str
```

Data hash.

### `cabinets`

```python
def cabinets(data: bytes)
```

Find all cabinets inside the installer.

### `unpack`

```python
def unpack(cab: bytes, into: Path) -> None
```

Unpack a cabinet with bsdtar.

### `extract`

```python
def extract(installer: bytes, dest: Path) -> None
```

Extract the wanted DLLs and licence and verify them.

Calls: `cabinets`, `unpack`, `_sha`

### `installer`

```python
def installer(cache: Path) -> bytes
```

Get the installer (cache or download, verified).

Calls: `_sha`

### `main`

```python
def main() -> None
```

Command-line entry.

Calls: `extract`, `installer`

## tools/gen_script_tables/gen_script_tables.py

Generates `script_tables.json` (Traditional-only / Simplified-only characters) from OpenCC data; for detection only, never conversion.

Source: [tools/gen_script_tables/gen_script_tables.py](../../../tools/gen_script_tables/gen_script_tables.py)

### `_dictionary`

```python
def _dictionary(name: str) -> dict[str, list[str]]
```

Export an OpenCC dictionary to a dict.

### `main`

```python
def main() -> None
```

Drop characters valid in both scripts and write the file.

Calls: `_dictionary`

## tools/gen_testset/gen_dataset.py

Generates the phase 10 synthetic test dataset (scan lines, native PDFs, ideal edited results and annotations).

Source: [tools/gen_testset/gen_dataset.py](../../../tools/gen_testset/gen_dataset.py)

### `_number`

```python
def _number(rng: random.Random) -> str
```

Random number string.

### `line_text`

```python
def line_text(kind: str, rng: random.Random) -> str
```

Compose a line of a given kind.

Calls: `_number`

### `_ps_name`

```python
def _ps_name(path: Path, index: int) -> tuple[str, str]
```

Read font names.

### `edit_text`

```python
def edit_text(text: str, words: list[str]) -> tuple[str, list[int]] | None
```

Deterministic simulated edit (change the last number or swap a word).

### `scan_sample`

```python
def scan_sample(text: str, face: FaceRef, size_pt: float, dpi: int, rng: random.Random, script: str, edited: str | None=None)
```

One degraded scan line (and its edited version) with annotation.

Calls: `text_renderer.RenderParams`, `text_renderer.render`, `text_renderer.composite`, `boxes`

#### `scan_sample.boxes`

```python
def boxes(t: str, rr) -> list
```

Character boxes.

### `gen_scans`

```python
def gen_scans(out: Path, n: int, rng: random.Random) -> list[dict]
```

Generate all scan samples.

Calls: `line_text`, `text_renderer.FaceRef`, `edit_text`, `scan_sample`, `_ps_name`

### `_subset`

```python
def _subset(src: Path, text: str, dst: Path) -> Path
```

Subset a font with fontTools.

### `gen_native`

```python
def gen_native(out: Path, rng: random.Random) -> list[dict]
```

Generate native PDFs with bookmarks, links, images and a rotated page.

Calls: `line_text`, `_subset`

### `main`

```python
def main() -> int
```

Command-line entry.

Calls: `gen_scans`, `gen_native`

## tools/gen_testset/gen_spike_a.py

Synthetic PDFs for Spike A: same content, two embedding styles (TrueType simple font, CFF Identity-H), deliberately without the digit 9.

Source: [tools/gen_testset/gen_spike_a.py](../../../tools/gen_testset/gen_spike_a.py)

### `class Line`

A line of text and its position.

Fields: `text`, `x`, `y`, `size`, `font`

### `page_lines`

```python
def page_lines(page_no: int) -> list[Line]
```

Content of a page.

Calls: `Line`

### `make_png`

```python
def make_png() -> bytes
```

Make a test image.

### `gen_truetype_simple`

```python
def gen_truetype_simple(path: Path, font_dir: Path) -> dict
```

Generate with ReportLab.

Calls: `make_png`, `page_lines`, `annotate`

### `gen_cff_identity_h`

```python
def gen_cff_identity_h(path: Path, font_dir: Path) -> dict
```

Generate with PyMuPDF.

Calls: `page_lines`, `subset_otf`, `make_png`, `annotate`

### `subset_otf`

```python
def subset_otf(src: Path, text: str, dst: Path) -> Path
```

Subset an OTF.

### `annotate`

```python
def annotate(ln: Line, font_name: str, advance) -> dict
```

Per-character annotation.

### `generate`

```python
def generate(out_dir: Path, font_dir: Path=Path(DEFAULT_FONT_DIR)) -> dict[str, Path]
```

Produce both PDFs and JSON.

Calls: `gen_truetype_simple`, `gen_cff_identity_h`

### `main`

```python
def main() -> None
```

Command-line entry.

Calls: `generate`

## tools/gen_testset/gen_spike_b.py

300-page synthetic PDF for Spike B (text, tables, vector chart, images).

Source: [tools/gen_testset/gen_spike_b.py](../../../tools/gen_testset/gen_spike_b.py)

### `sentence`

```python
def sentence(rng: random.Random) -> str
```

Random sentence.

### `photo`

```python
def photo(rng: random.Random) -> bytes
```

Photo-like JPEG.

### `generate`

```python
def generate(out: Path, pages: int=300, seed: int=7) -> Path
```

Produce the PDF.

Calls: `photo`, `sentence`

### `main`

```python
def main() -> None
```

Command-line entry.

Calls: `generate`

## tools/gen_testset/gen_spike_c.py

Synthetic text line images for Spike C (Traditional / Simplified, several fonts and dpi, optionally degraded) for OCR accuracy.

Source: [tools/gen_testset/gen_spike_c.py](../../../tools/gen_testset/gen_spike_c.py)

### `make_line`

```python
def make_line(rng: random.Random) -> str
```

Compose a random line.

### `covers`

```python
def covers(font_path: Path, index: int, text: str) -> bool
```

Whether a font covers a text.

### `render`

```python
def render(text: str, font_path: Path, index: int, px: int, rng: random.Random, degrade: bool)
```

Draw a line with Pillow, optionally degraded.

### `generate`

```python
def generate(out: Path, lines: int=60, seed: int=3) -> Path
```

Produce images and labels.json.

Calls: `make_line`, `covers`, `render`

### `main`

```python
def main() -> None
```

Command-line entry.

Calls: `generate`

## tools/gen_testset/gen_spike_d.py

Synthetic scanned pages with ground truth for Spike D: a Traditional Chinese quote (table, seal), an English letter (logo), a payment notice on patterned paper.

Source: [tools/gen_testset/gen_spike_d.py](../../../tools/gen_testset/gen_spike_d.py)

### `class Page`

A synthetic page: draws text, rules and seals, and records each line's ground truth.

### `degrade`

```python
def degrade(img: np.ndarray, rng: random.Random, angle: float) -> np.ndarray
```

Degrade like a scan: tilt, blur, grain.

### `quote`

```python
def quote(dpi: int) -> Page
```

Traditional Chinese quote: title, table, a red seal over text.

### `letter`

```python
def letter(dpi: int) -> Page
```

English letter: Times / Helvetica and a coloured logo.

### `textured`

```python
def textured(dpi: int) -> Page
```

Payment notice in blue Song / Kai on patterned paper.

### `main`

```python
def main() -> int
```

Command-line entry: writes the images and their ground-truth JSON.

Calls: `quote`, `letter`, `textured`, `degrade`

## tools/license_audit.py

License audit and SBOM: collects shipped Python, Rust, JS and model components, checks AGPL-3.0 compatibility and produces third-party license texts.

Source: [tools/license_audit.py](../../../tools/license_audit.py)

### `spdx_ok`

```python
def spdx_ok(expr: str) -> bool
```

Evaluate whether an SPDX expression is acceptable.

Calls: `or_expr`

#### `spdx_ok.peek`

```python
def peek()
```

Look at the next token.

#### `spdx_ok.take`

```python
def take()
```

Take a token.

#### `spdx_ok.primary`

```python
def primary() -> bool
```

Parse a single license or parentheses (including WITH).

Calls: `take`, `or_expr`, `peek`

#### `spdx_ok.and_expr`

```python
def and_expr() -> bool
```

Parse AND.

Calls: `primary`, `peek`, `take`

#### `spdx_ok.or_expr`

```python
def or_expr() -> bool
```

Parse OR.

Calls: `and_expr`, `peek`, `take`

### `_run`

```python
def _run(cmd: list[str], cwd: Path) -> str
```

Run an external command.

### `python_components`

```python
def python_components() -> list[dict]
```

Python runtime dependencies and licenses.

Calls: `_run`

### `host_triple`

```python
def host_triple() -> str
```

This machine's Rust target.

Calls: `_run`

### `rust_components`

```python
def rust_components(target: str) -> list[dict]
```

Shipped Rust crates.

Calls: `_run`

### `js_components`

```python
def js_components() -> list[dict]
```

UI production dependencies.

Calls: `_run`

### `model_components`

```python
def model_components() -> list[dict]
```

OCR models.

### `audit`

```python
def audit(comps: list[dict], overrides: dict) -> list[str]
```

Apply overrides and report incompatible items.

Calls: `spdx_ok`

### `_standard_texts`

```python
def _standard_texts(comps: list[dict]) -> dict[str, str]
```

Collect full text per SPDX id.

### `notices`

```python
def notices(comps: list[dict], version: str) -> str
```

Build THIRD_PARTY_LICENSES.txt.

Calls: `_standard_texts`

### `sbom`

```python
def sbom(comps: list[dict], version: str) -> dict
```

Build a CycloneDX SBOM.

Calls: `comp`

#### `sbom.comp`

```python
def comp(c)
```

One component entry.

### `main`

```python
def main() -> int
```

Command-line entry.

Calls: `python_components`, `rust_components`, `host_triple`, `js_components`, `model_components`, `audit`, `sbom`, `notices`

## tools/updater_manifest.py

Writes the update manifest latest.json (download URL and signature per platform).

Source: [tools/updater_manifest.py](../../../tools/updater_manifest.py)

### `add`

```python
def add(manifest: dict, version: str, platform: str, asset: str, signature: str, repo: str, notes: str | None=None) -> dict
```

Add or replace a platform entry.

### `main`

```python
def main() -> int
```

Command-line entry.

Calls: `add`

## tools/version.py

One version number for the whole project: check consistency or write it everywhere.

Source: [tools/version.py](../../../tools/version.py)

### `read`

```python
def read() -> dict[str, str | None]
```

Read the version in each place.

### `write`

```python
def write(version: str) -> None
```

Write a new version.

### `main`

```python
def main() -> int
```

Command-line entry.

Calls: `write`, `read`
