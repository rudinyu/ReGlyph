# Opening documents, native PDF editing and image documents

[← Index](README.md) | [Guide](guide.md) | [中文](../document.md)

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
def probe(path: Path, password: str | None=None) -> dict
```

Check file type and password; return page sizes and coordinate matrices, the signed flag, and whether the first page is a scan (only a hint to warm up OCR early); raise `RpcFailure` if unsupported. A PDF that needs a password is opened with `password`: without one, or with a wrong one, `NEEDS_PASSWORD` (`data.wrong`); on success also `locked` and `permissions`. See [Password-protected PDFs](../../en/pdf-password.md).

Calls: `protocol.RpcFailure`, `page_is_scan`

### `unlock`

```python
def unlock(path: Path, password: str, out: Path) -> None
```

Write a password-protected PDF without its encryption to the working copy `out` (a temporary file, then renamed), to be edited in place of the original, which is never written.

Calls: `protocol.RpcFailure`

### `page_is_scan`

```python
def page_is_scan(page) -> bool
```

Whether a PDF page is a scanned image whose text, if any, is not drawn. Each page is judged by itself: a PDF can mix native pages and scans. A searchable scan (an image under an invisible OCR text layer in render mode 3, as Acrobat or a scanner's software write it) counts as a scan: what the page shows is the image, so the image is what gets edited; a page with any drawn text counts as native. `get_text` is looked at first; only when there is text are its spans judged with `span_painted`.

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

Native PDF text editing. The unit is one text-showing operator: a contiguous run of glyphs in it is rewritten, untouched strings keep their original bytes, and TJ spacing places things according to the layout mode. Refuses rather than guesses: stream and texttrace disagree, missing glyph, not enough room. One exception, before any anchor exists: when a document is opened, pages using a Type3 font have their one-glyph operators separated only by `x 0 Td` joined into one TJ (`_join_runs`), every glyph where it was and nothing after it moved, so a whole word or number can be found and edited.

Source: [core/src/reglyph_core/document/pdf/editor.py](../../../core/src/reglyph_core/document/pdf/editor.py)

### `class Layout(str, Enum)`

How new text is placed relative to the old (left, right, centre, decimal, fit the box).

### `class EditStatus(str, Enum)`

Edit outcome status.

### `class NotEditable(Exception)`

The page or operator cannot be edited safely.

### `class GlyphInfo`

One glyph on the page (operator, code, character, box, origin).

Fields: `op`, `index`, `code`, `char`, `bbox`, `origin`, `painted` (False: invisible text, render mode 3 or no opacity)

### `class PageModel`

Parsed form of one page.

Fields: `ops`, `stream_xrefs`, `glyphs`, `by_op`, `span_of`, `problem`

### `class Run`

Neighbouring operators that draw alike and go on from each other: one piece of text.

Fields: `ops`, `glyphs`, `starts`

### `class Anchor`

Locates text by (page, operator, glyph range, expected text); for text over several operators `end_op` is the last one, and `end` counts on through the glyphs of the run.

Fields: `page`, `op`, `start`, `end`, `text`, `end_op`

### `class EditOutcome`

Replacement result: status, width difference, overflow, missing characters, fallback font used, new position.

Fields: `status`, `detail`, `width_delta_pt`, `overflow_pt`, `missing`, `fallback_font`, `substituted`, `anchor`, `rect_mu`

### `span_painted`

```python
def span_painted(span: dict) -> bool
```

Whether a texttrace span puts ink on the page. Text in render mode 3 (MuPDF's span type 3) or with no opacity is only there to be searched and copied: the OCR text layer of a searchable scan, for one.

### `_drawn_spans`

```python
def _drawn_spans(trace: list[dict]) -> list[tuple[int, dict]]
```

The trace's spans, each piece of text once: text drawn with render mode 2 (fill and stroke, the usual fake bold) is reported twice by MuPDF, a fill span and then a stroke span with the same glyphs; the stroke half is dropped, a stroke span not preceded by its fill (render mode 1, outline text) is kept.

### `_fmt_num`

```python
def _fmt_num(x: float) -> bytes
```

Format a number as compact PDF bytes.

### `_fmt_kern`

```python
def _fmt_kern(x: float) -> bytes
```

A joined run's kerning or `Td` value, precise to a millionth of the font size, so every glyph stays where it was.

### `_glyph_origins`

```python
def _glyph_origins(page: pymupdf.Page) -> list[tuple[int, tuple[float, float]]]
```

Every glyph's code and origin on the page (MuPDF's texttrace), to check a joined page draws them where they were.

### `_num_of`

```python
def _num_of(tok) -> float | None
```

A number token's value; None when it is not one.

### `class PdfEditor`

Edits an open PyMuPDF document in place; the caller holds the lock.

#### `PdfEditor.__init__`

```python
def __init__(self, doc: pymupdf.Document, fallback=None)
```

Set up document, fallback fonts, lock, font codec cache, LRU page model cache and original stream backups. Pages using a Type3 font then have their one-glyph operators joined (`joined_runs` counts the runs).

Calls: `self._join_runs`

#### `PdfEditor._join_runs`

```python
def _join_runs(self, pno: int) -> int
```

Join text-show operators in a Type3 font that only `x 0 Td` separates into one `TJ`. A run starts at a `Tj` or `TJ` drawn at the start of a line (a `Td`, `TD`, `Tm`, `T*` or `BT` since the last text shown); every later member follows a horizontal `Td` and nothing else, so the font and text state are the same throughout. The TJ kerning, worked out from the widths, puts every glyph where it was; the same `Td` total and a numbers-only `TJ` follow, so the line start and the current point are where the original left them and nothing after the run moves. Runs whose widths are not whole numbers (in 1/1000 of the font size), or differ from the width MuPDF works out (32-bit floats, cut to a whole number), are not joined: the joined positions depend on the widths, and MuPDF and other viewers round them differently. The joined page's glyph origins are compared with the original's, and the whole page goes back if any moved. Returns the number of runs joined.

Calls: `text_ops`, `tokenize`, `_num_of`, `self._codec`, `_fmt_kern`, `_glyph_origins`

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

Parse a page: pair content stream codes with texttrace glyphs; at most 32 pages cached. Text that cannot be edited goes to `PageModel.locked` with the reason; the rest of the page stays editable.

Calls: `content_stream.text_ops`, `_drawn_spans`, `self.op_codes`, `self._glyphs_by_colour`, `GlyphInfo`, `PageModel`

#### `PdfEditor._glyphs_by_colour`

```python
def _glyphs_by_colour(self, pno: int, xrefs: list[int], streams: list[bytes], ops: list[TextOp], flat) -> list[list[int]] | None
```

Which glyphs each text operator draws, where counting cannot tell (text in forms, annotations, form fields or hidden layers, or fonts that cannot be read): every operator is given a colour of its own, the page is traced, the colours are read back and the streams restored. None when the result is not the same text as before.

Calls: `_drawn_spans`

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

#### `PdfEditor.runs`

```python
def runs(self, pno: int) -> list[Run]
```

The editable text of a page in drawing order, operators that go on from each other taken together.

#### `PdfEditor._merge`

```python
def _merge(self, pno: int, m: PageModel, a: Anchor) -> tuple[bytes, Anchor]
```

Moves the selected glyphs of several operators into the first, each where it was; every operator moves the pen as far as before, so nothing else moves.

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

#### `PdfEditor.keep_key`

```python
def keep_key(self, pno: int, xref: int, key: str) -> None
```

Remember an object's key before an edit of the page first changes it (an annotation's flags), which `restore_page` then puts back.

#### `PdfEditor.restore_page`

```python
def restore_page(self, pno: int) -> None
```

Restore a page's content streams, the forms its edits changed and the keys they set to the unedited state.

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

Give glyphs whose declared PDF width is 0 or missing their real width from the font program, and reset MuPDF's font cache. A Type0 font's `/W` entries are written by CID.

Calls: `_fmt_num`, `font_codec.descendant_font`, `self.invalidate`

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

## core/src/reglyph_core/document/pdf/forms.py

Makes text inside Form XObjects text of the page: when a page is first used, each `Do` of a form that holds text is replaced by the form's content (save the state, apply Matrix, clip to BBox, content, restore), with its resources added to the page under names of their own. The form itself is unchanged, so other pages that draw it are not affected. The page is put back when its glyphs or picture differ; forms with patterns, default colour spaces or optional content stay as they are.

#### `inline_forms`

```python
def inline_forms(doc: pymupdf.Document, pno: int) -> bool
```

Replace the page's forms that hold text by their content; True when the page was changed. It looks the same either way.

Source: [core/src/reglyph_core/document/pdf/forms.py](../../../core/src/reglyph_core/document/pdf/forms.py)

## core/src/reglyph_core/document/pdf/font_codec.py

Per-font encoding helpers: bytes ↔ codes ↔ Unicode, glyph presence, widths. Supports simple TrueType, Type0 Identity, Type0 with any other CMap MuPDF knows (the predefined CJK CMaps such as UniCNS-UTF16-H, 90ms-RKSJ-H and ETen-B5-H, and embedded CMaps; with or without an embedded program), Type1 with embedded CFF, non-embedded standard Latin fonts, and Type3 (Chrome and Skia write fonts they cannot embed as Type3, one font per range of glyphs); everything else is refused.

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

Parse a ToUnicode CMap (bfchar, bfrange). A damaged entry is skipped on its own; it does not make the whole font unreadable.

Calls: `_utf16`

### `_utf16`

```python
def _utf16(hexstr: bytes) -> str | None
```

A ToUnicode destination (UTF-16BE in hex) as text. PyMuPDF writes characters outside the BMP as their code point in five or six digits (`<1f10b>`) instead of a surrogate pair; those are read as code points. None when it is neither.

### `class _CMap`

A Type0 font's CMap as MuPDF reads it: how a string splits into codes, and the CID of each code. Using MuPDF's own CMap (built in for the predefined CJK CMaps, parsed from the stream for an embedded one) keeps the codes in step with the glyphs MuPDF draws.

#### `_CMap.load`

```python
def load(cls, doc: pymupdf.Document, t: str, v: str) -> _CMap
```

Load the CMap named by `/Encoding` (predefined) or referenced by it (embedded stream).

#### `_CMap.split`

```python
def split(self, raw: bytes) -> list[tuple[int, int]]
```

Each code of a string with its length in bytes, split by MuPDF's `pdf_decode_cmap` along the codespace (1 to 4 bytes, mixed lengths too).

#### `_CMap.encode`

```python
def encode(self, code: int) -> bytes
```

The bytes of one code: the shortest that the CMap reads back as the same code.

Calls: `self.split`

#### `_CMap.cid`

```python
def cid(self, code: int) -> int | None
```

The CID of a code; None when the CMap maps it nowhere.

#### `_CMap.unicode_encoding`

```python
def unicode_encoding(self) -> str | None
```

The Unicode form the codes of a Uni… CMap are in (UCS2 / UTF16 / UTF32 / UTF8).

### `class FontCodec`

Encoding and glyph information of one font.

Fields: `xref`, `resource`, `base_font`, `subtype`, `code_len`, `to_unicode`, `widths` (keyed by code in simple fonts, by CID in Type0 fonts), `default_width`, `_glyphs`, `_order`, `_is_cid_cff`, `_cmaps`, `_cid_to_gid`, `_enc_unicode`, `_symbolic`, `_hmtx`, `_upem`, `_names`, `_matrix`, `first_char`, `last_char`, `program_kind`, `_cmap` (a CMap other than Identity), `_cid_unicode` (Adobe-<ordering>-UCS2, CID → Unicode)

#### `FontCodec.codes`

```python
def codes(self, raw: bytes) -> list[int]
```

Split bytes into codes. A CMap other than Identity is split by `_CMap.split`; a code the CMap maps to no CID is neither drawn nor advanced by MuPDF, so it is no glyph.

#### `FontCodec.encode`

```python
def encode(self, codes: list[int]) -> bytes
```

Codes to bytes.

#### `FontCodec.mupdf_width`

```python
def mupdf_width(self, code: int) -> float | None
```

A Type3 glyph's advance as MuPDF draws it: `a * W * 1000` in 32-bit floats, cut to a whole number (`pdf_add_hmtx` keeps ints); None for other fonts.

#### `FontCodec.width`

```python
def width(self, code: int) -> float
```

Width of a code (1/1000 em): a Type0 font's code is turned into its CID before `/W` is read.

Calls: `self.cid`

#### `FontCodec.cid`

```python
def cid(self, code: int) -> int | None
```

The CID a Type0 font's code selects (the code itself with Identity); the code itself for simple fonts; None when the CMap maps it nowhere.

#### `FontCodec.is_word_space`

```python
def is_word_space(self, code: int) -> bool
```

Word spacing (Tw) applies to the single-byte code 32 only (PDF 32000 9.3.3), in CMaps with mixed code lengths (such as ETen-B5-H) too.

#### `FontCodec.char_of`

```python
def char_of(self, code: int) -> str | None
```

The text a code stands for: /ToUnicode (or a simple font's /Encoding), else what the CMap says: the Uni… CMaps are in Unicode, the others go from CID through Adobe-<ordering>-UCS2.

#### `FontCodec._cmap_codes`

```python
def _cmap_codes(self, ch: str) -> list[int]
```

Codes of a CMap font that stand for `ch`: guessed from the usual encodings (UTF-16, Shift-JIS, Big5, GBK, UHC, …); each guess must be a whole code of the CMap, select a real CID and read back as `ch`.

Calls: `self.char_of`

#### `FontCodec.code_for`

```python
def code_for(self, ch: str) -> int | None
```

Find a code for a character that really has an outline in the embedded font. Candidates come from ToUnicode and, for CMap fonts, from `_cmap_codes`.

Calls: `self._cmap_codes`, `self.glyph_has_outline`

#### `FontCodec._glyph_name`

```python
def _glyph_name(self, code: int) -> str | None
```

Map a code to a glyph name by font type (CMap, CIDToGIDMap, differences, …). A Type0 font's code is first turned into its CID.

Calls: `self.cid`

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

Calls: `self.program_width`, `self.cid`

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

### `class _Type3Glyph`

A Type3 glyph procedure as a fontTools glyph: `draw(pen)` replays its paths (moveto, lineto, curves, rectangles, with `q`/`Q`/`cm`) in 1/1000 em, y up, through `/FontMatrix`. Only filled or stroked paths count; images, shadings and clipping draw nothing.

### `_load_type3`

```python
def _load_type3(doc: pymupdf.Document, xref: int, resource: str, tu: dict[int, str]) -> FontCodec
```

Build a Type3 codec: codes and characters from `/Encoding /Differences` and ToUnicode; widths are `/Widths` through `/FontMatrix`, in 1/1000 of the font size like the other fonts; glyphs from `/CharProcs`, and a glyph exists when its procedure draws a path (one drawn only as an image counts as none, so new text needing it takes a fallback font). The name comes from the descriptor's `/FontName`, so the installed font of that name can fill in. A rotated or skewed `/FontMatrix` is refused with the reason.

Calls: `_resolve`, `_simple_widths`, `FontCodec`, `_encoding_entry`, `_Type3Glyph`

### `descendant_font`

```python
def descendant_font(doc: pymupdf.Document, xref: int) -> int | None
```

The xref of a Type0 font's CIDFont. `/DescendantFonts` is an array, written in the font (`[33 0 R]`) or as an object of its own (`34 0 R`, as Acrobat does); the reference must not be taken for the font itself, or `/W` is not found and every glyph gets the default width.

### `load_codec`

```python
def load_codec(doc: pymupdf.Document, xref: int, resource: str) -> FontCodec
```

Build a `FontCodec` by font subtype (Type0, Type1, TrueType, Type3) and attach the embedded program; raise if unsupported. A Type0 `/Encoding` other than Identity loads its CMap (`_CMap`) and is refused only when that cannot be read.

Calls: `parse_tounicode`, `_CMap.load`, `UnsupportedFont`, `descendant_font`, `_resolve`, `_parse_w_array`, `FontCodec`, `_load_type1`, `_simple_widths`, `_simple_encoding`, `_load_type3`, `_attach_program`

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

Send a drawing behind the text it covers (Word's "send behind text"). A PDF draws in content-stream order; text covered by an image, an opaque shape or a thick line drawn after it is still there (selectable, extractable) but cannot be seen. Moving that drawing to just before the text shows the text again and leaves everything else as it was. Annotations (comments, stamps, text boxes, shapes drawn on a page) are drawn after the whole page, so nothing in the page can move above them; one that hides text is drawn into the page before that text and its Hidden flag is set: the annotation stays in the file (its comment, author and so on) but is now part of the page. A character counts as hidden when at least 60% of its box lies under what the drawing paints (an image's box, a filled path's inside, a stroked path's band, within the clips); drawings that let what is below show through (opacity under 0.99, or an ExtGState with another blend mode or a soft mask) do not count, nor do dashed lines. The move happens in the stream both the hidden text and the drawing come from (the page, or a form both sit in); what moves is the outermost `q … Q` / `BDC … EMC` around the drawing that holds nothing else that paints (with its tag, clip, colour and ExtGState), else the bare `Do`, inline image or path; the original is blanked (same length) and the copy gets a `cm` restoring its transformation plus the clips, ExtGStates, colours, line style, text state and optional-content marking the new place lacks, and what the new place set and the old did not is set back to its default. A clip only the new place has is accepted when it is a rectangle that does not cut into the drawing, an ExtGState when transparency stays the same. Annotations are looked at in a scratch copy of the page: every annotation is hidden and each one that overlaps text is drawn after the content as `/Artifact BMC q <matrix> cm /Name Do Q EMC` (the content wrapped in `q … Q` so each starts from the initial graphics state, as annotations do). Redaction marks, annotations that hold a file or play media, locked ones, ones that keep their size or angle when zoomed or turned, and ones shown only with some layers are listed with a reason and not moved. Anything that cannot be reproduced is refused with a reason; nothing is guessed.

Source: [core/src/reglyph_core/document/pdf/zorder.py](../../../core/src/reglyph_core/document/pdf/zorder.py)

### `class GState`

The parts of the graphics state a moved drawing must keep: CTM, clips, ExtGStates (their names, and the blend mode, soft mask, fill and stroke alpha they set), fill and stroke colour, line style, text state.

Fields: `ctm`, `clips`, `gs`, `fill`, `stroke`, `line`, `text`, `ext`

#### `GState.see_fill`

```python
def see_fill(self) -> bool
```

Would a fill or image drawn now let what is below show through (blend mode other than Normal, a soft mask, or fill alpha under 0.99).

#### `GState.see_stroke`

```python
def see_stroke(self) -> bool
```

The same for strokes, with the stroke alpha.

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

An image, a painted path or a form drawn from one stream: its own bytes, the unit that moves, and the state; for a path also its points, their box, and what MuPDF logged it paints (fill and stroke).

Fields: `kind`, `name`, `xref`, `stream`, `chain`, `own`, `unit`, `at`, `in_text`, `draw_st`, `wrapped`, `sets_clip`, `groups`, `pts`, `mu_any`, `mu_rect`, `mu_ink`

### `class _Show`

A text-show operator: its text object's place, its first glyph's origin and the text's direction.

Fields: `bt`, `origin`, `axis`, `chain`

### `class _Container`

An open `q` or `BDC` while walking: what it drew, and whether it holds only harmless operators.

Fields: `kind`, `place`, `draws`, `pure`

### `class _Cand`

A drawing that may hide text: its entry in MuPDF's drawing log (only text logged before it can be hidden), its kind (image, shape, line), colour, and what it paints: a fill's subpaths and fill rule, a stroke's subpaths (closed or not), half its width and its line cap.

Fields: `d`, `li`, `kind`, `colour`, `subs`, `even_odd`, `lines`, `half`, `cap`

### `class _Annot`

An annotation that may hide text: its xref, subtype, normal appearance stream, /Rect (PDF user space), the matrix that maps the appearance onto /Rect, and why it cannot become part of the page.

Fields: `xref`, `subtype`, `ap`, `rect`, `matrix`, `reason`

### `_nums`

```python
def _nums(ops) -> list[float] | None
```

Operands as numbers; None if one is not a number.

### `_array`

```python
def _array(v: tuple) -> list[float] | None
```

The numbers of an array value from `xref_get_key`; None if it is not an array of numbers.

### `_number`

```python
def _number(v: tuple) -> float | None
```

A number value from `xref_get_key`; None if it is not one.

### `_matrix`

```python
def _matrix(doc, xref: int) -> pymupdf.Matrix
```

A form's /Matrix (identity when missing or damaged).

Calls: `_array`

### `_res`

```python
def _res(doc, xref: int, page: bool=False) -> tuple[int, str] | None
```

Where an object's Resources dictionary is: (xref, key prefix); a page's is looked up the page tree; None if there is none.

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

### `_gs_info`

```python
def _gs_info(doc, res, name: str) -> dict[str, str]
```

The transparency entries of an ExtGState: BM, SMask, ca, CA (those it has).

### `_normal_blend`

```python
def _normal_blend(v: str) -> bool
```

Is a blend mode (a name, or an array's first) Normal or Compatible.

### `_apply_ext`

```python
def _apply_ext(ext: tuple, info: dict) -> tuple
```

Apply an ExtGState's transparency entries to the current (blend mode Normal, no soft mask, fill alpha, stroke alpha).

Calls: `_normal_blend`

### `class _Walker`

Walks a page and its forms in drawing order.

#### `_Walker.__init__`

```python
def __init__(self, doc, page)
```

Join the page's content streams and walk them; note where the page's resources are.

Calls: `_res`, `self._walk`, `_page_xobjects`, `GState`

#### `_Walker.gs_info`

```python
def gs_info(self, sid, name: str) -> dict[str, str]
```

The transparency entries of an ExtGState name in a stream (cached).

Calls: `_gs_info`

#### `_Walker._walk`

```python
def _walk(self, data: bytes, sid, xobjects: dict, st0: GState, chain: tuple, depth: int) -> None
```

Walk one stream: track the CTM, clips, ExtGStates (with their transparency), colours, line and text state, marked content and the text matrix; record each drawing (with its unit) and each text-show operator; enter forms.

Calls: `tokenize`, `_Draw`, `_snap`, `_Container`, `_nums`, `_apply_ext`, `self.gs_info`, `_Mark`, `_Show`, `self._enter_form`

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
def _enter_form(self, x: int, index: int, st: GState, xobjects: dict, sid, chain: tuple, depth: int) -> None
```

