# Package entry, command line and JSON-RPC server

[← Index](README.md) | [Guide](guide.md) | [中文](../rpc.md)

- [`core/src/reglyph_core/__init__.py`](#coresrcreglyph_core__init__py)
- [`core/src/reglyph_core/cli.py`](#coresrcreglyph_coreclipy)
- [`core/src/reglyph_core/model.py`](#coresrcreglyph_coremodelpy)
- [`core/src/reglyph_core/rpc/__init__.py`](#coresrcreglyph_corerpc__init__py)
- [`core/src/reglyph_core/rpc/__main__.py`](#coresrcreglyph_corerpc__main__py)
- [`core/src/reglyph_core/rpc/protocol.py`](#coresrcreglyph_corerpcprotocolpy)
- [`core/src/reglyph_core/rpc/schema.py`](#coresrcreglyph_corerpcschemapy)
- [`core/src/reglyph_core/rpc/server.py`](#coresrcreglyph_corerpcserverpy)

## core/src/reglyph_core/__init__.py

Package entry; only defines the version `__version__` (rewritten by `tools/version.py`).

Source: [core/src/reglyph_core/__init__.py](../../../core/src/reglyph_core/__init__.py)

## core/src/reglyph_core/cli.py

Command-line interface `reglyph find / edit / compare / info / covers / send-behind`. Same core as the desktop app, without a window; `edit` never writes to the input file, checks every match first and writes output only if at least one can be replaced. Exit codes: 0 all done, 2 some skipped, 1 error.

Source: [core/src/reglyph_core/cli.py](../../../core/src/reglyph_core/cli.py)

### `_font_index`

```python
def _font_index(args)
```

Get the font index from the arguments: None with `--no-font-index`, or when the index file is missing and no rebuild was asked; `--rebuild-fonts` scans system fonts first.

Calls: `server.default_cache_dir`, `index.FontIndex`

### `_session`

```python
def _session(path: Path, args, work: Path)
```

Create an `EditSession`; print a message and exit if the file is missing or cannot be opened.

Calls: `_open`, `_fail`

### `_fail`

```python
def _fail(msg: str) -> int
```

Print an error to stderr and return exit code 1.

### `_pages`

```python
def _pages(args, s) -> list[int] | None
```

Convert the user's 1-based page numbers to a 0-based list; exit if out of range.

Calls: `_fail`

### `cmd_find`

```python
def cmd_find(args) -> int
```

`find` subcommand: open the document in a temporary folder, search (`--regex` for a regular expression), and list results with `[ ]`-marked context or as JSON.

Calls: `_session`, `_find`

### `cmd_edit`

```python
def cmd_edit(args) -> int
```

`edit` subcommand. A `--regex` pattern and its replacement are checked once, before any file is opened. One file: edit it into `-o` (into it, under the input's name, when `-o` is an existing folder). Several files or a folder (its PDFs): a batch into the folder `-o`, each output under its input's name; duplicate names (also those differing only in case) and a `--project` are refused, a failed file does not stop the others, and the exit status is the worst one; the summary counts files that did not pass the check apart from those that failed. Prints a per-match report or JSON.

Calls: `_inputs`, `_check_pattern`, `_edit_one`, `_print_report`, `_fail`

### `_open`

```python
def _open(path: Path, args, work: Path)
```

Open an `EditSession`; return it with `None`, or `None` with the reason it could not be opened.

Calls: `edit_session.EditSession`, `_font_index`

### `_find`

```python
def _find(s, args, query: str, replacement: str | None=None)
```

Search with the command's options (`--regex`, `--case-sensitive`, `--page`); exit with a message for an invalid pattern.

Calls: `_pages`, `_fail`

### `_inputs`

```python
def _inputs(args) -> tuple[list[tuple[Path, str]], bool]
```

The files to edit (a folder: the PDFs directly in it), each with the name its output takes (a symbolic link's own name, not its target's), and whether this is a batch.

### `_check_pattern`

```python
def _check_pattern(args) -> str | None
```

Why the `--regex` pattern or its replacement cannot be used, or `None`.

Calls: `pattern.compile_pattern`, `pattern.check_template`

### `_edit_one`

```python
def _edit_one(src: Path, out: Path, args, project: Path | None) -> tuple[dict, int]
```

Edit one file: refuse to overwrite the input, search (a pattern that runs too long on this file is an error of this file), call `replace_all` (per-match texts with `--regex`); unless dry-run, save as a new file (optionally with an XMP record and a `.reglyph` project) and, with `--verify`, check it; a copy that fails the check stays where it was written and the error names it. Returns its report and exit status. Invisible text on a searchable scan (an OCR text layer over an image) is not edited: that match is reported `unsupported` with the reason, exit status 2; the command line does not edit images, so the line is changed by clicking it in the app.

Calls: `_open`, `_pages`, `_verify_summary`

### `_print_report`

```python
def _print_report(r: dict, args, prefix: str='') -> None
```

Print one file's per-match lines and summary (prefixed with the file name in a batch).

### `_verify_summary`

```python
def _verify_summary(v: dict) -> str
```

One line describing a check result: why nothing was checked, why the pixels were not compared, "nothing changed" when no edit was checked, or the problems found.

### `_cover_row`

```python
def _cover_row(pno: int, c: dict) -> dict
```

One drawing that hides text as a row of output (pages from 1).

### `_what`

```python
def _what(row: dict) -> str
```

The kind of drawing in words; a shape or line with its colour.

### `_covers`

```python
def _covers(s, args) -> list[tuple[int, dict]]
```

Every drawing that hides text on the chosen pages (all by default).

Calls: `_pages`

### `cmd_covers`

```python
def cmd_covers(args) -> int
```

`covers` subcommand: list, page by page, the images, shapes, lines and annotations that hide text, and whether each can be sent behind it.

Calls: `_session`, `_fail`, `_cover_row`, `_covers`, `_what`

### `_hides`

```python
def _hides(row_text: str, wanted: str, case_sensitive: bool) -> bool
```

Does the hidden text contain the wanted text (spaces ignored, and case unless asked).

### `cmd_send_behind`

```python
def cmd_send_behind(args) -> int
```

`send-behind` subcommand: move what hides `--text` (or everything with `--all`, narrowed by `--kind` and `--page`) behind the text and write a new file; `--dry-run`, `--verify` and `--project` as for `edit`. Exit 0 = every chosen drawing moved, 2 = some could not be moved or none was found, 1 = an error or a failed check.

Calls: `_fail`, `_session`, `_covers`, `_hides`, `_cover_row`, `_verify_summary`, `_what`

### `cmd_compare`

```python
def cmd_compare(args) -> int
```

`compare` subcommand: list where two files render differently, per page, in user space; exit 0 = the same, 2 = differ, 1 = not comparable (another page count or shape, or a file that cannot be read back).

Calls: `_fail`, `verify.compare`, `verify._open`, `user`

#### `cmd_compare.user`

```python
def user(pno, r)
```

A changed box in user space, rounded to 0.01 pt.

### `cmd_info`

```python
def cmd_info(args) -> int
```

`info` subcommand: print as JSON the kind, page count, signed flag, first page size and the scanned pages judged one by one (`scanned_pages`, from 1; `scanned` means every page is a scan). A searchable scan (an image under an invisible OCR text layer) counts as a scan.

Calls: `opener.probe`, `opener.page_is_scan`, `_fail`

### `parser`

```python
def parser() -> argparse.ArgumentParser
```

The command-line arguments: one subcommand for each of `COMMANDS` (the packaged core also goes by `COMMANDS` to run the command line or the sidecar).

Calls: `cmd_find`, `cmd_edit`, `cmd_covers`, `cmd_send_behind`, `cmd_compare`, `cmd_info`

### `_utf8_output`

```python
def _utf8_output() -> None
```

Write UTF-8, whatever the system's code page: on Windows, output to a pipe or a file is otherwise encoded in it (cp1252, cp950, …), and a Chinese file name or text in a report would stop the command. A name that is not valid UTF-8 (POSIX) is written back as the bytes it was.

### `main`

```python
def main(argv: list[str] | None=None) -> int
```

Parse the command line and run the subcommand.

Calls: `_utf8_output`, `parser`

## core/src/reglyph_core/model.py

Core data model from the early proof-of-concept (Spike A); all coordinates are PDF user space (pt, origin bottom-left).

Source: [core/src/reglyph_core/model.py](../../../core/src/reglyph_core/model.py)

### `class Quad`

Quadrilateral of four corner points.

Fields: `pts`

#### `Quad.rect`

```python
def rect(self) -> tuple[float, float, float, float]
```

Return the bounding rectangle (x0, y0, x1, y1).

### `class FontRef`

Font reference: source, PostScript name without subset prefix, resource name and xref.

Fields: `source`, `postscript_name`, `subset_tag`, `pdf_resource`, `xref`

### `class TextStyle`

Text style: font, size, fill colour.

Fields: `font`, `size_pt`, `fill`

### `class Glyph`

One glyph: character, glyph id, position.

Fields: `char`, `glyph_id`, `quad`

### `class ContentRef`

Where a character code sits in the page content stream.

Fields: `stream_xref`, `token_start`, `token_end`, `code_index`, `operator`

### `class HitResult`

Result of a click hit test: page, glyph, style, text run, number range and content position.

Fields: `page`, `glyph`, `style`, `run_text`, `index_in_run`, `number_range`, `content`

### `class EditStatus(Enum)`

Enumeration of edit outcomes.

### `class EditResult`

Outcome of a single-character edit and the width change.

Fields: `status`, `old_char`, `new_char`, `width_delta_pt`, `detail`

## core/src/reglyph_core/rpc/__init__.py

Empty package marker.

Source: [core/src/reglyph_core/rpc/__init__.py](../../../core/src/reglyph_core/rpc/__init__.py)

## core/src/reglyph_core/rpc/__main__.py

Entry point of `python -m reglyph_core.rpc`; calls `server.main()`.

Source: [core/src/reglyph_core/rpc/__main__.py](../../../core/src/reglyph_core/rpc/__main__.py)

## core/src/reglyph_core/rpc/protocol.py

Catalogue of JSON-RPC methods shared by the core and the UI. Each method's parameters and result are declared once as Pydantic models; the server validates input with them and `schema.py` generates the TypeScript types. `METHODS` lists every method and its execution kind (inline / thread / tile); `NOTIFICATIONS` lists notifications the core sends.

Source: [core/src/reglyph_core/rpc/protocol.py](../../../core/src/reglyph_core/rpc/protocol.py)

### `class ErrorCode(IntEnum)`

Standard JSON-RPC error codes plus application codes (stale, cancelled, not found, unsupported, password needed, signature not acknowledged, source changed, refused).

### `class RpcFailure(Exception)`

Exception a handler raises to reply with a specific error.

#### `RpcFailure.__init__`

```python
def __init__(self, code: ErrorCode, message: str, data: dict | None=None)
```

Store code, message and extra data.

### `class Model(BaseModel)`

Base of all protocol models: extra fields forbidden, immutable.

### `class Empty(Model)`

No parameters.

### `class CoreReady(Model)`

`core.ready` notification: pid, version, number of render workers.

Fields: `pid`, `version`, `render_workers`

### `class Progress(Model)`

`rpc.progress` notification: progress of long work.

Fields: `id`, `done`, `total`, `stage`

### `class Pong(Model)`

Reply to `ping`.

Fields: `pong`, `t`

### `class CoreStats(Model)`

Scheduler and cache counters.

Fields: `rendered`, `cached`, `dropped`, `queued`, `inflight`, `open_documents`, `tile_cache_bytes`, `tile_cache_limit_bytes`

### `class CorePaths(Model)`

Cache, preview and working folders.

Fields: `tile_dir`, `preview_dir`, `work_dir`

### `class CancelParams(Model)`

Id of the request to cancel.

Fields: `id`

### `class Cancelled(Model)`

Whether cancelling succeeded.

Fields: `cancelled`

### `class LogParams(Model)`

Message the UI writes to the core log.

Fields: `message`, `level`

### `class Ok(Model)`

Plain success reply.

Fields: `ok`

### `class OpenParams(Model)`

Path of the file to open.

Fields: `path`

### `class PageSize(Model)`

Page size and view↔user coordinate matrices.

Fields: `w`, `h`, `to_user`, `to_view`

### `class DocumentInfo(Model)`

Information about an open document (signed, number of recoverable edits, …). Whether a page is a scan is asked page by page with `page.kind`.

Fields: `doc_id`, `name`, `kind`, `page_count`, `pages`, `is_signed`, `file_bytes`, `recovery_edits`

### `class DocParams(Model)`

Only `doc_id`.

Fields: `doc_id`

### `class VisibleParams(Model)`

Range of pages currently visible.

Fields: `doc_id`, `first`, `last`

### `class TileParams(Model)`

Tile to render (page, scale, column/row, revision, format).

Fields: `doc_id`, `page`, `scale`, `tx`, `ty`, `tile_px`, `rev`, `fmt`

### `class TileResult(Model)`

Tile file path and whether it was a cache hit.

Fields: `file`, `cached`, `w`, `h`

### `class Selection(Model)`

An editable native-text selection (page, operator, glyph range, font, default layout).

Fields: `page`, `op`, `start`, `end`, `text`, `kind`, `rect`, `font`, `font_size`, `embedded`, `editable`, `reason`, `default_layout`

### `class SelectParams(Model)`

Pick text at a point (character / word / line).

Fields: `doc_id`, `page`, `x`, `y`, `mode`

### `class Cover(Model)`

A drawing hiding the clicked text: target, kind, fill colour, areas, hidden characters, whether it can be moved and why not, and what else changes when it moves.

Fields: `target`, `kind`, `colour`, `rect`, `text_rect`, `text`, `movable`, `reason`, `notes`

### `class SelectResult(Model)`

Result of the pick.

Fields: `selection`, `covers`

### `class EditParams(Model)`

Edit content: selection, new text, layout, whether overflow is allowed, preferred font.

Fields: `doc_id`, `selection`, `text`, `layout`, `allow_overflow`, `preferred_font`

### `class PreviewParams(EditParams)`

Edit preview parameters (adds a scale).

Fields: `scale`

### `class EditCheck(Model)`

Result of checking whether an edit is possible.

Fields: `status`, `detail`, `text`, `width_delta_pt`, `overflow_pt`, `missing`, `fallback_font`, `substituted`

### `class PreviewResult(EditCheck)`

Preview result and image.

Fields: `file`, `rect`, `w`, `h`

### `class EditInfo(Model)`

One edit in the history list.

Fields: `id`, `timestamp`, `page`, `old_text`, `new_text`, `layout`, `allow_overflow`, `enabled`, `kind`, `status`, `engine`, `colour`

### `class History(Model)`

Edit list and whether undo / redo are available.

Fields: `edits`, `can_undo`, `can_redo`

### `class Changes(Model)`

New page revision numbers and history.

Fields: `page_revs`, `history`

### `class CommitParams(EditParams)`

Commit an edit (with signature acknowledgement).

Fields: `acknowledge_signature`

### `class CommitResult(EditCheck)`

Commit result.

Fields: `edit_id`, `changes`

### `class SendBehindParams(Model)`

The drawing to move.

Fields: `doc_id`, `page`, `target`

### `class SendBehindPreviewParams(SendBehindParams)`

Preview scale.

Fields: `scale`

### `class SendBehindPreview(Model)`

Preview result: status, image file, area, size.

Fields: `status`, `detail`, `file`, `rect`, `w`, `h`

### `class SendBehindCommitParams(SendBehindParams)`

Adds the signature acknowledgement.

Fields: `acknowledge_signature`

### `class SendBehindResult(Model)`

Result of the move and the changes.

Fields: `status`, `detail`, `edit_id`, `changes`

### `class FindParams(Model)`

Search criteria.

Fields: `doc_id`, `query`, `case_sensitive`, `pages`

### `class FindMatch(Model)`

One search hit with context.

Fields: `selection`, `context`

### `class FindResult(Model)`

Hit list and whether it was truncated.

Fields: `matches`, `truncated`

### `class ReplaceAllParams(Model)`

Replace-all parameters (dry-run by default).

Fields: `doc_id`, `selections`, `text`, `layout`, `allow_overflow`, `dry_run`, `acknowledge_signature`, `preferred_font`

### `class ReplaceOutcome(Model)`

Result of one match in replace-all.

Fields: `index`, `status`, `detail`, `text`, `fallback_font`, `substituted`, `edit_id`

### `class ReplaceAllResult(Model)`

Replace-all result.

Fields: `results`, `changes`

### `class ToggleParams(Model)`

Enable or disable one edit.

Fields: `doc_id`, `edit_id`, `enabled`

### `class SaveAsParams(Model)`

Save-as parameters.

Fields: `doc_id`, `path`, `xmp`

### `class ExportReport(Model)`

Export report (conflicts, overflow, incremental save, …).

Fields: `path`, `edits`, `conflicts`, `overflow`, `incremental`, `xmp`, `is_signed`, `ms`

### `class VerifyParams(Model)`

Check parameters: a file written by `session.save_as`.

Fields: `doc_id`, `path`

### `class ChangedArea(Model)`

A change outside the edits: page and rectangle in user space.

Fields: `page`, `rect`

### `class TextIssue(Model)`

Edited text whose old form is still extractable (`old_remains`) or whose new form is not (`new_missing`).

Fields: `page`, `text`, `issue`

### `class VerifyResult(Model)`

Check result: changes outside the areas of the applied edits, text issues, why the pixels were not compared (`mismatch`) or why nothing was (`unchecked`: a file could not be read back), and how many applied edits the copy was checked against.

Fields: `ok`, `pages`, `changed_pages`, `outside`, `text`, `mismatch`, `unchecked`, `cancelled`, `edits`

### `class ProjectSaveParams(Model)`

Save-project parameters.

Fields: `doc_id`, `path`

### `class PathResult(Model)`

A returned path.

Fields: `path`

### `class ProjectOpenParams(Model)`

Open-project parameters (a moved source file may be given).

Fields: `path`, `source_path`

### `class ProjectOpened(Model)`

Result of opening a project.

Fields: `info`, `changes`

### `class OcrChar(Model)`

One OCR character: position, confidence, flags and alternatives.

Fields: `char`, `quad`, `confidence`, `flags`, `alternatives`

### `class OcrLine(Model)`

One OCR text line.

Fields: `text`, `quad`, `confidence`, `chars`, `orientation`, `reading_order`

### `class OcrAtParams(Model)`

Recognise the text line under a point.

Fields: `doc_id`, `page`, `x`, `y`

### `class OcrAtResult(Model)`

That result and the reason (seal, native text, models missing, …).

Fields: `line`, `reason`, `script`, `cached`, `ms`

### `class PageParams(Model)`

One page: `doc_id` and page number.

Fields: `doc_id`, `page`

### `class PageKind(Model)`

Whether the page is a scanned image whose text, if any, is not drawn (always, for image documents). A searchable scan (an image under an invisible OCR text layer) counts, so the UI offers "Recognise page" and edits it as an image.

Fields: `scanned`

### `class OcrPageParams(Model)`

Whole-page OCR parameters.

Fields: `doc_id`, `page`

### `class OcrPageResult(Model)`

Whole-page OCR result.

Fields: `lines`, `script`, `cached`, `ms`

### `class FontsStatus(Model)`

Font index status.

Fields: `faces`, `building`, `last_ms`, `error`

### `class FontCoveringParams(Model)`

Query fonts that cover a given text.

Fields: `text`

### `class FontChoice(Model)`

One selectable font.

Fields: `postscript_name`, `family`, `style`

### `class FontsCoveringResult(Model)`

List of selectable fonts.

Fields: `faces`

### `class FontsRebuilt(Model)`

Statistics of a font rescan.

Fields: `files`, `scanned`, `removed`, `faces`, `ms`

### `class FontMatchParams(Model)`

Parameters for finding fonts that look like an OCR line.

Fields: `doc_id`, `page`, `line`

### `class FontCandidate(Model)`

Candidate font and score.

Fields: `postscript_name`, `family`, `style`, `score`, `embeddable`

### `class FontMatchResult(Model)`

Font matching result.

Fields: `candidates`, `margin`, `close`, `considered`, `size_pt`, `ms`

### `class RenderFitParams(Model)`

Input of inverse rendering (fitting font parameters).

Fields: `doc_id`, `page`, `line`, `fonts`

### `class RankedFont(Model)`

Font and residual.

Fields: `postscript_name`, `residual`

### `class RenderFitResult(Model)`

Fitted size, width, tracking, angle, blur, colour and quality.

Fields: `file`, `rect`, `w`, `h`, `font`, `size_pt`, `h_scale`, `tracking_pt`, `rotation_deg`, `blur_px`, `color`, `residual`, `quality`, `ranked`, `ms`

### `class RasterEditParams(Model)`

Image text replacement parameters (ignore seal, chosen font, …).

Fields: `doc_id`, `page`, `line`, `text`, `layout`, `allow_overflow`, `fonts`, `ignore_stamp`, `font`

### `class RasterCheckParams(Model)`

Parameters of an image line check: document, page and OCR line.

Fields: `doc_id`, `page`, `line`

### `class RasterCheck(Model)`

Whether an image line can be edited: `editable`, and when not, `reason` in the core's words (the same as a failing `raster.preview`).

Fields: `editable`, `reason`

### `class RasterPreviewParams(RasterEditParams)`

Image preview parameters (draft quality may be requested).

Fields: `draft`

### `class RasterCommitParams(RasterEditParams)`

Image commit parameters (with signature acknowledgement).

Fields: `acknowledge_signature`

### `class RasterPreviewResult(Model)`

Image preview result.

Fields: `status`, `detail`, `overflow_px`, `banked`, `file`, `rect`, `w`, `h`

### `class RasterCommitResult(Model)`

Image commit result. With `status` `ok`, `detail` is usually empty; when it is not, it says why the page's invisible text layer did not follow (the UI shows it as a notice).

Fields: `status`, `detail`, `edit_id`, `overflow_px`, `changes`

### `class OcrStatus(Model)`

OCR model and execution device status.

Fields: `available`, `models`, `providers`, `warm`

### `class BenchReportParams(Model)`

Benchmark report parameters.

Fields: `path`, `report`

### `class Method`

Method definition: name, parameter and result models, execution kind, description.

Fields: `name`, `params`, `result`, `kind`, `doc`

## core/src/reglyph_core/rpc/schema.py

Generates the UI's TypeScript type file from `protocol.METHODS`; `--check` tells whether the file is stale. Fails outright on JSON Schema constructs it does not support.

Source: [core/src/reglyph_core/rpc/schema.py](../../../core/src/reglyph_core/rpc/schema.py)

### `_ident`

```python
def _ident(name: str) -> str
```

Turn a Pydantic-generated name (with `-Input/-Output`) into a valid identifier.

### `_ts`

```python
def _ts(s: dict, defs: dict) -> str
```

Convert a piece of JSON Schema to a TypeScript type string.

Calls: `_ident`, `_object`

### `_object`

```python
def _object(s: dict, defs: dict, indent: str='  ') -> str
```

Convert an object schema to `{ field?: type }` with field comments.

Calls: `_ts`

### `generate`

```python
def generate() -> str
```

Collect all parameter, result and notification models into the full `.ts` content (error codes, interfaces, `Methods`, `Notifications`).

Calls: `_ident`, `_object`, `_ts`, `ref`

#### `generate.ref`

```python
def ref(model, mode)
```

Find a model's type name in validation or serialisation mode.

### `main`

```python
def main() -> None
```

Write the file, or with `--check` compare whether it is stale.

Calls: `generate`

## core/src/reglyph_core/rpc/server.py

Newline-delimited JSON-RPC 2.0 stdio server, run as the Tauri sidecar. The main thread only reads, validates and dispatches; `thread` methods run in a request thread pool (progress and cancellation); tiles are fed to render processes by a scheduler thread; OCR has its own process pool. stdout carries only JSON-RPC; logs go to stderr.

Source: [core/src/reglyph_core/rpc/server.py](../../../core/src/reglyph_core/rpc/server.py)

### `default_cache_dir`

```python
def default_cache_dir() -> Path
```

Tile cache folder for the operating system.

### `default_render_workers`

```python
def default_render_workers() -> int
```

Number of render processes (environment variable, otherwise 1–4).

### `class _Doc`

Server-side state of one open document.

Fields: `doc_id`, `path`, `key`, `pages`, `kind`, `visible`, `session`, `lock`, `image_pages`, `script`

#### `_Doc.render_path`

```python
def render_path(self) -> str
```

File to render from: the working copy once editing started, else the original.

#### `_Doc.rev`

```python
def rev(self, page: int) -> int
```

Current edit revision of a page.

### `class _TileReq`

A queued tile request.

Fields: `prio`, `seq`, `msg_id`, `spec`, `doc_id`

### `class RequestContext`

Context object handed to thread handlers.

#### `RequestContext.__init__`

```python
def __init__(self, server: Server, msg_id)
```

Store server and request id, create the cancel flag.

#### `RequestContext.cancelled`

```python
def cancelled(self) -> bool
```

Whether cancellation was requested.

#### `RequestContext.check`

```python
def check(self) -> None
```

Raise CANCELLED if cancelled.

Calls: `protocol.RpcFailure`

#### `RequestContext.progress`

```python
def progress(self, done: int, total: int, stage: str='') -> None
```

Send a progress notification, at most about 10 per second.

Calls: `protocol.Progress`

### `class Server`

The JSON-RPC server itself.

#### `Server.__init__`

```python
def __init__(self, cache_dir: Path | None=None, workers: int | None=None, out=None, cache_limit_bytes: int | None=None)
```

Create the cache, font index (scanned in the background), recovery / OCR / work / preview folders (clearing last run's leftovers), render process pool, request thread pool and scheduler thread.

Calls: `default_cache_dir`, `tile_cache.TileCache`, `index.FontIndex`, `self._build_fonts`, `default_render_workers`, `_worker_init`, `self._schedule`

#### `Server.send`

```python
def send(self, obj: dict) -> None
```

Write one JSON line under a lock.

#### `Server.notify`

```python
def notify(self, method: str, params: P.Model) -> None
```

Send a notification.

Calls: `self.send`

#### `Server.reply`

```python
def reply(self, msg_id, result: P.Model | dict | None=None, error: tuple[int, str] | tuple[int, str, dict | None] | None=None) -> None
```

Reply to a request with a result or error; nothing without an id.

Calls: `self.send`

#### `Server.serve`

```python
def serve(self, stream=None) -> None
```

Send `core.ready`, then read and dispatch line by line; shut the pools down when stdin closes.

Calls: `self.notify`, `protocol.CoreReady`, `self.send`, `self.dispatch`

#### `Server.dispatch`

```python
def dispatch(self, msg: dict) -> None
```

Look up the method, validate parameters, run directly or hand to the thread pool by kind.

Calls: `self.reply`, `_short`, `self._run`, `RequestContext`

#### `Server._run`

```python
def _run(self, mid, handler, params, ctx: RequestContext | None=None) -> None
```

Run a handler and turn exceptions into JSON-RPC errors; a "deferred" marker means no immediate reply.

Calls: `self.reply`

#### `Server._doc`

```python
def _doc(self, doc_id: str) -> _Doc
```

Get a document by id, NOT_FOUND if absent.

Calls: `protocol.RpcFailure`

#### `Server.rpc_ping`

```python
def rpc_ping(self, mid, p: P.Empty)
```

`ping`: liveness reply.

Calls: `protocol.Pong`

#### `Server.rpc_core_stats`

```python
def rpc_core_stats(self, mid, p: P.Empty)
```

`core.stats`: scheduler and cache counters.

Calls: `protocol.CoreStats`

#### `Server.rpc_core_paths`

```python
def rpc_core_paths(self, mid, p: P.Empty)
```

`core.paths`: cache folders.

Calls: `protocol.CorePaths`

#### `Server.rpc_rpc_cancel`

```python
def rpc_rpc_cancel(self, mid, p: P.CancelParams)
```

`rpc.cancel`: set the cancel flag of a running request, or drop a queued tile.

Calls: `protocol.Cancelled`, `self.reply`

#### `Server.rpc_ui_log`

```python
def rpc_ui_log(self, mid, p: P.LogParams)
```

`ui.log`: write a UI message into the core log.

Calls: `protocol.Ok`

#### `Server.rpc_session_close`

```python
def rpc_session_close(self, mid, p: P.DocParams)
```

`session.close`: remove the document and close its edit session in the background.

Calls: `protocol.Ok`

#### `Server.rpc_view_set_visible`

```python
def rpc_view_set_visible(self, mid, p: P.VisibleParams)
```

`view.set_visible`: update the visible page range and wake the scheduler.

Calls: `self._doc`, `protocol.Ok`

#### `Server.rpc_page_render_tile`

```python
def rpc_page_render_tile(self, mid, p: P.TileParams)
```

`page.render_tile`: STALE for an old revision; reply at once on a cache hit, else queue.

Calls: `self._doc`, `protocol.RpcFailure`, `tiles.TileSpec`, `protocol.TileResult`, `_TileReq`

#### `Server.rpc_page_kind`

```python
def rpc_page_kind(self, p: P.PageParams, ctx: RequestContext)
```

`page.kind`: whether a page is a scanned image (judged page by page and cached); the UI offers "Recognise page" on such pages.

Calls: `self._doc`, `self._image_page`, `protocol.RpcFailure`, `protocol.PageKind`

#### `Server.rpc_session_open`

```python
def rpc_session_open(self, p: P.OpenParams, ctx: RequestContext)
```

`session.open`: probe the file, hash its content, create the document (same content at another path is a separate document), warm up OCR and render processes if useful.

Calls: `opener.probe`, `opener.content_key`, `_Doc`, `self._adopt_legacy_recovery`, `self._ocr_warm`, `tiles.warm`, `self._info`

#### `Server._recovery_path`

```python
def _recovery_path(self, d: _Doc) -> Path
```

Path of the document's recovery file.

#### `Server._adopt_legacy_recovery`

```python
def _adopt_legacy_recovery(self, d: _Doc) -> None
```

Rename an old content-only recovery file to the first opened file with that content.

Calls: `self._recovery_path`

#### `Server._recovery_edits`

```python
def _recovery_edits(self, d: _Doc) -> int
```

Number of recoverable unsaved edits; a broken file is deleted.

Calls: `self._recovery_path`, `EditSession.read_project`

#### `Server._info`

```python
def _info(self, d: _Doc, path: Path, is_signed: bool, size: int) -> P.DocumentInfo
```

Build `DocumentInfo`.

Calls: `protocol.DocumentInfo`, `protocol.PageSize`, `self._recovery_edits`

#### `Server.rpc_project_recover`

```python
def rpc_project_recover(self, p: P.DocParams, ctx: RequestContext)
```

`project.recover`: read the recovery file and replay the edits.

Calls: `self._doc`, `self._recovery_path`, `protocol.RpcFailure`, `EditSession.read_project`, `self._session`, `self._changes`

#### `Server.rpc_project_discard_recovery`

```python
def rpc_project_discard_recovery(self, p: P.DocParams, ctx: RequestContext)
```

`project.discard_recovery`: drop the recovery data.

Calls: `self._doc`, `self._recovery_path`, `protocol.Ok`

#### `Server._session`

```python
def _session(self, doc_id: str) -> tuple[_Doc, EditSession]
```

Create the `EditSession` on first edit (locked against double creation).

Calls: `self._doc`, `edit_session.EditSession`, `self._recovery_path`, `_failure`

#### `Server._changes`

```python
def _changes(self, d: _Doc, s: EditSession, page_revs: dict[int, int]) -> P.Changes
```

When pages change, make render processes reopen the file; return revisions and history.

Calls: `tiles.warm`, `protocol.Changes`, `_history`

#### `Server.rpc_edit_select`

```python
def rpc_edit_select(self, p: P.SelectParams, ctx: RequestContext)
```

`edit.select`: the text selection under a point, and the drawings hiding that text. Invisible text on a searchable scan gives no selection, so the UI calls `ocr.at` and edits the image.

Calls: `self._session`, `s.covers_at`, `_failure`, `protocol.SelectResult`, `protocol.Selection`, `_sel_dict`, `protocol.Cover`

#### `Server.rpc_edit_send_behind_preview`

```python
def rpc_edit_send_behind_preview(self, p: P.SendBehindPreviewParams, ctx: RequestContext)
```

`edit.send_behind_preview`: render a drawing moved behind the text it hides, without keeping it.

Calls: `self._session`, `_failure`, `self._prune_previews`, `protocol.SendBehindPreview`

#### `Server.rpc_edit_send_behind`

```python
def rpc_edit_send_behind(self, p: P.SendBehindCommitParams, ctx: RequestContext)
```

`edit.send_behind`: move a drawing behind the text it hides (a signed document needs the acknowledgement first).

Calls: `self._session`, `RpcFailure`, `_failure`, `protocol.SendBehindResult`, `self._changes`

#### `Server.rpc_edit_preview`

```python
def rpc_edit_preview(self, p: P.PreviewParams, ctx: RequestContext)
```

`edit.preview`: render the effect of an edit without keeping it.

Calls: `self._session`, `_to_sel`, `self._prune_previews`, `protocol.PreviewResult`

#### `Server.rpc_edit_commit`

```python
def rpc_edit_commit(self, p: P.CommitParams, ctx: RequestContext)
```

`edit.commit`: require acknowledgement for signed documents, then apply.

Calls: `self._session`, `protocol.RpcFailure`, `_to_sel`, `protocol.CommitResult`, `self._changes`

#### `Server.rpc_edit_undo`

```python
def rpc_edit_undo(self, p: P.DocParams, ctx: RequestContext)
```

`edit.undo`.

Calls: `self._session`, `self._changes`

#### `Server.rpc_edit_redo`

```python
def rpc_edit_redo(self, p: P.DocParams, ctx: RequestContext)
```

`edit.redo`.

Calls: `self._session`, `self._changes`

#### `Server.rpc_edit_set_enabled`

```python
def rpc_edit_set_enabled(self, p: P.ToggleParams, ctx: RequestContext)
```

`edit.set_enabled`: toggle one edit.

Calls: `self._session`, `_failure`, `self._changes`

#### `Server.rpc_edit_find`

```python
def rpc_edit_find(self, p: P.FindParams, ctx: RequestContext)
```

`edit.find`: search native text (cancellable).

Calls: `self._session`, `protocol.FindResult`, `protocol.FindMatch`, `protocol.Selection`, `_sel_dict`

#### `Server.rpc_edit_replace_all`

```python
def rpc_edit_replace_all(self, p: P.ReplaceAllParams, ctx: RequestContext)
```

`edit.replace_all`: check or apply a batch replacement (applying to a signed file needs acknowledgement).

Calls: `self._session`, `protocol.RpcFailure`, `_to_sel`, `protocol.ReplaceOutcome`, `self._changes`, `protocol.ReplaceAllResult`

#### `Server.rpc_edit_history`

```python
def rpc_edit_history(self, p: P.DocParams, ctx: RequestContext)
```

`edit.history`: list edits.

Calls: `self._doc`, `protocol.History`, `_history`

#### `Server.rpc_session_save_as`

```python
def rpc_session_save_as(self, p: P.SaveAsParams, ctx: RequestContext)
```

`session.save_as`: export to a new file.

Calls: `self._session`, `protocol.ExportReport`, `_failure`

#### `Server.rpc_project_save`

```python
def rpc_project_save(self, p: P.ProjectSaveParams, ctx: RequestContext)
```

`project.save`: write a `.reglyph` project.

Calls: `self._session`, `protocol.PathResult`

#### `Server.rpc_project_open`

```python
def rpc_project_open(self, p: P.ProjectOpenParams, ctx: RequestContext)
```

`project.open`: read a project, check the source exists and is unchanged, open it and replay the edits.

Calls: `EditSession.read_project`, `protocol.RpcFailure`, `self.rpc_session_open`, `protocol.OpenParams`, `self._doc`, `self._session`, `protocol.ProjectOpened`, `self._changes`

#### `Server._build_fonts`

```python
def _build_fonts(self, ctx: RequestContext | None=None) -> dict
```

Scan system fonts into the index (one at a time); the startup scan waits 2 seconds.

#### `Server.rpc_fonts_status`

```python
def rpc_fonts_status(self, mid, p: P.Empty)
```

`fonts.status`: number of faces and build state.

Calls: `protocol.FontsStatus`

#### `Server.rpc_fonts_rebuild`

```python
def rpc_fonts_rebuild(self, p: P.Empty, ctx: RequestContext)
```

`fonts.rebuild`: incremental rescan.

Calls: `protocol.FontsRebuilt`, `self._build_fonts`

#### `Server.rpc_fonts_covering`

```python
def rpc_fonts_covering(self, p: P.FontCoveringParams, ctx: RequestContext)
```

`fonts.covering`: embeddable fonts covering a text (unique by PostScript name).

Calls: `protocol.FontChoice`, `protocol.FontsCoveringResult`

#### `Server._line_crop`

```python
def _line_crop(self, d: _Doc, page: int, line: P.OcrLine, scale: float=300 / 72)
```

Render the area around an OCR line at 300 dpi; return image, crop box, character boxes and scale.

Calls: `mu`

#### `Server._line_crop.mu`

```python
def mu(pt)
```

Convert a PDF user-space point to MuPDF page coordinates.

#### `Server._clip_to_user`

```python
def _clip_to_user(self, d: _Doc, page: int, clip) -> list[float]
```

Convert the crop box back to PDF user coordinates.

#### `Server._raster_fit`

```python
def _raster_fit(self, d: _Doc, page: int, line: P.OcrLine, fonts: list[str], ctx: RequestContext, chosen: str='', need: bool=False)
```

Fit a line at the own resolution of the image it is in: the page image (image documents and scans), or the picture under it on a native page (a logo in a printed web page, `EditSession.picture_at`). Candidate fonts (plus usual Chinese faces), trim non-text, snap character boxes, re-rank and cache; text lighter than what is around it (light text on a dark ground) is fitted on the negative, and the record says `inverted`. None when there is no image to edit; with `need`, a picture that cannot be edited in place is refused with UNSUPPORTED and the reason.

Calls: `self._session`, `self._image_page`, `self.rpc_fonts_match`, `protocol.FontMatchParams`, `substitute.usual_faces`, `protocol.RpcFailure`, `_light_line`, `match.trim_to_text`, `match.CharBox`, `match._snap_to_gaps`, `match._binarize`, `inverse.rerank`, `raster_edit.params_to_dict`

#### `Server.rpc_render_fit`

```python
def rpc_render_fit(self, p: P.RenderFitParams, ctx: RequestContext)
```

`render.fit`: fit font parameters and output a re-drawn preview.

Calls: `self._doc`, `protocol.RpcFailure`, `self._raster_fit`, `raster_edit.params_from_dict`, `text_renderer.composite`, `text_renderer.render`, `self._prune_previews`, `self._fit_result`, `self._line_crop`, `match._snap_to_gaps`, `match._binarize`, `match.CharBox`, `inverse.rerank`, `self._clip_to_user`

#### `Server._fit_result`

```python
def _fit_result(self, out, rect, rep, ranked, bp, residual, scale, t) -> P.RenderFitResult
```

Format the fit as a reply (size in pt, quality grade).

Calls: `protocol.RenderFitResult`, `protocol.RankedFont`

#### `Server._with_donors`

```python
def _with_donors(self, d: _Doc, s: EditSession, page: int, line: P.OcrLine, text: str, base: dict, ctx: RequestContext) -> dict
```

Cut glyphs missing from the line out of other lines of the page (original pixels + OCR), running whole-page OCR first if needed; for a picture of a native page only lines inside the same picture, and from the negative for a line fitted on it.

Calls: `models.find_models`, `self._ocr_cache_path`, `self._ocr_page_to`, `raster_edit.donor_glyphs`

#### `Server._raster_args`

```python
def _raster_args(self, p, ctx)
```

Shared parameter checks and fitting for image edits; UNSUPPORTED without a picture ("this page has no image text to edit"), and UNSUPPORTED with the reason when a picture cannot be edited in place.

Calls: `self._doc`, `protocol.RpcFailure`, `self._raster_fit`

#### `Server.rpc_raster_check`

```python
def rpc_raster_check(self, p: P.RasterCheckParams, ctx: RequestContext)
```

`raster.check`: whether the image a line is in can be edited, judged as `_raster_fit` judges it before fitting (quick: no font is matched), so a popup can say why up front instead of offering an edit that can never be applied.

Calls: `self._doc`, `protocol.RpcFailure`, `protocol.RasterCheck`, `self._session`, `self._image_page`

#### `Server.rpc_raster_preview`

```python
def rpc_raster_preview(self, p: P.RasterPreviewParams, ctx: RequestContext)
```

`raster.preview`: preview new text in an image line (cancellable, optional draft).

Calls: `self._raster_args`, `self._with_donors`, `protocol.RpcFailure`, `self._prune_previews`, `protocol.RasterPreviewResult`

#### `Server.rpc_raster_commit`

```python
def rpc_raster_commit(self, p: P.RasterCommitParams, ctx: RequestContext)
```

`raster.commit`: apply an image text replacement; on a page with an invisible OCR text layer the layer is changed too, so search and copy match the image (`EditSession.raster_commit`).

Calls: `self._raster_args`, `protocol.RpcFailure`, `self._with_donors`, `protocol.RasterCommitResult`, `self._changes`

#### `Server.rpc_fonts_match`

```python
def rpc_fonts_match(self, p: P.FontMatchParams, ctx: RequestContext)
```

`fonts.match`: render the line as a grayscale image and find installed fonts that look like it.

Calls: `self._doc`, `protocol.RpcFailure`, `mu`, `match.CharBox`, `match.match`, `protocol.FontCandidate`, `protocol.FontMatchResult`

#### `Server.rpc_fonts_match.mu`

```python
def mu(pt)
```

Convert user coordinates to MuPDF page coordinates.

#### `Server._ocr`

```python
def _ocr(self) -> cf.ProcessPoolExecutor
```

Create the OCR process pool on first use.

Calls: `ocr.init_worker`

#### `Server._ocr_warm`

```python
def _ocr_warm(self) -> None
```

Preload OCR models in the background.

Calls: `models.find_models`, `self._ocr`, `ocr.warm`

#### `Server._wait`

```python
def _wait(self, fut: cf.Future, ctx: RequestContext)
```

Wait for a future while checking for cancellation.

#### `Server._ocr_cache_path`

```python
def _ocr_cache_path(self, d: _Doc, page: int, models: str, original: bool=False) -> Path
```

OCR result cache path (by content, page, edit revision, models, pipeline version).

#### `Server._flag`

```python
def _flag(self, d: _Doc, lines: list[dict]) -> tuple[list[P.OcrLine], str]
```

Flag suspicious other-script and low-confidence characters according to the document's script; never converts.

Calls: `script.detect`, `script.suspect_chars`, `script.counterparts`, `protocol.OcrChar`, `protocol.OcrLine`

#### `Server.rpc_ocr_status`

```python
def rpc_ocr_status(self, mid, p: P.Empty)
```

`ocr.status`: model availability and warm-up state.

Calls: `models.find_models`, `protocol.OcrStatus`

#### `Server._ocr_page_to`

```python
def _ocr_page_to(self, d: _Doc, path: str, page: int, cache: Path, ctx: RequestContext) -> dict
```

OCR a whole page of a file, write the cache atomically and tally the script.

Calls: `self._wait`, `self._ocr`, `ocr.run`, `ocr.OcrJob`

#### `Server.rpc_ocr_page`

```python
def rpc_ocr_page(self, p: P.OcrPageParams, ctx: RequestContext)
```

`ocr.page`: whole-page OCR (cache used when present).

Calls: `self._doc`, `protocol.RpcFailure`, `models.find_models`, `self._ocr_cache_path`, `self._ocr_page_to`, `self._flag`, `protocol.OcrPageResult`

#### `Server.rpc_ocr_at`

```python
def rpc_ocr_at(self, p: P.OcrAtParams, ctx: RequestContext)
```

`ocr.at`: recognise the line at a click; no OCR on native text pages, seal content reports seal; tilted lines re-read from the whole page.

Calls: `self._doc`, `protocol.RpcFailure`, `models.find_models`, `done`, `self._ocr_cache_path`, `_contains`, `answer`, `ocr.OcrJob`, `self._wait`, `self._ocr`, `ocr.run`, `_tilt`, `self._ocr_page_to`

#### `Server.rpc_ocr_at.done`

```python
def done(line, reason, cached=False)
```

Build the reply and add flags.

Calls: `self._flag`, `protocol.OcrAtResult`

#### `Server.rpc_ocr_at.answer`

```python
def answer(line, reason, cached=False)
```

Before replying, check whether the content belongs to a seal.

Calls: `ocr.OcrJob`, `self._wait`, `self._ocr`, `ocr.seal_check`, `done`

#### `Server._prune_previews`

```python
def _prune_previews(self, keep: int=40) -> None
```

Keep only the 40 newest preview images.

#### `Server.rpc_bench_write_report`

```python
def rpc_bench_write_report(self, p: P.BenchReportParams, ctx: RequestContext)
```

`bench.write_report`: write only to the file named by `REGLYPH_BENCH_OUT` at startup, never an open document.

Calls: `protocol.RpcFailure`, `self.rpc_core_stats`, `protocol.Empty`, `protocol.Ok`

#### `Server._priority`

```python
def _priority(self, r: _TileReq) -> tuple | None
```

Tile priority: nearer the visible range first, thumbnails first; None if too far or the document is closed.

#### `Server._schedule`

```python
def _schedule(self) -> None
```

Scheduler thread: drop stale requests and send tiles to the process pool by priority.

Calls: `self._priority`, `self.reply`, `tiles.render_tile`, `self._done`

#### `Server._done`

```python
def _done(self, r: _TileReq, fut: cf.Future) -> None
```

After a tile finishes, update counters and cache and reply.

Calls: `self.reply`, `protocol.TileResult`

### `_tilt`

```python
def _tilt(quad) -> float
```

Angle of a line's top edge from horizontal.

### `_contains`

```python
def _contains(quad, pt) -> bool
```

Whether a point is inside a convex quadrilateral.

### `_failure`

```python
def _failure(e: SessionError) -> RpcFailure
```

Turn a `SessionError` into the matching RPC error.

Calls: `protocol.RpcFailure`

### `NO_IMAGE_TEXT`, `PICTURE_REFUSED`

Reasons an image line cannot be edited (translated by the UI in `ui/src/edit/rasterErrors.ts`): `NO_IMAGE_TEXT` (no image to edit) and `PICTURE_REFUSED` (followed by why a picture cannot be edited in place).

### `_light_line`

```python
def _light_line(pixels, quad, light_text) -> bool
```

Whether the text of a line (its corners in image pixels) is lighter than the ground around it.

### `_history`

```python
def _history(s: EditSession) -> P.History
```

Convert session history into protocol models.

Calls: `protocol.History`, `protocol.EditInfo`

### `_sel_dict`

```python
def _sel_dict(sel) -> dict
```

Selection object to dict.

### `_to_sel`

```python
def _to_sel(m: P.Selection)
```

Protocol selection model back to `Selection`.

Calls: `edit_session.Selection`

### `_short`

```python
def _short(e: ValidationError) -> str
```

Condense a validation error to one line.

### `_worker_init`

```python
def _worker_init() -> None
```

Render process initialiser: point fd 1 at stderr so RPC is not polluted, watch the parent.

Calls: `_exit_with_parent`

### `_exit_with_parent`

```python
def _exit_with_parent(poll_s: float=0.5) -> None
```

Start a watcher thread; exit when the parent is gone. The Windows core always leaves with `os._exit` and never shuts its pools down, and Windows does not reparent an orphan (`os.getppid` stays the same), so the parent's sentinel from `multiprocessing` is watched as well (a process handle on Windows, a pipe on POSIX).

Calls: `watch`

#### `_exit_with_parent.watch`

```python
def watch() -> None
```

Check now and then whether the parent is still there; `os._exit(0)` when it is not.

Calls: `gone`

#### `_exit_with_parent.gone`

```python
def gone() -> bool
```

The parent process id changed, or the parent's sentinel says it has ended.

### `main`

```python
def main() -> None
```

Start the server: stderr as UTF-8, move the real stdin/stdout to private descriptors, then `serve`.

Calls: `Server`
