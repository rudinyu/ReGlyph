# Worker processes and text handling

[← Index](README.md) | [Guide](guide.md) | [中文](../workers-text.md)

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

Empty package marker.

Source: [core/src/reglyph_core/text/__init__.py](../../../core/src/reglyph_core/text/__init__.py)

## core/src/reglyph_core/text/normalize.py

Search normalisation: one-to-one character mapping (non-breaking space, hyphen variants, full-width), positions unchanged; used for matching only, never changes stored content.

Source: [core/src/reglyph_core/text/normalize.py](../../../core/src/reglyph_core/text/normalize.py)

### `for_matching`

```python
def for_matching(text: str, case_sensitive: bool=False) -> str
```

Return the comparable string (case-insensitive by default).

## core/src/reglyph_core/text/numbers.py

Number edit mode: keeps how the original number is written (thousands separators, decimals, currency, percent, negative style, full-width); never rounds silently.

Source: [core/src/reglyph_core/text/numbers.py](../../../core/src/reglyph_core/text/numbers.py)

### `class NumberFormat`

How a number is written.

Fields: `grouping`, `decimals`, `prefix`, `suffix`, `negative_parens`, `minus`, `explicit_plus`, `fullwidth`

### `find_number`

```python
def find_number(text: str, index: int) -> tuple[int, int] | None
```

Range of the number expression covering a position.

### `parse_format`

```python
def parse_format(original: str) -> tuple[Decimal, NumberFormat] | None
```

Parse value and style of the original string.

Calls: `NumberFormat`

### `parse_input`

```python
def parse_input(text: str) -> Decimal | None
```

Parse the value the user typed.

### `apply_format`

```python
def apply_format(value: Decimal, fmt: NumberFormat, group_if_unknown: bool=False) -> str
```

Write a value in a given style.

### `reformat`

```python
def reformat(original: str, typed: str) -> str | None
```

Rewrite the input in the original style; None if either is not a number.

Calls: `parse_format`, `parse_input`, `apply_format`

## core/src/reglyph_core/text/pattern.py

Regular-expression search and replacement templates: a pattern is matched on the normalised text (full-width brackets in the pattern are literals, not groups, escaped or not; `^` and `$` anchor to one run of text (`editor.Run`)); `\1`, `\g<n>`, `\g<name>` in a replacement are filled from the original text.

Source: [core/src/reglyph_core/text/pattern.py](../../../core/src/reglyph_core/text/pattern.py)

### `class PatternError`

The pattern or the replacement template is not valid.

### `_translate`

```python
def _translate(query: str) -> str
```

The pattern with every character that normalises to another turned into that character, escaped; an escape (backslash and the next character) is kept as one piece, so `\（` is the literal `(`.

### `compile_pattern`

```python
def compile_pattern(query: str, case_sensitive: bool) -> re.Pattern
```

Compile a pattern for normalised text; characters that normalise to something else become escaped literals. Raises `PatternError`.

Calls: `_translate`, `PatternError`

### `check_template`

```python
def check_template(template: str, rx: re.Pattern) -> None
```

Raise `PatternError` if the template names a group the pattern does not have, or has a stray backslash.

Calls: `_parts`

### `_parts`

```python
def _parts(template: str, rx: re.Pattern) -> list[str | int]
```

Split a template into literal text and group numbers.

### `expand`

```python
def expand(template: str, m: re.Match, original: str) -> str
```

The replacement for one match, groups sliced from the original text (an unmatched group is empty).

Calls: `expand_spans`

### `expand_spans`

```python
def expand_spans(template: str, rx: re.Pattern, spans: list[tuple[int, int]], original: str) -> str
```

`expand` for a match given as the spans of its groups (group 0 first), as a search in another process returns it.

Calls: `_parts`

## core/src/reglyph_core/text/regex_worker.py

Regular-expression searches in a child process with a time limit: Python's `re` cannot be interrupted and holds the interpreter lock while it matches, so a pattern that backtracks without end would freeze the whole core. One long-lived child serves the searches; on timeout or cancellation it is killed and a new one starts for the next search. The child only matches; replacements are expanded by the caller, which has the original texts. The child must not outlive the core, even mid-search: a watcher thread in it cannot run while `re` holds the lock, so on POSIX an alarm ends it and on Windows a job object kills it with the core.

Source: [core/src/reglyph_core/text/regex_worker.py](../../../core/src/reglyph_core/text/regex_worker.py)

### `class RegexTimeout(Exception)`

The search took longer than the limit (or the child died).