Enter a form: apply its /Matrix, treat its /BBox as a clip, note its resources (those of the stream drawing it if it has none); the depth is bounded.

Calls: `_snap`, `_matrix`, `_array`, `_res`, `self._walk`, `_xobjects`

### `class Cover`

A drawing that hides text drawn before it: its target, kind (image, shape, line, annotation), colour, area, the hidden characters, why it cannot be moved and what else changes when it moves.

Fields: `target`, `kind`, `colour`, `area`, `text`, `char_rects`, `reason`, `notes`, `_seqnos`, `_hit`, `_plan`

### `class _Plan`

One move: which stream, what to blank, where to insert what, and the area of the page that changes; for an annotation also the annotation and its name among the page's resources (nothing is blanked).

Fields: `stream`, `blank`, `insert_at`, `insert`, `area`, `annot`

### `class MoveOutcome`

The result of a move: ok, conflict (the target is gone or hides no text now) or unsupported, and what changed.

Fields: `status`, `detail`, `area`

### `_chars`

```python
def _chars(page) -> list[tuple[int, str, pymupdf.Rect]]
```

The page's visible characters (invisible text left out) with drawing sequence numbers and boxes.

### `_drawings_may_cover`

```python
def _drawings_may_cover(page, chars) -> bool
```

From MuPDF's drawing log alone: is any text overlapped by an image or a painted path (fill or stroke) drawn after it.

