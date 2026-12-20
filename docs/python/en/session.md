# Edit session

[← Index](README.md) | [Guide](guide.md) | [中文](../session.md)

- [`core/src/reglyph_core/session/__init__.py`](#coresrcreglyph_coresession__init__py)
- [`core/src/reglyph_core/session/edit_session.py`](#coresrcreglyph_coresessionedit_sessionpy)
- [`core/src/reglyph_core/session/verify.py`](#coresrcreglyph_coresessionverifypy)
- [`core/src/reglyph_core/session/xmp.py`](#coresrcreglyph_coresessionxmppy)

## core/src/reglyph_core/session/__init__.py

Empty package marker.

Source: [core/src/reglyph_core/session/__init__.py](../../../core/src/reglyph_core/session/__init__.py)

## core/src/reglyph_core/session/edit_session.py

`EditSession` is the only way the UI edits. State is "original document + ordered edit records": any change first restores the affected pages and then replays the enabled edits in order, so the result does not depend on the path taken. The original file is never written; render processes read a working copy and page revision numbers tell the UI which tiles to fetch again.

Source: [core/src/reglyph_core/session/edit_session.py](../../../core/src/reglyph_core/session/edit_session.py)

### `class SessionError(Exception)`

Session error carrying an error code.

#### `SessionError.__init__`

```python
def __init__(self, code: str, message: str)
```

Store code and message.

### `class EditRecord`

One edit record (PDF text or image engine), storable in a project file.

Fields: `id`, `timestamp`, `page`, `op`, `start`, `end`, `old_text`, `new_text`, `layout`, `allow_overflow`, `enabled`, `kind`, `engine`, `raster`, `preferred_font`, `target`

An image edit's `raster` (engine `raster`) can carry `text_layer` (`op`, `start`, `end`, `old`, `new`): the change it also makes to the page's invisible text layer, replayed with the text edits in record order.

Send-behind edits (engine `send_behind`): `kind` is `image` or `shape`, `target` names the drawing to move (and its fill colour, for showing), and `old_text` and `new_text` both hold the text it hid.

#### `EditRecord.anchor`

```python
def anchor(self) -> Anchor
```

`Anchor` used to locate the original text in the content stream.

Calls: `editor.Anchor`

### `class Selection`

A piece of text the user selected, with its attributes.

Fields: `page`, `op`, `start`, `end`, `text`, `kind`, `rect`, `font`, `font_size`, `embedded`, `editable`, `reason`, `default_layout`

### `class _Cmd`

Undo / redo command (add, replace, toggle, batch).

Fields: `kind`, `before`, `after`, `batch`

### `class Match`

Search hit with context.

Fields: `selection`, `context`

### `class ApplyReport`

Status of each edit and new page revisions after a replay.

Fields: `statuses`, `page_revs`

### `_plain`

```python
def _plain(v)
```

Turn NumPy scalars and tuples into JSON-storable values.

### `_now`

```python
def _now() -> str
```

Current UTC time string.

### `_sha256`

```python
def _sha256(path: Path) -> str
```

File SHA-256, computed in chunks.

### `_raster_step`

```python
def _raster_step(raster: dict, old_text: str, new_text: str, layout: str) -> str
```

Serialise one image edit as cache key material; `text_layer` changes no pixels and is left out.

### `_xref`

```python
def _xref(rec: EditRecord) -> int
```

The picture of a native page an image edit changes (its image object), or 0 for the image of a scan or an image document.

### `_chain_seed`

```python
def _chain_seed(source_sha256: str, pno: int, xref: int=0) -> str
```

Where an image edit cache chain starts: the source file, the page and the picture.

### `_changed_words`

```python
def _changed_words(old: str, new: str) -> tuple[int, int, int] | None
```

Where two versions of a line differ, widened to whole words (runs of non-space characters): (start, end in `old`, end in `new`), or None when they are the same.

### `class RasterCache`

LRU cache of page images at each state of the image edit chain, with a memory limit (512 MB by default).

#### `RasterCache.__init__`

```python
def __init__(self, budget_bytes: int=512 << 20)
```

Set the limit.

#### `RasterCache.get`

```python
def get(self, key: str)
```

Fetch and mark as recently used.

#### `RasterCache.put`

```python
def put(self, key: str, pixels, status: str) -> None
```

Store a read-only array; evict least recently used beyond the limit (shared arrays counted once).

#### `RasterCache.clear`

```python
def clear(self) -> None
```

Empty it.

### `class EditSession`

Edit session of one document.

#### `EditSession.__init__`

```python
def __init__(self, source: Path, work_dir: Path, source_sha256: str | None=None, font_index=None, recovery_path: Path | None=None)
```

Open the document, create the `PdfEditor` and caches, set up work folder and recovery file.

Calls: `_sha256`, `RasterCache`, `editor.PdfEditor`, `self._fallbacks`

#### `EditSession._fallbacks`

```python
def _fallbacks(self, doc)
```

With a font index, create the missing-glyph fallback provider.

Calls: `embed.FallbackFonts`

#### `EditSession.is_signed`

```python
def is_signed(self) -> bool
```

Whether the PDF has digital signatures.

#### `EditSession._open`

```python
def _open(self)
```

Context manager: hold the document lock; refuse if closed.

Calls: `SessionError`

#### `EditSession.close`

```python
def close(self) -> None
```

Wait for work in progress, close the document and delete working files.

Calls: `self._prefix`

#### `EditSession.page_image`

```python
def page_image(self, pno: int, doc=None, cache=None, xref: int=0)
```

Load and cache the image under a page (scan or image file); with `xref`, that picture of a native page (cached under `(page, xref)`).

Calls: `raster.load`, `SessionError`

#### `EditSession.picture_at`

```python
def picture_at(self, pno: int, quad_user) -> int
```

The image object of the picture under a line of a native page (user-space corners), checked for editing in place: `raster.find_picture`, and text the page itself draws over the picture is refused (it is not the picture's pixels); otherwise `SessionError` says why. Loads the picture with the document lock held.

Calls: `self._open`, `self._to_mu`, `raster.find_picture`, `SessionError`, `self.page_image`

#### `EditSession.user_to_px`

```python
def user_to_px(self, pno: int, pts, xref: int=0)
```

PDF user coordinates to pixels of the page's image (or of picture `xref`).

Calls: `self.page_image`

#### `EditSession.px_rect_to_user`

```python
def px_rect_to_user(self, pno: int, bbox, xref: int=0) -> tuple[float, float, float, float]
```

A pixel rectangle of the image (or picture `xref`) to user coordinates.

Calls: `self.page_image`

#### `EditSession.raster_geometry`

```python
def raster_geometry(self, pno: int, quad_user, chars_user, xref: int=0) -> dict
```

Convert an OCR line and its character boxes to image-pixel geometry (the format stored in edit records); a picture of a native page also records its image object `xref`.

Calls: `self.user_to_px`

#### `EditSession._raster_apply`

```python
def _raster_apply(self, im, rec_raster: dict, old_text: str, new_text: str, layout: str, allow_overflow: bool, dry_run: bool=False)
```

Rebuild geometry and parameters from a record and call `render.raster_edit.apply`.

Calls: `raster_edit.LineGeometry`, `raster_edit.apply`, `raster_edit.params_from_dict`

#### `EditSession.raster_preview`

```python
def raster_preview(self, pno: int, rec_raster: dict, old_text: str, new_text: str, layout: str, allow_overflow: bool, out_dir: Path, cancelled=None, draft: bool=False) -> dict
```

Make an image edit preview; a full-quality result without overflow is cached for reuse by commit.

Calls: `_plain`, `self._open`, `interrupt.scope`, `self.page_image`, `self._raster_apply`, `self._next_key`, `self.px_rect_to_user`

#### `EditSession.raster_commit`

```python
def raster_commit(self, pno: int, rec_raster: dict, old_text: str, new_text: str, layout: str, allow_overflow: bool) -> tuple[dict, ApplyReport]
```

Check (or reuse the preview), add an image edit record and replay. On a page with an invisible text layer the record also carries the layer change from `_text_layer_edit`; the result's `detail` says why the layer could not follow (usually empty).

Calls: `_plain`, `self._open`, `self.page_image`, `self._next_key`, `self._raster_apply`, `self._text_layer_edit`, `ApplyReport`, `EditRecord`, `_now`, `_Cmd`, `self._do`, `self._replay`

#### `EditSession._text_layer_edit`

```python
def _text_layer_edit(self, pno: int, im, rec_raster: dict, old_text: str, new_text: str) -> tuple[dict | None, str]
```

The change an image edit makes to the page's invisible text layer (a searchable scan's OCR text), so that search and copy find what the image now shows. The changed words of the line (`_changed_words`) are looked for in the invisible text over the line, the occurrence nearest to where they sit in the line is taken, and the change is dry-run. When they are not found (OCR often leaves out spaces the layer has, reading "NT$21,950元" where the layer has "NT$ 21,950 元"), `_spaceless_layer_edit` looks again ignoring spaces and changes only the characters that differ, so the layer keeps its own spacing. Returns (anchor and new text, or None; a note when the layer could not follow). With no text layer over the line it does nothing and says nothing; when there is one but it reads the words otherwise or splits them up, or cannot take the new text, the note says so.

Calls: `_changed_words`, `editor.Anchor`, `editor.Layout`, `self._spaceless_layer_edit`

#### `EditSession._spaceless_layer_edit`

```python
def _spaceless_layer_edit(m, line, want_x: float, old_seg: str, new_seg: str) -> tuple[int, int, int, str] | None
```

(Static.) `old_seg` found in one operator of the invisible text over `line`, with spaces ignored on both sides: (operator, start, end, new text) covering only the characters that differ, so the layer keeps its own spacing ("NT$ 21,950 元" becomes "NT$ 22,950 元", not "NT$22,950元"). When characters are only added or only removed, a neighbouring character goes along so neither side is empty. The occurrence nearest to `want_x` wins; None when it is not there or only spaces changed.

#### `EditSession._next_key`

```python
def _next_key(self, pno: int, rec_raster: dict, old_text: str, new_text: str, layout: str) -> str
```

Cache key of "currently enabled image edits plus this one".

Calls: `_xref`, `self._chain`, `_chain_seed`, `_raster_step`, `_plain`

#### `EditSession._prefix`

```python
def _prefix(self) -> str
```

File name prefix of this session's working files.

#### `EditSession._to_mu`

```python
def _to_mu(self, pno: int, x: float, y: float) -> tuple[float, float]
```

User point to MuPDF coordinates.

#### `EditSession._rect_to_user`

```python
def _rect_to_user(self, pno: int, r) -> tuple[float, float, float, float]
```

MuPDF rectangle to user coordinates.

#### `EditSession.page_is_scan`

```python
def page_is_scan(self, pno: int) -> bool
```

Whether a page is a scanned image whose text, if any, is not drawn (`opener.page_is_scan`), judged on the original file and cached per page: edits do not change what kind a page is. Always true for image documents.

Calls: `opener.page_is_scan`

#### `EditSession._hidden_reason`

```python
def _hidden_reason(self, pno: int, op: int, start: int, end: int) -> str
```

Why the glyphs [start, end) of an operator are not edited as text, or "" when they may be. When some of them are invisible (render mode 3) and lie over an image, they are the OCR text layer of a searchable scan: editing that alone would make search and copy disagree with what the page shows. Returns `HIDDEN_ON_SCAN` (edit the image instead) when the page is a scan, `HIDDEN_ON_MIXED` (ReGlyph edits an image only on a page that is one scanned image) when it also has drawn text. Invisible text over nothing is edited as usual.

Calls: `self.page_is_scan`

#### `EditSession._refuse_hidden`

```python
def _refuse_hidden(self, sel: Selection) -> dict | None
```

For a selection of invisible text over an image, an `unsupported` result with the reason (shaped like `_outcome_dict`); otherwise None. `preview`, `commit` and `replace_all` check with it first.

Calls: `self._hidden_reason`

#### `EditSession.select`

```python
def select(self, pno: int, x: float, y: float, mode: str='word') -> Selection | None
```

Select character / word / line at a point; returns a read-only selection with the reason on non-editable pages; whole-number selections default to right or decimal alignment. A click on the invisible text of a searchable scan returns None, so the app reads the line from the image (`ocr.at`) and edits the image; on a page that also has drawn text it returns a read-only selection with the reason from `_hidden_reason`.

Calls: `self._open`, `SessionError`, `self._to_mu`, `self._raw_hit`, `Selection`, `self._rect_to_user`, `self._expand`

#### `EditSession._raw_hit`

```python
def _raw_hit(self, pno, xm, ym)
```

Find the clicked character directly from texttrace on non-editable pages.

#### `EditSession._expand`

```python
def _expand(text: str, i: int, mode: str) -> tuple[int, int, str]
```

Grow from the hit character to a word, number, CJK run or whole line.

Calls: `numbers.parse_format`, `numbers.find_number`, `cls`

#### `EditSession._expand.cls`

```python
def cls(c: str) -> str
```

Character class (space, Han, alphanumeric word, punctuation).

#### `EditSession._prepare`

```python
def _prepare(self, sel: Selection, new_text: str) -> tuple[str, str]
```

In number mode, rewrite the user's input in the original's format.

Calls: `numbers.reformat`

#### `EditSession.preview`

```python
def preview(self, sel: Selection, new_text: str, layout: str | None, scale: float, out_dir: Path, allow_overflow: bool=False, preferred_font: str | None=None) -> dict
```

Apply temporarily, render the area to PNG, then restore the content stream. Invisible text over an image is not previewed (`_refuse_hidden`).

Calls: `self._prepare`, `editor.Layout`, `self._open`, `editor.Anchor`, `self._outcome_dict`, `self._user_rect_to_mu`, `self._rect_to_user`

#### `EditSession._user_rect_to_mu`

```python
def _user_rect_to_mu(self, pno, rect)
```

User rectangle to MuPDF rectangle.

#### `EditSession._outcome_dict`

```python
def _outcome_dict(o: EditOutcome, text: str) -> dict
```

Turn an `EditOutcome` into a reply dict.

#### `EditSession.commit`

```python
def commit(self, sel: Selection, new_text: str, layout: str | None=None, allow_overflow: bool=False, preferred_font: str | None=None) -> tuple[dict, ApplyReport]
```

Refuse invisible text over an image (`_refuse_hidden`), then dry-run; rewrite the earlier record if the text came from an earlier edit, else add one, then replay.

Calls: `self._prepare`, `editor.Layout`, `self._open`, `editor.Anchor`, `self._outcome_dict`, `ApplyReport`, `_now`, `_Cmd`, `EditRecord`, `self._do`, `self._replay`

#### `EditSession._do`

```python
def _do(self, cmd: _Cmd) -> None
```

Apply a command to the record list.

#### `EditSession._undo_cmd`

```python
def _undo_cmd(self, cmd: _Cmd) -> None
```

Apply a command in reverse.

#### `EditSession.undo`

```python
def undo(self) -> ApplyReport
```

Undo one step and replay.

Calls: `self._open`, `ApplyReport`, `self._undo_cmd`, `self._replay`, `self._cmd_pages`

#### `EditSession.redo`

```python
def redo(self) -> ApplyReport
```

Redo one step and replay.

Calls: `self._open`, `ApplyReport`, `self._do`, `self._replay`, `self._cmd_pages`

#### `EditSession._cmd_pages`

```python
def _cmd_pages(cmd: _Cmd) -> set[int]
```

Pages a command affects.

#### `EditSession.find`

```python
def find(self, query: str, case_sensitive: bool=False, pages: list[int] | None=None, limit: int=2000, cancelled=None, regex: bool=False, replacement: str | None=None) -> tuple[list[Match], bool]
```

Search native text page by page (normalised, within one text operator), at most 2000 hits, cancellable. With `regex`, the query is a regular expression (empty matches skipped), checked before an image document returns no hits, and run in a child process with a time limit (`regex_worker.search`); a `replacement` template is expanded per match into `Match.replacement`. An invalid pattern or template, or one that runs too long, raises `invalid_params`. Invisible text over an image is still found, but its selection is marked not editable with the reason (`_hidden_reason`).

Calls: `normalize.for_matching`, `pattern.compile_pattern`, `pattern.check_template`, `SessionError`, `self._open`, `regex_worker.search`, `pattern.expand_spans`, `Selection`, `self._rect_to_user`, `Match`

#### `EditSession.replace_all`

```python
def replace_all(self, selections: list[Selection], new_text: str, layout: str | None=None, allow_overflow: bool=False, dry_run: bool=False, preferred_font: str | None=None, texts: list[str] | None=None) -> tuple[list[dict], ApplyReport]
```

Batch replace: dry-run each first (invisible text over an image gets `unsupported` and the reason); when applying, those that pass form one undo step. `texts` gives each selection its own new text (a regex replacement).

Calls: `self._open`, `editor.Layout`, `editor.Anchor`, `self._outcome_dict`, `ApplyReport`, `EditRecord`, `_now`, `_Cmd`, `self._do`, `self._replay`

#### `EditSession._covers`

```python
def _covers(self, pno: int) -> list
```

The page's drawings that hide text (zorder covers), kept per page revision.

Calls: `zorder.find_covers`

#### `EditSession._cover_dict`

```python
def _cover_dict(self, pno: int, c) -> dict
```

A cover as the RPC gives it (the target as a string, areas in user space).

Calls: `self._rect_to_user`

#### `EditSession._target`

```python
def _target(target) -> dict
```

Read a target back (a string or a dict); anything `covers_at` did not give is refused.

Calls: `SessionError`

#### `EditSession.covers_on`

```python
def covers_on(self, pno: int) -> list[dict]
```

Every drawing on the page that hides text (images, shapes and lines in drawing order, then annotations), as `covers_at` gives them.

Calls: `self._open`, `SessionError`, `self._cover_dict`, `self._covers`

#### `EditSession.covers_at`

```python
def covers_at(self, pno: int, x: float, y: float) -> list[dict]
```

The drawings (an image, an opaque shape or line, or an annotation) drawn after the text under user-space point (x, y) and hiding it, each with what `send_behind` needs and, if it cannot be moved, why.

Calls: `self._open`, `SessionError`, `self._to_mu`, `self._covers`, `self._cover_dict`

#### `EditSession.send_behind_preview`

```python
def send_behind_preview(self, pno: int, target, scale: float, out_dir: Path) -> dict
```

Render the area a send_behind edit would change, without keeping it (the streams and keys it changed are put back).

Calls: `self._target`, `self._open`, `zorder.send_behind`, `self.editor.invalidate`, `self._rect_to_user`

#### `EditSession.send_behind`

```python
def send_behind(self, pno: int, target) -> tuple[dict, ApplyReport]
```

Move a drawing that hides text behind that text, as an edit of its own (it can be undone or turned off).

Calls: `self._target`, `self._open`, `zorder.match`, `self._covers`, `EditRecord`, `_Cmd`, `self._do`, `self._replay`

#### `EditSession.set_enabled`

```python
def set_enabled(self, edit_id: str, enabled: bool) -> ApplyReport
```

Toggle one edit.

Calls: `self._open`, `SessionError`, `ApplyReport`, `_Cmd`, `self._do`, `self._replay`

#### `EditSession.history`

```python
def history(self) -> dict
```

Records, statuses and whether undo / redo are possible.

#### `EditSession._apply_records`

```python
def _apply_records(self, editor: PdfEditor, pages: set[int], images: dict | None=None) -> dict[str, str]
```

Restore the given pages, then apply image and text edits in order: every image of the page with image edits (or already loaded) is restored and replayed on its own (0 for a scan's image, a picture of a native page by its `xref`); when a picture can no longer be edited in place (a project opened on another file) its edits are marked `conflict`. The `text_layer` an image edit carries is applied to the invisible text layer in record order, with results in `self.layer_statuses`; images are written back after the text edits, then send-behind edits are applied, and the statuses returned. With the session's own editor, records the area each PDF text edit changed (`self.areas`, MuPDF page space) for checking a saved copy.

Calls: `_xref`, `self.page_image`, `raster.restore`, `self._replay_raster`, `editor.Layout`, `raster.write_back`, `self._apply_send_behind`

#### `EditSession._apply_send_behind`

```python
def _apply_send_behind(self, editor: PdfEditor, pno: int) -> dict[str, str]
```

Move the drawings of the page's send-behind edits, in order, after its text edits (a move adds no text operator, so text anchors stay valid); record the area each changed.

Calls: `zorder.send_behind`, `editor.keep_stream`, `editor.keep_key`, `editor.invalidate`

#### `EditSession._chain`

```python
def _chain(self, pno: int, recs, xref: int=0) -> list[str]
```

Content hash keys of the page image (or picture `xref`) after each image edit.

Calls: `_chain_seed`, `_raster_step`

#### `EditSession._replay_raster`

```python
def _replay_raster(self, pno: int, im, recs, xref: int=0) -> dict[str, str]
```

Replay the image edits of one image of the page from the longest cached prefix.

Calls: `self._chain`, `self._raster_apply`

#### `EditSession._replay`

```python
def _replay(self, pages: set[int]) -> ApplyReport
```

Replay, bump page revisions, write the working copy, auto-save recovery.

Calls: `self._apply_records`, `self._write_working_copy`, `self._autosave`, `ApplyReport`

#### `EditSession._autosave`

```python
def _autosave(self) -> None
```

Save a recovery project when there are records, else delete it; failures are logged and never block editing.

Calls: `self.save_project`

#### `EditSession.discard_recovery`

```python
def discard_recovery(self) -> None
```

Delete the recovery file.

#### `EditSession._write_working_copy`

```python
def _write_working_copy(self) -> None
```

Write the working copy read by render processes, keeping the current and previous one.

Calls: `self._prefix`, `self._image_pixmap`

#### `EditSession._image_pixmap`

```python
def _image_pixmap(self) -> pymupdf.Pixmap
```

Pixmap of an edited image document, keeping its dpi.

Calls: `self.page_image`

#### `EditSession.save_as`

```python
def save_as(self, out: Path, xmp: bool=True, text_lines: list | None=None) -> dict
```

Save as a new file: refuses to overwrite the original (with a password, the user's file `shown` too); with a password the copy is encrypted with it (`_encryption`, see [Password-protected PDFs](../../en/pdf-password.md)); signed PDFs use an incremental update to keep the signed revision, others write a copy and compact it; optional XMP record. Keeps what the copy should show (`_verify_plan`) for `verify_saved`.

Calls: `SessionError`, `self._save_image_as`, `self._open`, `self.is_signed`, `editor.PdfEditor`, `self._fallbacks`, `self._apply_records`, `xmp.add_edit_record`, `_now`, `self._verify_plan`, `self.discard_recovery`

#### `EditSession._verify_plan`

```python
def _verify_plan(self) -> tuple[list, list, int]
```

What a copy written now should show (call with the document lock held): the area of each applied edit (a PDF text edit's recorded area, or the raster line's quad), text checks for PDF text edits and for image edits' changes to the invisible text layer, and how many edits were applied.

Calls: `verify.Band`, `verify.TextCheck`, `self.page_image`

#### `EditSession.verify_saved`

```python
def verify_saved(self, saved: Path, cancelled=None) -> dict
```

Compare a file written by `save_as` with the original, against the plan taken when that copy was written (an edit or undo since does not change the check; another file gets the current plan); rectangles returned in user space. The document lock is held only to read the plan and convert the result, so the document stays usable while both files render. The result also gives `unchecked` and the number of `edits` checked against.

Calls: `self._open`, `self._verify_plan`, `verify.compare`, `self._rect_to_user`

#### `EditSession._save_image_as`

```python
def _save_image_as(self, out: Path, tmp: Path, enabled, xmp: bool, t0: float) -> dict
```

Save an image document as PNG / JPEG / TIFF / WebP / BMP or PDF.

Calls: `self._open`, `self._image_pixmap`, `self.page_image`, `SessionError`, `xmp.add_edit_record`, `_now`, `self._verify_plan`, `self.discard_recovery`

#### `EditSession.save_project`

```python
def save_project(self, path: Path) -> str
```

Write source path, hash and edit records into a `.reglyph` (zip). The source is named relative to the project file (`project_source_ref`), so a shared project reveals no folder of the maker's machine and a project moved together with its source still opens.

Calls: `project_source_ref`, `_now`

#### `EditSession.project_source`

```python
def project_source(project: Path, manifest: dict) -> Path
```

The source file a project names: its `source_path` joined to the project's folder (absolute in projects saved before 0.1.6, which join unchanged).

#### `EditSession.read_project`

```python
def read_project(path: Path) -> tuple[dict, list[EditRecord]]
```

Read and validate a project file.

Calls: `SessionError`, `EditRecord`

#### `EditSession.load_records`

```python
def load_records(self, records: list[EditRecord], acknowledged: bool=False) -> ApplyReport
```

Replace the current state with a project's records and replay.

Calls: `self._open`, `self._replay`, `ApplyReport`

## core/src/reglyph_core/session/verify.py

Check a saved copy against its original: renders every page of both files in colour and reports changes outside the areas the applied edits changed (give or take a little for anti-aliasing); for PDF text edits, checks that the old text is extractable fewer times and the new text as often as written, spacing compared loosely. A copy MuPDF cannot open (WebP) is read with OpenCV; only when neither can read it is it reported as not checked.

Source: [core/src/reglyph_core/session/verify.py](../../../core/src/reglyph_core/session/verify.py)

### `class Band`

The area one edit changed (x0, y0, x1, y1 in unrotated MuPDF page space).

#### `Band.padded`

```python
def padded(self) -> pymupdf.Rect
```

The area with room for anti-aliasing and glyphs drawn a little past their boxes: a quarter of the line height up and down, half of it sideways, at least 2 pt.

### `class TextCheck`

One edit of PDF text to check: page, old and new text.

### `class Report`

The result: pages, changed pages, changes outside the edits, text issues, why pixels were not compared (`mismatch`), why nothing was compared (`unchecked`: a file could not be read back), cancelled; `ok` when there is nothing to report.

### `_render`

```python
def _render(page: pymupdf.Page, zoom: float) -> np.ndarray
```

Render a page in colour (RGB) at the given zoom.

### `changed_boxes`

```python
def changed_boxes(a: pymupdf.Page, b: pymupdf.Page, expected: list[pymupdf.Rect]=(), threshold: int=THRESHOLD) -> tuple[bool, list[tuple[float, float, float, float]]]
```

Whether two renderings differ at all (any colour channel by more than `threshold`), and the boxes (unrotated MuPDF page space of the first page) where they differ outside the `expected` areas, which are turned with the page and masked; the second page is rendered to the same pixel size.

Calls: `_render`

### `_open`

```python
def _open(path: Path) -> pymupdf.Document
```

Open a file with MuPDF, or, for an image format MuPDF does not read (WebP), decode it with OpenCV into a one-page image document.

### `_squash`

```python
def _squash(s: str) -> str
```

Collapse runs of white space into one space.

### `_count`

```python
def _count(page_text: str, s: str) -> int
```

How often a text occurs in a page's extracted text, spacing squashed.

Calls: `_squash`

### `compare`

```python
def compare(original: Path, saved: Path, bands: list[Band]=(), texts: list[TextCheck]=(), cancelled=None) -> Report
```

Compare two files page by page: page count and shape, changed boxes outside the padded areas of the given bands (a looser threshold for a copy saved as JPEG), and the text checks. A file that cannot be read back is reported as `unchecked`, not guessed.

Calls: `Report`, `_open`, `changed_boxes`, `_squash`, `text_of`, `_count`

#### `compare.text_of`

```python
def text_of(doc, cache, pno)
```

A page's extracted text, spacing squashed, read once per file.

Calls: `_squash`

## core/src/reglyph_core/session/xmp.py

XMP edit record of exported files: only version, number of edits and time, no document content; own namespace.

Source: [core/src/reglyph_core/session/xmp.py](../../../core/src/reglyph_core/session/xmp.py)

### `_description`

```python
def _description(version: str, edits: int, when: str) -> str
```

Build an RDF description.

### `add_edit_record`

```python
def add_edit_record(existing: str, version: str, edits: int, when: str) -> str
```

Add (or replace the old) ReGlyph record, keeping other XMP content.

Calls: `_description`