### `class RegexCancelled(Exception)`

The request was cancelled while the search ran.

### `_serve`

```python
def _serve(conn) -> None
```

The child's loop: one search per message (pattern source, flags, normalised texts, limit, time budget) until the parent goes away; returns each match's text index and group spans, skipping empty matches, and reports an error instead of dying. On POSIX an alarm ends a child stuck past its budget even if the parent is gone.

### `_kill_with_core`

```python
def _kill_with_core(pid: int) -> None
```

Windows: put the child in a job object (created once, with kill-on-close) whose only handle the core holds, so Windows kills the child when the core ends, however it ends. Raises `OSError` if a call fails.

### `class _Worker`

The child process and the pipe to it; one search at a time.

#### `_Worker.__init__`

```python
def __init__(self) -> None
```

No child yet: it starts with the first search.

#### `_Worker._start`

```python
def _start(self) -> None
```

Start the child (spawn) and keep the parent's end of the pipe; on Windows tie it to the core with `_kill_with_core` (a failure is logged, and the search still works).

Calls: `_serve`, `_kill_with_core`

#### `_Worker._kill`

```python
def _kill(self) -> None
```

Kill the child and close the pipe.

#### `_Worker.search`

```python
def search(self, src: str, flags: int, texts: list[str], limit: int, timeout: float=TIMEOUT_S, cancelled=None)
```

Matches of `src` in `texts`: `([(text index, group spans)], truncated)`. Starts a child when none is alive and polls for the answer; kills the child and raises `RegexCancelled` when cancelled, `RegexTimeout` past the time limit or when the child dies, and `ValueError` for a pattern the child cannot compile.

Calls: `self._kill`, `self._start`, `RegexCancelled`, `RegexTimeout`

### `search`

```python
def search(src: str, flags: int, texts: list[str], limit: int, timeout: float=TIMEOUT_S, cancelled=None)
```

Search with the module's one worker (`_Worker.search`).

## core/src/reglyph_core/text/script.py

Tells whether text is Traditional or Simplified and flags characters of the other script as low confidence (with counterparts); never converts.

Source: [core/src/reglyph_core/text/script.py](../../../core/src/reglyph_core/text/script.py)

### `_tables`

```python
def _tables() -> tuple[dict[str, list[str]], dict[str, list[str]]]
```

Load the Traditional-only / Simplified-only tables.

### `char_script`

```python
def char_script(c: str) -> Script
```

Which script a character belongs to.

Calls: `_tables`

### `counterparts`

```python
def counterparts(c: str) -> list[str]
```

Counterparts in the other script.

Calls: `_tables`

### `class ScriptTally`

Per-document tally of script-specific characters.

Fields: `hant`, `hans`

#### `ScriptTally.add`

```python
def add(self, text: str) -> None
```

Add a piece of text.

Calls: `char_script`

#### `ScriptTally.script`

```python
def script(self) -> Script
```

Decide by proportion (und if little evidence or mixed).

### `detect`

```python
def detect(texts: Iterable[str]) -> Script
```

Decide the script from several texts.

Calls: `ScriptTally`

### `other_script_chars`

```python
def other_script_chars(text: str, script: Script) -> list[int]
```

Indexes of characters of the other script.

Calls: `char_script`

### `suspect_chars`

```python
def suspect_chars(text: str, script: Script) -> list[int]
```

Indexes to flag as suspicious.

Calls: `other_script_chars`, `char_script`

## core/src/reglyph_core/workers/__init__.py

Empty package marker.

Source: [core/src/reglyph_core/workers/__init__.py](../../../core/src/reglyph_core/workers/__init__.py)

## core/src/reglyph_core/workers/ocr.py

OCR worker process: models loaded once per worker; renders the requested page region, recognises, returns PDF user coordinates.

Source: [core/src/reglyph_core/workers/ocr.py](../../../core/src/reglyph_core/workers/ocr.py)

### `class OcrJob`

Parameters of one OCR job.

Fields: `path`, `page`, `rect_mu`, `scale`, `point_mu`

### `init_worker`

```python
def init_worker() -> None
```

Worker initialiser: redirect stdout to stderr and exit with the parent.

Calls: `server._exit_with_parent`

### `_pipe`

```python
def _pipe()
```

Create the OCR pipeline lazily.

Calls: `models.find_models`, `pipeline.OcrPipeline`

### `warm`

```python
def warm() -> dict
```

Preload models and run a small inference.

Calls: `_pipe`

### `_doc`

```python
def _doc(path: str)
```