### `may_cover`

```python
def may_cover(page) -> bool
```

Cheap test from MuPDF's log alone: is any text overlapped by an image, a painted path or an annotation drawn after it; False means `find_covers` finds nothing.

Calls: `_chars`, `_drawings_may_cover`, `_annotations`

### `_annotations`

```python
def _annotations(doc, page, chars) -> list[_Annot]
```

The page's annotations that are shown, opaque and overlap text (links, form fields, pop-ups, hidden ones, ones with an opacity under 0.99 or another blend mode are left out), each with why it cannot become part of the page.

Calls: `_number`, `_normal_blend`, `_appearance`, `_array`, `_ap_matrix`, `_Annot`

### `_appearance`

```python
def _appearance(doc, x: int) -> int
```

The xref of an annotation's normal appearance in its current state, or 0.

### `_ap_matrix`

```python
def _ap_matrix(doc, ap: int, rect: pymupdf.Rect) -> pymupdf.Matrix | None
```

The matrix that maps an appearance's box, transformed by its /Matrix, onto the annotation's rectangle (PDF 32000-1, 12.5.5).

Calls: `_array`, `_matrix`

### `_subpaths`

```python
def _subpaths(drawing) -> list[tuple[list[pymupdf.Point], bool]]
```

Subpaths of a `get_drawings` path as point lists (curves flattened), each with whether it is closed.

