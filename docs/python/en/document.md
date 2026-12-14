# Opening documents, native PDF editing and image documents

[← Index](README.md) | [Guide](guide.md) | [中文](../document.md)

- [`core/src/reglyph_core/document/__init__.py`](#coresrcreglyph_coredocument__init__py)
- [`core/src/reglyph_core/document/opener.py`](#coresrcreglyph_coredocumentopenerpy)
- [`core/src/reglyph_core/document/pdf/__init__.py`](#coresrcreglyph_coredocumentpdf__init__py)
- [`core/src/reglyph_core/document/pdf/content_stream.py`](#coresrcreglyph_coredocumentpdfcontent_streampy)
- [`core/src/reglyph_core/document/pdf/editor.py`](#coresrcreglyph_coredocumentpdfeditorpy)
- [`core/src/reglyph_core/document/pdf/font_codec.py`](#coresrcreglyph_coredocumentpdffont_codecpy)
- [`core/src/reglyph_core/document/pdf/mupdf_backend.py`](#coresrcreglyph_coredocumentpdfmupdf_backendpy)
- [`core/src/reglyph_core/document/pdf/zorder.py`](#coresrcreglyph_coredocumentpdfzorderpy)
- [`core/src/reglyph_core/document/raster.py`](#coresrcreglyph_coredocumentrasterpy)

## core/src/reglyph_core/document/__init__.py

Empty package marker.

Source: [core/src/reglyph_core/document/__init__.py](../../../core/src/reglyph_core/document/__init__.py)

## core/src/reglyph_core/document/opener.py

Opens a file as a viewable document (PDF or image). Runs in the request thread pool because hashing large files takes time.

Source: [core/src/reglyph_core/document/opener.py](../../../core/src/reglyph_core/document/opener.py)

### `content_key`

```python
def content_key(path: Path, progress: Callable[[int, int], None] | None=None, cancelled: Callable[[], bool] | None=None) -> str
```

SHA-256 prefix of the file content, computed in chunks as the cache key; progress and cancellation.

Calls: `protocol.RpcFailure`

### `probe`

```python
def probe(path: Path) -> dict
```

Check file type and password; return page sizes and coordinate matrices, the signed flag, and whether the first page is a scan (only a hint to warm up OCR early); raise `RpcFailure` if unsupported.

Calls: `protocol.RpcFailure`, `page_is_scan`

### `page_is_scan`

```python
def page_is_scan(page) -> bool
```

Whether a PDF page is a scanned image with no text layer. Each page is judged by itself: a PDF can mix native pages and scans; a scan with an OCR text layer counts as native text.

## core/src/reglyph_core/document/pdf/__init__.py

Empty package marker.

Source: [core/src/reglyph_core/document/pdf/__init__.py](../../../core/src/reglyph_core/document/pdf/__init__.py)

## core/src/reglyph_core/document/pdf/content_stream.py

Small PDF content stream tokenizer: finds the string operands of text operators (Tj, TJ, ', "), their exact byte ranges and the text state at that moment, so the editor changes only a few bytes.

Source: [core/src/reglyph_core/document/pdf/content_stream.py](../../../core/src/reglyph_core/document/pdf/content_stream.py)

### `class Token`

One token: kind, byte range, decoded value.

Fields: `kind`, `start`, `end`, `value`

### `class ShowString`

One string operand of a text-showing operator.

Fields: `stream_index`, `token`, `font_resource`, `operator`

### `_read_literal`

```python
def _read_literal(data: bytes, i: int) -> tuple[bytes, int]
```

Decode a `( )` string (escapes, octal, nested parentheses, line continuation).

### `tokenize`

```python
def tokenize(data: bytes) -> Iterator[Token]
```

Split a content stream into tokens (comments, hex strings, names, inline images skipped); tolerates stray delimiters.

Calls: `_read_literal`, `Token`

### `show_strings`

```python
def show_strings(streams: list[bytes]) -> tuple[list[ShowString], list[str]]
```

List all text strings with their fonts in drawing order and note constructs not followed (such as Form XObjects).

Calls: `tokenize`, `ShowString`

### `encode_string_token`

```python
def encode_string_token(original: Token, raw: bytes) -> bytes
```

Serialise new bytes in the original syntax (literal or hex).

### `class TextState`

Text state that affects spacing (font, size, Tc, Tw, Tz, Ts).

Fields: `font`, `size`, `char_spacing`, `word_spacing`, `h_scale`, `rise`

### `class TextOp`

One text-showing operator and the byte ranges needed to rewrite it.

Fields: `ordinal`, `stream_index`, `operator`, `operand_span`, `operator_span`, `members`, `state`

#### `TextOp.strings`

```python
def strings(self) -> list[Token]
```

The string members of the operand.

### `_num`

```python
def _num(tok) -> float | None
```

Float value of a numeric token.

### `text_ops`

```python
def text_ops(streams: list[bytes]) -> tuple[list[TextOp], list[str]]
```

Walk all streams of a page, tracking q/Q and text state; return every `TextOp` and notes.

Calls: `TextState`, `tokenize`, `_num`, `TextOp`

## core/src/reglyph_core/document/pdf/editor.py

Native PDF text editing. The unit is one text-showing operator: a contiguous run of glyphs in it is rewritten, untouched strings keep their original bytes, and TJ spacing places things according to the layout mode. Refuses rather than guesses: stream and texttrace disagree, missing glyph, not enough room.

Source: [core/src/reglyph_core/document/pdf/editor.py](../../../core/src/reglyph_core/document/pdf/editor.py)

### `class Layout(str, Enum)`

How new text is placed relative to the old (left, right, centre, decimal, fit the box).

### `class EditStatus(str, Enum)`

Edit outcome status.

### `class NotEditable(Exception)`

The page or operator cannot be edited safely.

### `class GlyphInfo`

One glyph on the page (operator, code, character, box, origin).

Fields: `op`, `index`, `code`, `char`, `bbox`, `origin`

### `class PageModel`

Parsed form of one page.

Fields: `ops`, `stream_xrefs`, `glyphs`, `by_op`, `span_of`, `problem`

### `class Anchor`

Locates text by (page, operator, glyph range, expected text).

Fields: `page`, `op`, `start`, `end`, `text`

### `class EditOutcome`

Replacement result: status, width difference, overflow, missing characters, fallback font used, new position.

Fields: `status`, `detail`, `width_delta_pt`, `overflow_pt`, `missing`, `fallback_font`, `substituted`, `anchor`, `rect_mu`

### `_fmt_num`

```python
def _fmt_num(x: float) -> bytes
```

Format a number as compact PDF bytes.

### `class PdfEditor`

Edits an open PyMuPDF document in place; the caller holds the lock.

#### `PdfEditor.__init__`

```python
def __init__(self, doc: pymupdf.Document, fallback=None)
```

Set up document, fallback fonts, lock, font codec cache, LRU page model cache and original stream backups.

#### `PdfEditor._codec`

```python
def _codec(self, page: pymupdf.Page, resource: str) -> FontCodec
```

Get and cache the `FontCodec` of a page font resource.

Calls: `font_codec.UnsupportedFont`, `font_codec.load_codec`

#### `PdfEditor.codec_for`

```python
def codec_for(self, pno: int, op: TextOp) -> FontCodec
```

Codec of the font used by an operator.

Calls: `NotEditable`, `self._codec`

#### `PdfEditor.op_codes`

```python
def op_codes(self, pno: int, op: TextOp) -> list[int]
```

All character codes in an operator.

Calls: `self.codec_for`

#### `PdfEditor.page_model`

```python
def page_model(self, pno: int) -> PageModel
```

Parse a page: pair content stream codes with texttrace glyphs; at most 32 pages cached.

Calls: `content_stream.text_ops`, `self.op_codes`, `GlyphInfo`, `PageModel`

#### `PdfEditor.invalidate`

```python
def invalidate(self, pno: int) -> None
```

Drop one page's cache.

#### `PdfEditor.glyph_at`

```python
def glyph_at(self, pno: int, x_mu: float, y_mu: float) -> tuple[PageModel, int] | None
```

The glyph whose centre is nearest a point.

Calls: `self.page_model`

#### `PdfEditor.op_text`

```python
def op_text(self, pno: int, op: int) -> str
```

Text drawn by an operator.

Calls: `self.page_model`

#### `PdfEditor._own_glyphs`

```python
def _own_glyphs(self, pno: int, resource: str) -> dict[str, list]
```

Collect outlines of characters drawn with the original font on this page (to size and classify a substitute).

Calls: `self.page_model`, `self.codec_for`

#### `PdfEditor._match_size`

```python
def _match_size(self, own: dict[str, list], face, new_text: str) -> SizeMatch
```

Compare original and substitute outlines to get scale and baseline shift.

Calls: `shape.reference_kind`, `embed.outlines`, `shape.match_size`

#### `PdfEditor._save_original`

```python
def _save_original(self, xref: int) -> None
```

Back up streams before the first modification.

#### `PdfEditor.keep_stream`

```python
def keep_stream(self, pno: int, xref: int) -> None
```

Remember a stream's bytes before an edit of the page first changes it: one of the page's content streams, or a form the page draws, which `restore_page` then puts back too.

Calls: `self._save_original`

#### `PdfEditor.restore_page`

```python
def restore_page(self, pno: int) -> None
```

Restore a page's content streams, and the forms its edits changed, to the unedited state.

Calls: `self.invalidate`

#### `PdfEditor.touched_pages`

```python
def touched_pages(self) -> set[int]
```

Pages that were modified.

#### `PdfEditor.resolve`

```python
def resolve(self, anchor: Anchor) -> Anchor | None
```

Find the original text again from an anchor (tolerating offsets from earlier edits); None if not unique.

Calls: `self.page_model`, `self.op_text`, `Anchor`

#### `PdfEditor.replace`

```python
def replace(self, anchor: Anchor, new_text: str, layout: Layout=Layout.ALIGN_LEFT, allow_overflow: bool=False, dry_run: bool=False, preferred_font: str | None=None) -> EditOutcome
```

Core replacement: check missing characters (choose a fallback if needed), compute width difference and layout shift, check free space; dry-run only reports, otherwise rewrite the stream.

Calls: `self.page_model`, `EditOutcome`, `self.resolve`, `self.codec_for`, `shape.SizeMatch`, `self._own_glyphs`, `shape.class_from_strokes`, `self._match_size`, `adv`, `fb_adv`, `upto_dot`, `self._free_space`, `Anchor`, `self._replace_with_fallback`, `self._fill_widths`, `self._build_operand`, `self._write`

#### `PdfEditor.replace.adv`

```python
def adv(code: int) -> float
```

Advance of an original font code (including spacing).

#### `PdfEditor.replace.fb_adv`

```python
def fb_adv(ch: str) -> float
```

Advance of a fallback font character (full-width keeps the pitch).

Calls: `shape.is_full_width`

#### `PdfEditor.replace.upto_dot`

```python
def upto_dot(codes, text, width=None)
```

Total width before the decimal point.

Calls: `adv`

#### `PdfEditor._fill_widths`

```python
def _fill_widths(self, codec: FontCodec, fill: dict[int, float]) -> None
```

Give glyphs whose declared PDF width is 0 or missing their real width from the font program, and reset MuPDF's font cache.

Calls: `_fmt_num`, `self.invalidate`

#### `PdfEditor._free_space`

```python
def _free_space(self, m: PageModel, a: Anchor, sx0: float, sx1: float) -> tuple[float, float]
```

Distance from the selection to the neighbouring glyphs (or page edge) on the same line.

#### `PdfEditor._build_operand`

```python
def _build_operand(self, data: bytes, op: TextOp, codec: FontCodec, items, first: int, last: int, new_codes: list[int], pre: float, post: float, gap: float, as_array: bool) -> bytes
```

Build the new operand bytes: keep untouched members, split the first and last strings, insert spacing.

Calls: `content_stream.encode_string_token`, `raw`, `string`, `_fmt_num`

#### `PdfEditor._build_operand.raw`

```python
def raw(tok) -> bytes
```

Take original bytes.

#### `PdfEditor._build_operand.string`

```python
def string(codes: list[int], like) -> list[bytes]
```

Encode codes as a string.

Calls: `content_stream.encode_string_token`

#### `PdfEditor._replace_with_fallback`

```python
def _replace_with_fallback(self, pno, m, op, a, codec, items, first, last, new_text, face, widths, pre, post, gap, delta_pt, over, changed, match: SizeMatch) -> EditOutcome
```

Split an operator into "before | switch to fallback font and draw new text | switch back | after"; other text stays put.

Calls: `EditOutcome`, `self._save_original`, `raw`, `string`, `_fmt_num`, `shape.is_full_width`, `self.invalidate`, `Anchor`

#### `PdfEditor._replace_with_fallback.raw`

```python
def raw(tok) -> bytes
```

Take original bytes.

#### `PdfEditor._replace_with_fallback.string`

```python
def string(codes, like) -> list[bytes]
```

Encode codes as a string.

Calls: `content_stream.encode_string_token`

#### `PdfEditor._write`

```python
def _write(self, pno: int, op: TextOp, operand: bytes, operator: str) -> None
```

Write the new operand back to the stream.

Calls: `self.page_model`, `self._save_original`, `self.invalidate`

#### `PdfEditor.save_copy`

```python
def save_copy(self, path: Path, **kw) -> None
```

Save a copy under the lock.

## core/src/reglyph_core/document/pdf/font_codec.py

Per-font encoding helpers: bytes ↔ codes ↔ Unicode, glyph presence, widths. Supports simple TrueType, Type0 Identity, Type1 with embedded CFF, and non-embedded standard Latin fonts; everything else is refused.

Source: [core/src/reglyph_core/document/pdf/font_codec.py](../../../core/src/reglyph_core/document/pdf/font_codec.py)

### `class UnsupportedFont(Exception)`

Unsupported font.

### `_resolve`

```python
def _resolve(doc: pymupdf.Document, xref: int, key: str) -> tuple[str, str]
```

Get an object key, following indirect references.

### `_parse_w_array`

```python
def _parse_w_array(text: str) -> dict[int, float]
```

Parse a CIDFont `/W` width array, tolerating damage and limiting range sizes.

### `parse_tounicode`

```python
def parse_tounicode(data: bytes) -> dict[int, str]
```

Parse a ToUnicode CMap (bfchar, bfrange).

Calls: `u`

#### `parse_tounicode.u`

```python
def u(hexstr: bytes) -> str
```

Hex to UTF-16BE text.

### `class FontCodec`

Encoding and glyph information of one font.

Fields: `xref`, `resource`, `base_font`, `subtype`, `code_len`, `to_unicode`, `widths`, `default_width`, `_glyphs`, `_order`, `_is_cid_cff`, `_cmaps`, `_cid_to_gid`, `_enc_unicode`, `_symbolic`, `_hmtx`, `_upem`, `_names`, `_matrix`, `first_char`, `last_char`, `program_kind`

#### `FontCodec.codes`

```python
def codes(self, raw: bytes) -> list[int]
```

Split bytes into codes.

#### `FontCodec.encode`

```python
def encode(self, codes: list[int]) -> bytes
```

Codes to bytes.

#### `FontCodec.width`

```python
def width(self, code: int) -> float
```

Width of a code.

#### `FontCodec.code_for`

```python
def code_for(self, ch: str) -> int | None
```

Find a code for a character that really has an outline in the embedded font.

Calls: `self.glyph_has_outline`

#### `FontCodec._glyph_name`

```python
def _glyph_name(self, code: int) -> str | None
```

Map a code to a glyph name by font type (CMap, CIDToGIDMap, differences, …).

#### `FontCodec.program_width`

```python
def program_width(self, code: int) -> float | None
```

Glyph advance in the font program.

Calls: `self._glyph_name`

#### `FontCodec.width_is_missing`

```python
def width_is_missing(self, code: int) -> bool
```

Whether the PDF gives no real width for the glyph (common from Word).

Calls: `self.program_width`

#### `FontCodec.outline`

```python
def outline(self, code: int) -> list[list[tuple[float, float]]] | None
```

Glyph outline (1/1000 em).

Calls: `self._glyph_name`, `shape.outline`

#### `FontCodec.glyph_has_outline`

```python
def glyph_has_outline(self, code: int) -> bool
```

Whether the glyph is non-empty.

Calls: `self._glyph_name`

### `_attach_program`

```python
def _attach_program(codec: FontCodec, buf: bytes, ext: str) -> None
```

Load the embedded font program (TrueType / OpenType or bare CFF) into a codec.

### `_encoding_entry`

```python
def _encoding_entry(doc: pymupdf.Document, xref: int) -> tuple[str | None, dict[int, str]]
```

Read a simple font's `/Encoding`: base encoding name and `/Differences`.

### `_base_chars`

```python
def _base_chars(base: str | None) -> dict[int, str]
```

Code→character table of a base encoding.

### `_simple_encoding`

```python
def _simple_encoding(doc: pymupdf.Document, xref: int) -> dict[int, str]
```

Merge base and differences into a simple font's code→character map.

Calls: `_encoding_entry`, `_base_chars`

### `_simple_widths`

```python
def _simple_widths(doc: pymupdf.Document, xref: int) -> tuple[int, dict[int, float]]
```

Read `/FirstChar` and `/Widths`.

Calls: `_resolve`

### `_load_type1`

```python
def _load_type1(doc: pymupdf.Document, xref: int, resource: str, base: str, tu: dict[int, str]) -> FontCodec
```

Build a Type1 codec (embedded CFF or standard font), combining built-in encoding, /Encoding and ToUnicode.

Calls: `_simple_widths`, `FontCodec`, `_attach_program`, `UnsupportedFont`, `_encoding_entry`, `_base_chars`

### `load_codec`

```python
def load_codec(doc: pymupdf.Document, xref: int, resource: str) -> FontCodec
```

Build a `FontCodec` by font subtype (Type0, Type1, TrueType) and attach the embedded program; raise if unsupported.

Calls: `parse_tounicode`, `UnsupportedFont`, `_resolve`, `_parse_w_array`, `FontCodec`, `_load_type1`, `_simple_widths`, `_simple_encoding`, `_attach_program`

## core/src/reglyph_core/document/pdf/mupdf_backend.py

Early proof-of-concept PyMuPDF backend: click → character and font → change one character → save as. Changes only bytes of one string operand; no redaction.

Source: [core/src/reglyph_core/document/pdf/mupdf_backend.py](../../../core/src/reglyph_core/document/pdf/mupdf_backend.py)

### `class EditError(Exception)`

Edit error.

### `class _GlyphSlot`

Position of a code in the content stream.

Fields: `show`, `code_index`, `code`, `codec`

### `class _PageIndex`

Index of the codes on a page.

Fields: `stream_xrefs`, `slots`, `notes`

### `class PdfDocument`

Document wrapper for single-character edits.

#### `PdfDocument.__init__`

```python
def __init__(self, path: str | Path)
```

Open the document and set up caches.

#### `PdfDocument.page_count`

```python
def page_count(self) -> int
```

Number of pages.

#### `PdfDocument.is_signed`

```python
def is_signed(self) -> bool
```

Whether signed.

#### `PdfDocument.page_size`

```python
def page_size(self, page: int) -> tuple[float, float]
```

Page size.

#### `PdfDocument._to_mu`

```python
def _to_mu(self, page: pymupdf.Page, x: float, y: float) -> pymupdf.Point
```

User coordinates to MuPDF.

#### `PdfDocument._to_user_quad`

```python
def _to_user_quad(self, page: pymupdf.Page, bbox) -> Quad
```

Box to a user-space quadrilateral.

Calls: `model.Quad`

#### `PdfDocument._codec`

```python
def _codec(self, page: pymupdf.Page, resource: str) -> FontCodec
```

Get a font codec (cached).

Calls: `font_codec.UnsupportedFont`, `font_codec.load_codec`

#### `PdfDocument._page_index`

```python
def _page_index(self, pno: int) -> _PageIndex
```

Build the page code index.

Calls: `content_stream.show_strings`, `font_codec.UnsupportedFont`, `self._codec`, `_GlyphSlot`, `_PageIndex`

#### `PdfDocument.hit_test`

```python
def hit_test(self, pno: int, x: float, y: float) -> HitResult | None
```

Glyph, style and number range at a point; raise if they cannot be matched.

Calls: `self._to_mu`, `self._page_index`, `EditError`, `model.FontRef`, `model.TextStyle`, `model.HitResult`, `model.Glyph`, `self._to_user_quad`, `model.ContentRef`

#### `PdfDocument.replace_char`

```python
def replace_char(self, hit: HitResult, new_char: str, allow_wider: bool=False) -> EditResult
```

Replace one character in the same font; report without applying if missing or wider.

Calls: `self._page_index`, `EditError`, `model.EditResult`, `content_stream.encode_string_token`

#### `PdfDocument.render_clip`

```python
def render_clip(self, pno: int, rect_user: tuple[float, float, float, float], dpi: int=144) -> pymupdf.Pixmap
```

Render a region.

Calls: `self._to_mu`

#### `PdfDocument.save_as`

```python
def save_as(self, path: str | Path) -> Path
```

Save as a new file; refuse to overwrite the original.

Calls: `EditError`

#### `PdfDocument.close`

```python
def close(self) -> None
```

Close the document.

## core/src/reglyph_core/document/pdf/zorder.py

Send a drawing behind the text it covers (Word's "send behind text"). A PDF draws in content-stream order; text covered by an image or opaque shape drawn after it is still there (selectable, extractable) but cannot be seen. Moving that drawing to just before the text shows the text again and leaves everything else as it was. The move happens in the stream both the hidden text and the drawing come from (the page, or a form both sit in); what moves is the outermost `q … Q` / `BDC … EMC` around the drawing that holds nothing else that paints (with its tag, clip, colour and ExtGState), else the bare `Do`, inline image or path; the original is blanked (same length) and the copy gets a `cm` restoring its transformation plus the clips, ExtGStates, colours, line style and optional-content marking the new place lacks. Anything that cannot be reproduced is refused with a reason; nothing is guessed.

Source: [core/src/reglyph_core/document/pdf/zorder.py](../../../core/src/reglyph_core/document/pdf/zorder.py)

### `class GState`

The parts of the graphics state a moved drawing must keep: CTM, clips, ExtGStates, fill and stroke colour, line style.

Fields: `ctm`, `clips`, `gs`, `fill`, `stroke`, `line`

### `_snap`

```python
def _snap(st: GState) -> GState
```

A copy of the state (later changes do not reach it).

Calls: `GState`

### `class _Mark`

One marked-content sequence (BDC/BMC): tag, properties, start and the state there.

Fields: `tag`, `props`, `offset`, `st`, `outer`, `in_text`

### `class _Place`

A point between operators in a stream, with the state and marking there.

Fields: `offset`, `st`, `marked`

### `class _Draw`

An image, a painted path or a form drawn from one stream: its own bytes, the unit that moves, and the state.

Fields: `kind`, `name`, `xref`, `stream`, `chain`, `own`, `unit`, `at`, `in_text`, `draw_st`, `wrapped`, `sets_clip`, `groups`, `pts`, `mu_any`, `mu_rect`

### `class _Show`

A text-show operator: its text object's place, its first glyph's origin and the text's direction.

Fields: `bt`, `origin`, `axis`, `chain`

### `class _Container`

An open `q` or `BDC` while walking: what it drew, and whether it holds only harmless operators.

Fields: `kind`, `place`, `draws`, `pure`

### `_nums`

```python
def _nums(ops) -> list[float] | None
```

Operands as numbers; None if one is not a number.

### `_matrix`

```python
def _matrix(doc, xref: int) -> pymupdf.Matrix
```

A form's /Matrix (identity when missing or damaged).

### `_xobjects`

```python
def _xobjects(doc, owner: int, inherited: dict) -> dict[str, tuple[str, int]]
```

A form's XObject resource names -> (kind, xref); a form without resources uses its caller's.

Calls: `_kind`

### `_kind`

```python
def _kind(doc, x: int) -> tuple[str, int]
```

An XObject's kind: form, image, imagemask or unknown.

### `_page_xobjects`

```python
def _page_xobjects(doc, page) -> dict[str, tuple[str, int]]
```

The page's own XObjects, with resources inherited from the page tree.

Calls: `_kind`

### `class _Walker`

Walks a page and its forms in drawing order.

#### `_Walker.__init__`

```python
def __init__(self, doc, page)
```

Join the page's content streams and walk them.

Calls: `self._walk`, `_page_xobjects`, `GState`

#### `_Walker._walk`

```python
def _walk(self, data: bytes, sid, xobjects: dict, st0: GState, chain: tuple, depth: int) -> None
```

Walk one stream: follow the CTM, clips, ExtGStates, colours, line style, marking and text matrix; record each drawing (with its unit) and each text operator; enter forms.

Calls: `tokenize`, `_snap`, `_nums`, `_Container`, `_Mark`, `_Draw`, `_Show`, `self._enter_form`

#### `_Walker._walk.here`

```python
def here(off: int) -> _Place
```

The current place and state.

Calls: `_Place`, `_snap`

#### `_Walker._walk.add`

```python
def add(d: _Draw) -> None
```

Record a drawing and tell every open container.

#### `_Walker._walk.close`

```python
def close(kind: str, end: int) -> None
```

Close a `Q` or `EMC`: a pure container that drew one thing becomes its unit; a pure `q…Q` of paths only is recorded as a group; bad nesting makes every outer one impure.

#### `_Walker._enter_form`

```python
def _enter_form(self, x: int, index: int, st: GState, xobjects: dict, chain: tuple, depth: int) -> None
```

Enter a form: apply its /Matrix, take its /BBox as a clip; depth is limited.

Calls: `_snap`, `_matrix`, `self._walk`, `_xobjects`

### `class Cover`

A drawing that hides text drawn before it: target, kind, fill colour, area, hidden characters, and why it cannot move or what else changes when it does.

Fields: `target`, `kind`, `colour`, `area`, `text`, `char_rects`, `reason`, `notes`, `_seqnos`, `_plan`

### `class _Plan`

One move: which stream, what to blank, where to insert what, and what changes on the page.

Fields: `stream`, `blank`, `insert_at`, `insert`, `area`

### `class MoveOutcome`

The result of a move: ok, conflict (the target is gone or hides no text now) or unsupported, and what changed.

Fields: `status`, `detail`, `area`

### `_chars`

```python
def _chars(page) -> list[tuple[int, str, pymupdf.Rect]]
```

The page's visible characters (invisible text left out) with drawing sequence numbers and boxes.

### `may_cover`

```python
def may_cover(page) -> bool
```

A cheap test from MuPDF's drawing log alone: is any text overlapped by an image or filled path drawn after it? False means `find_covers` would find nothing.

Calls: `_chars`

### `_shape`

```python
def _shape(drawing) -> list[list[pymupdf.Point]]
```

Subpaths of a `get_drawings` path as point lists (curves flattened).

### `_inside`

```python
def _inside(pt: pymupdf.Point, subs, even_odd: bool) -> bool
```

Whether a point lies inside the shape (even-odd or nonzero rule).

### `_covered_share`

```python
def _covered_share(r: pymupdf.Rect, subs, even_odd: bool, clip: pymupdf.Rect) -> float
```

The share of a character box the shape covers within its clip, from 15 sample points.

Calls: `_inside`

### `_clip_rect`

```python
def _clip_rect(st: GState) -> pymupdf.Rect
```

The intersection of every clip's bounding box.

### `_poly`

```python
def _poly(pts, inv: pymupdf.Matrix) -> bytes
```

Write a user-space clip polygon as a `W n` path in the new place's coordinates.

### `_prefix`

```python
def _prefix(a: tuple, b: tuple) -> bool
```

Whether a is the start of b.

### `_common`

```python
def _common(a: tuple, b: tuple) -> tuple
```

The common start of two form chains.

### `class _Analysis`

One look at a page: its drawings, the text each hides, and how to move it.

#### `_Analysis.__init__`

```python
def __init__(self, doc, pno: int)
```

Match images and filled paths with MuPDF's log, find for each drawing the characters it hides that are not drawn again later, then plan each move.

Calls: `may_cover`, `_Walker`, `_chars`, `self._match_paths`, `self._visible`, `_covered_share`, `self._fingerprint`, `Cover`, `self._plan`

#### `_Analysis.__init__.hidden`

```python
def hidden(sq, ch, r, li)
```

Whether the character is drawn again at the same place later.

#### `_Analysis._match_paths`

```python
def _match_paths(self, log, cands) -> None
```

Pair filled paths with MuPDF's fill entries of the same box, in order; keep the opaque ones.

Calls: `_shape`

#### `_Analysis._visible`

```python
def _visible(self, d: _Draw) -> pymupdf.Rect
```

What a drawing can cover: its box within its clips (MuPDF page space).

Calls: `_matrix`, `_clip_rect`

#### `_Analysis._user_box`

```python
def _user_box(self, d: _Draw) -> list[float]
```

A drawing's box in user space (for the target).

#### `_Analysis._fingerprint`

```python
def _fingerprint(self, d: _Draw, kind: str, seen: dict) -> dict
```

The target: stream, kind, SHA-1 of its own bytes, box, and its index among identical ones.

Calls: `self._user_box`

#### `_Analysis.find`

```python
def find(self, target: dict) -> Cover | None
```

The cover a target names.

Calls: `match`

#### `_Analysis._plan`

```python
def _plan(self, cover: Cover, d: _Draw)
```

Plan moving a drawing before the text it hides: the stream both sides share, the unit to move (a whole form, or a path group with its outline, when needed), the insertion point; check clips, transparency and marking; build the bytes to insert. Returns a reason when it cannot be reproduced.

Calls: `_common`, `_Place`, `_Draw`, `_prefix`, `_poly`, `self._visible`, `_Plan`

#### `_Analysis._plan.along`

```python
def along(s, o=o)
```

A point's distance along the text direction and from the baseline.

#### `_Analysis.apply`

```python
def apply(self, cover: Cover, keep) -> pymupdf.Rect
```

Carry out the plan: insert the copy and blank the original; the page's streams are written back joined into the first, a form in place; `keep` is called before writing.

### `match`

```python
def match(covers: list[Cover], target: dict) -> Cover | None
```

The cover a target names among covers; None if the drawing is gone or hides no text now.

### `find_covers`

```python
def find_covers(doc, pno: int) -> list[Cover]
```

Every image and opaque shape on a page that hides text drawn before it, in drawing order, with its target and, if it cannot be moved, the reason.

Calls: `_Analysis`

### `send_behind`

```python
def send_behind(doc, pno: int, target: dict, keep=lambda xref: None) -> MoveOutcome
```

Move the drawing a target names behind the text it hides.

Calls: `_Analysis`, `MoveOutcome`, `self.apply`

## core/src/reglyph_core/document/raster.py

Access to the pixels behind a page (image document or scanned PDF). Edits happen at native resolution; PDFs keep the original image object bytes for exact restoration.

Source: [core/src/reglyph_core/document/raster.py](../../../core/src/reglyph_core/document/raster.py)

### `class RasterError(Exception)`

Image handling error.

### `class PageImage`

Page image: current and original pixels, coordinate matrix, PDF image object information.

Fields: `pixels`, `original`, `gray`, `to_page`, `xref`, `jpeg`, `orig_object`, `orig_stream`

#### `PageImage.to_pixel`

```python
def to_pixel(self) -> pymupdf.Matrix
```

Matrix from page coordinates to pixels.

### `_to_bgr`

```python
def _to_bgr(pix: pymupdf.Pixmap) -> tuple[np.ndarray, bool]
```

Pixmap to BGR array, also reporting whether grayscale.

### `load`

```python
def load(doc: pymupdf.Document, pno: int, source_path: str | None=None) -> PageImage
```

Load the page image; a PDF page needs an image covering more than half of it.

Calls: `_to_bgr`, `PageImage`, `RasterError`

### `write_back`

```python
def write_back(doc: pymupdf.Document, pno: int, im: PageImage) -> None
```

Write edited pixels back into the same image object (JPEG stays JPEG, others lossless).

Calls: `RasterError`

### `restore`

```python
def restore(doc: pymupdf.Document, pno: int, im: PageImage) -> None
```

Restore the original image object byte for byte.