Per-worker document cache (at most 2).

### `_line_at`

```python
def _line_at(quads, pt, slack_px: float=6.0)
```

Detected line containing (or nearest) a point.

### `_native_width`

```python
def _native_width(path: str) -> int
```

Native width of an image file (cached).

### `_scale`

```python
def _scale(doc, page, job: OcrJob) -> float
```

OCR render scale (native pixels for images, 300 dpi for PDF).

Calls: `_native_width`

### `_image`

```python
def _image(page, scale: float, clip)
```

Render a page region to a BGR array.

### `seal_check`

```python
def seal_check(job: OcrJob, quad_user: list | None) -> bool
```

Whether the clicked content belongs to a seal.

Calls: `_doc`, `_scale`, `px`, `seals.seal_content`, `_image`

#### `seal_check.px`

```python
def px(q)
```

User coordinates to pixels.

### `run`

```python
def run(job: OcrJob) -> dict
```

Run an OCR job; return lines, characters, confidences and timings.

Calls: `_doc`, `_scale`, `_image`, `_pipe`, `_line_at`, `quad`

#### `run.to_user`

```python
def to_user(p)
```

Pixels to PDF user space.

#### `run.quad`

```python
def quad(q)
```

Convert a quad.

Calls: `to_user`

## core/src/reglyph_core/workers/tile_cache.py

Size-capped tile cache folder with least-recently-used eviction (by mtime).

Source: [core/src/reglyph_core/workers/tile_cache.py](../../../core/src/reglyph_core/workers/tile_cache.py)

### `default_limit`

```python
def default_limit() -> int
```

Cache limit (environment variable).

### `class TileCache`

The tile cache.

#### `TileCache.__init__`

```python
def __init__(self, root: Path, limit_bytes: int | None=None, protect=None)
```

Create the folder and total existing size.

Calls: `default_limit`, `self._scan_total`

#### `TileCache.total_bytes`

```python
def total_bytes(self) -> int
```

Current size.

#### `TileCache._files`

```python
def _files(self)
```

Walk cache files (not .tmp).

#### `TileCache._scan_total`

```python
def _scan_total(self) -> int
```

Compute total size.

Calls: `self._files`

#### `TileCache.path`

```python
def path(self, file_name: str) -> Path
```

Path of a file name.

#### `TileCache.hit`

```python
def hit(self, file_name: str) -> Path | None
```

On a hit, refresh use time and return it.

#### `TileCache.added`

```python
def added(self, nbytes: int) -> None
```

Record a new file; evict in the background when over the limit.

Calls: `self.evict`

#### `TileCache.evict`

```python
def evict(self, protect: set[str] | None=None) -> int
```

Evict oldest files down to the low-water mark (open documents last).

Calls: `self._files`

#### `TileCache.sweep_tmp`

```python
def sweep_tmp(self, older_than_s: float=3600) -> None
```

Remove leftover temporary files.

## core/src/reglyph_core/workers/tiles.py

Tile rendering workers: PyMuPDF is not thread-safe, so each process opens documents itself; results go to the cache folder and RPC carries only paths.

Source: [core/src/reglyph_core/workers/tiles.py](../../../core/src/reglyph_core/workers/tiles.py)

### `class TileSpec`

Specification of one tile.

Fields: `path`, `doc_key`, `page`, `scale`, `tx`, `ty`, `tile_px`, `fmt`, `rev`, `session`

#### `TileSpec.file_name`

```python
def file_name(self) -> str
```

Cache file name (includes revision and session).

### `_doc`

```python
def _doc(path: str)
```

Per-worker document cache (at most 4).

### `warm`

```python
def warm(path: str) -> int
```

Open a file ahead of time.

Calls: `_doc`

### `encode_png`

```python
def encode_png(pix) -> bytes
```

PNG encoding (8-bit gray for gray pages, faster).

### `render_tile`

```python
def render_tile(spec: TileSpec, cache_dir: str) -> dict
```

Render a tile or whole-page thumbnail and write it atomically.

Calls: `_doc`, `encode_png`

## core/src/reglyph_core/text/ocr_search.py

Search within one recognised line: the same normalisation as native text, blanks ignored, and on request the other possible readings of doubtful characters. Traditional and Simplified are never converted.

- `find_spans`: where the query is, left to right, not overlapping.
- `span_rect`: the box of a match; a share of the line's box when characters have none of their own.

Source: [core/src/reglyph_core/text/ocr_search.py](../../../core/src/reglyph_core/text/ocr_search.py)