### `_shape`

```python
def _shape(drawing) -> list[list[pymupdf.Point]]
```

Subpaths of a `get_drawings` path as point lists (curves flattened).

Calls: `_subpaths`

### `_inside`

```python
def _inside(pt: pymupdf.Point, subs, even_odd: bool) -> bool
```

Whether a point lies inside the shape (even-odd or nonzero rule).

### `_on_line`

```python
def _on_line(pt: pymupdf.Point, lines, half: float, cap: int) -> bool
```

Is a point inside the band a stroke paints (by its width and line cap; joins are taken as round, so a miter's tip is not counted and a bevel's corner is counted a little).

### `_covered_share`

```python
def _covered_share(r: pymupdf.Rect, c: _Cand, clip: pymupdf.Rect) -> float
```

Sample 5 × 3 points in a character's box and give the share that lies under what the drawing paints (a fill's inside or a stroke's band, within the clip).

#### `_covered_share.painted`

```python
def painted(p)
```

Is a point painted by the fill or the stroke.

Calls: `_inside`, `_on_line`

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

### `_same_box`

```python
def _same_box(a, b) -> bool
```

Two boxes whose sides are each within 1 pt.

### `_solid`

```python
def _solid(drawing) -> bool
```

Is a path's stroke solid (no dashes).

### `class _Analysis`

One look at a page: its drawings, the text each hides, and how to move it; with `limit`, a scratch page with annotations drawn into it, where only text logged before `limit` is page text and only drawings from it on are annotations, and no move is planned.

#### `_Analysis.__init__`

```python
def __init__(self, doc, pno: int, limit: int | None=None)
```

When the page has text: its drawings (if the cheap test allows), then the annotations that hide text.

Calls: `_chars`, `self._look`, `_drawings_may_cover`, `_annotations`, `_annot_covers`

#### `_Analysis._look`

```python
def _look(self, chars) -> None
```

Walk the page, match its images and paths with MuPDF's log, find each drawing that hides text drawn before it (and not drawn again there later), and plan the moves.

Calls: `_Walker`, `_Cand`, `self._match_paths`, `self._visible`, `_covered_share`, `self._fingerprint`, `Cover`, `self._plan`

#### `_Analysis._look.hidden`

```python
def hidden(sq, ch, r, li)
```

Is this character not drawn again at the same place after this drawing.

#### `_Analysis._match_paths`

```python
def _match_paths(self, log, cands: list) -> None
```

Pair each painted path, in order, with MuPDF's path of the same box (MuPDF reports a fill and the stroke of the same path that follows it as one "fs": the fill logged at seqno, the stroke at seqno + 1), note what it paints, and list an opaque fill (shape) or solid opaque stroke (line) as a candidate.

Calls: `_same_box`, `_solid`, `_subpaths`, `_Cand`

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

Plan moving a drawing just before the text it hides, or say why it cannot be: find the common stream and the object that moves (a form, a group of paths), check for text objects, clips (a rectangle only the new place has must not cut into the drawing), transparency, the transformation and forms other pages draw, and build what is inserted (clips, ExtGStates, colours, line and text state; what the new place set more is set back to its default).

Calls: `_common`, `_Place`, `_Draw`, `self._visible`, `_inside`, `_apply_ext`, `_poly`, `_Plan`

#### `_Analysis._plan.along`

```python
def along(s, o=o)
```

A point's distance along the text direction and from the baseline.

#### `_Analysis._by_annotation`

```python
def _by_annotation(self, annots: list[_Annot], base_len: int) -> list[tuple[_Annot, Cover, object]]
```

In a scratch page with annotations drawn after its content: one cover per annotation for all its appearance hides, with the plan to draw it before that text (or why it cannot be).

Calls: `Cover`, `self._plan`

#### `_Analysis.apply`

```python
def apply(self, cover: Cover, keep, keep_key) -> pymupdf.Rect
```

Carry out a planned move: blank the original, insert the copy and write the stream back (the page's streams joined into the first); an annotation goes to `_flatten`. `keep` is called before writing.

Calls: `_flatten`

### `_xobject_name`

```python
def _xobject_name(doc, res, ap: int) -> str
```

A name for an appearance among the page's XObjects: free, or already naming it.

### `_add_xobject`

```python
def _add_xobject(doc, res, name: str, ap: int) -> None
```

Add an appearance to the XObject resources under that name (creating the XObject dictionary if there is none).

### `_annot_covers`

```python
def _annot_covers(doc, pno: int, annots: list[_Annot]) -> list[Cover]
```

What each annotation hides, looked at in a scratch copy of the page (every annotation hidden, those overlapping text drawn after its content), with the plan converted back to the real page.

Calls: `_res`, `_xobject_name`, `_appearance`, `_add_xobject`, `_Analysis`, `_Plan`

### `_flatten`

```python
def _flatten(doc, page, plan: _Plan, keep, keep_key) -> pymupdf.Rect
```

Draw an annotation into the page before the text it hides, add it to the XObject resources and set the annotation's Hidden flag (after telling `keep` / `keep_key`).

Calls: `_add_xobject`, `_res`

### `match`

```python
def match(covers: list[Cover], target: dict) -> Cover | None
```

The cover a target names among covers; None if the drawing is gone or hides no text now.

### `find_covers`

```python
def find_covers(doc, pno: int) -> list[Cover]
```

Every drawing on the page that hides text drawn before it: images, shapes and lines in drawing order, then annotations; each with a `target` and, if it cannot be moved, the `reason`.

Calls: `_Analysis`

### `send_behind`

```python
def send_behind(doc, pno: int, target: dict, keep=lambda xref: None, keep_key=lambda xref, key: None) -> MoveOutcome
```

Move the drawing `target` names behind the text it hides; `keep(xref)` is called before a stream is first written, `keep_key(xref, key)` before an object's key is changed.

Calls: `_Analysis`, `MoveOutcome`

## core/src/reglyph_core/document/raster.py

Access to images whose text is pixels: an image document (the page is the image), a scanned PDF page (an image object covering most of the page), and one picture on a native PDF page (a logo in a web page Chrome printed, say, found under the clicked line by `find_picture`). Edits happen at native resolution; PDFs keep the original image object bytes for exact restoration.

Source: [core/src/reglyph_core/document/raster.py](../../../core/src/reglyph_core/document/raster.py)

### `class RasterError(Exception)`

Image handling error; the message says why (for instance why a picture cannot be edited in place).

### `class Picture`

What writing a picture of a native page back needs beyond its pixels: its samples decoded in its own colour space (pixels the edit did not touch are written back exactly, whatever the colour space) and its soft mask. A transparent picture also keeps its colour before compositing and what lies under it on the page.

Fields: `native`, `bpc`, `colorspace`, `alpha`, `colour`, `under`, `smask_xref`, `smask_bpc`, `smask_object`, `smask_stream`

### `class PageImage`

Page image: current and original pixels, coordinate matrix, PDF image object information; a picture of a native page also has `picture`.

Fields: `pixels`, `original`, `gray`, `to_page`, `xref`, `jpeg`, `orig_object`, `orig_stream`, `picture`

#### `PageImage.to_pixel`

```python
def to_pixel(self) -> pymupdf.Matrix
```

Page-to-pixel matrix.

### `_to_bgr`

```python
def _to_bgr(pix: pymupdf.Pixmap) -> tuple[np.ndarray, bool]
```

Convert a pixmap to a BGR array and report whether it was grayscale.

### `load`

```python
def load(doc: pymupdf.Document, pno: int, source_path: str | None=None, xref: int=0) -> PageImage
```

Load the page image; a PDF page needs an image covering more than half the page. With `xref`, load that picture of a native page (`load_picture`).

Calls: `load_picture`, `_to_bgr`, `PageImage`, `RasterError`

### `_put_stored`

```python
def _put_stored(doc: pymupdf.Document, xref: int, obj: str, stream: bytes) -> None
```

Put back an object and its stream exactly as stored (encoded). MuPDF drops /Filter and /DecodeParms when given a stream it is not to compress, so they are put back after it.

### `write_back`

```python
def write_back(doc: pymupdf.Document, pno: int, im: PageImage) -> None
```

Write edited pixels back into the same image object (scans: JPEG stays JPEG, everything else lossless); a picture of a native page goes to `_write_picture`.

Calls: `_write_picture`, `RasterError`, `_put_stored`

### `restore`

```python
def restore(doc: pymupdf.Document, pno: int, im: PageImage) -> None
```

Restore the original image object byte for byte (a picture's soft mask too).

Calls: `_put_stored`

### `_key`

```python
def _key(doc: pymupdf.Document, xref: int, key: str) -> tuple[str, str]
```

Read one key of an object's dictionary.

### `_colorspace_text`

```python
def _colorspace_text(doc: pymupdf.Document, xref: int) -> str
```

The /ColorSpace entry, a reference to an array followed one level: enough to see a palette, spot colours or Lab.

Calls: `_key`

### `picture_problem`

```python
def picture_problem(doc: pymupdf.Document, xref: int) -> str
```

Why this image object cannot be edited and written back as it is, or "": a stencil mask (ImageMask), a colour-key or stencil /Mask, transparency inside JPEG 2000 data, spot colours (Separation, DeviceN), Lab, Pattern, 16 bits per component, premultiplied transparency (/Matte), a soft mask of another size.

Calls: `_key`, `_colorspace_text`

### `find_picture`

```python
def find_picture(doc: pymupdf.Document, pno: int, pts, page_cache: dict | None=None) -> int
```

The image object of the picture under a line of a native page (its corners in MuPDF page space). Raises `RasterError` saying why when there is none or it cannot safely be edited in place: an inline image, drawn more than once on the page or on other pages too (one object, so they would all change), rotated, mirrored or skewed, a line running past the picture's edge, or a reason from `picture_problem`. `page_cache` keeps, per image object, the pages that draw it.

Calls: `RasterError`, `picture_pages`, `picture_problem`

### `picture_pages`

```python
def picture_pages(doc: pymupdf.Document, xref: int, cache: dict | None=None) -> list[int]
```

The pages that draw an image object: pages whose resources name it (cheap), confirmed by what they draw.

### `_background`

```python
def _background(doc: pymupdf.Document, pno: int, xref: int, to_pixel: pymupdf.Matrix, w: int, h: int) -> np.ndarray
```

What lies under a transparent picture, at the picture's pixels (BGR): the page rendered with the picture made fully transparent, in a one-page copy. The copied picture is found by its stored bytes, not by drawing the page first: MuPDF would keep the decoded picture, mask and all, and draw that again after the mask is changed.

Calls: `RasterError`

### `_samples`

```python
def _samples(pix: pymupdf.Pixmap) -> np.ndarray
```

A pixmap's samples (alpha dropped), shaped (h, w, n).

### `load_picture`

```python
def load_picture(doc: pymupdf.Document, pno: int, xref: int) -> PageImage
```

A picture of a native page at its own resolution. CMYK is converted to RGB for editing and the original samples kept in `Picture.native`; a palette (or JPEG 2000 without /ColorSpace) is written back in the colours it stands for, 8 bits per component. A transparent picture is edited as seen: over what lies under it (`_background`).

Calls: `picture_problem`, `RasterError`, `_samples`, `_colorspace_text`, `_key`, `Picture`, `_background`, `PageImage`

### `_to_native`

```python
def _to_native(bgr: np.ndarray, n: int) -> np.ndarray
```

BGR pixels (k, 3) in an image's own colour space (k, n): gray, RGB or CMYK.

### `_pack`

```python
def _pack(samples: np.ndarray, bpc: int) -> bytes
```

Samples (h, w, n), 0-255, packed as rows of `bpc`-bit components.

### `_rewrite`

```python
def _rewrite(doc: pymupdf.Document, xref: int, original: str, data: bytes, colorspace: str | None=None, bpc: int | None=None) -> None
```

New samples for an image object, Flate-compressed: its own dictionary kept (colour space, bits, soft mask and the rest), less the keys that described the old encoding (/Filter, /DecodeParms, /Decode).

### `_write_picture`

```python
def _write_picture(doc: pymupdf.Document, im: PageImage) -> None
```

Store an edited picture in its own image object: the changed pixels converted to its colour space and bits per component, every other sample exactly as it was; with nothing changed (edits turned off), the original objects. Transparent pictures: where the result is the picture's own colour at some opacity (text erased to what lies under it, new strokes in the logo's colour) only the soft mask changes, so the picture stays transparent there and a scaled-down rendering (MuPDF scales colour and mask apart) shows no outline of what was erased; other changed pixels become opaque. JPEGs are written back losslessly too, so the check after Save As finds untouched pixels unchanged.

Calls: `_put_stored`, `_to_native`, `_rewrite`, `_pack`

## core/src/reglyph_core/document/pdf/outline_text.py

Edits text drawn as shapes (converted to outlines: no font, no characters). Finds the shapes of a line, pairs them with the characters OCR read, and rewrites the paths.

- `read_paints`: every path the page's content streams paint.
- `find_line`: the shapes of a line, grouped by character; raises `OutlineError` when they cannot be paired.
- `fit_face`: the font whose outlines measure most like the line, with size, width, baseline and spacing.
- `edit_line`: the changes that write a new text; `overflow` when there is no room.
- `write`: applies them and returns the new content streams.

Source: [core/src/reglyph_core/document/pdf/outline_text.py](../../../core/src/reglyph_core/document/pdf/outline_text.py)
