"""Native PDF text editing (architecture plan section 4, phase 2).

The unit of change is one text-show operator (``Tj``/``TJ``/``'``/``"``). An
edit replaces a contiguous glyph range inside one operator: the operand is
rewritten so untouched strings keep their original bytes, the selected
glyphs become the new codes in the same embedded font, and TJ kerning places
the new text according to the layout mode. Operators are never added or
removed, so ``(page, operator ordinal, glyph range)`` stays a stable anchor
and edits can be replayed deterministically (undo, redo, turning an edit off).

The one exception comes before any anchor exists: when the editor opens a
document, pages that use a Type3 font have their runs of one-glyph operators
in that font joined (``_join_runs``). Chrome and Skia draw such text one glyph at a time,
each placed with ``Td``, so a word or a number would be found and edited only
character by character, and a character of another width could not push the
next ones along. The run becomes one ``TJ`` whose kerning puts every glyph
where it was, followed by the same ``Td`` total and a numbers-only ``TJ`` that
put the line start and the current point where the original left them, so
nothing after the run moves. Only runs whose glyph widths are whole numbers
(in 1/1000 of the font size) are joined: MuPDF rounds widths, other viewers
do not, and the joined run's positions depend on them. Those pages could not be edited before Type3
fonts were read, so no edit recorded by an earlier version points into them.

Refused rather than guessed (plan section 4):
* pages whose texttrace and content streams disagree (Form XObjects, Type 3)
* glyphs the subset font cannot draw (needs the font index of phase 4)
* text wider than the free space unless the caller allows the overflow
"""

from __future__ import annotations

import re
import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

import pymupdf

from ...fonts.shape import SizeMatch, class_from_strokes, is_full_width, match_size, reference_kind
from .content_stream import TextOp, encode_string_token, text_ops, tokenize
from .font_codec import FontCodec, UnsupportedFont, descendant_font, load_codec

SUBSET_TAG = re.compile(r"^[A-Z]{6}\+")
MAX_REFERENCE_GLYPHS = 80  # of the original font, for matching a substitute to it
FIT_MAX_TIGHTEN = 0.15  # FIT_BOX may tighten each gap by at most 15 % of an em
OVERFLOW_TOLERANCE_PT = 0.5
PAGE_MODEL_CACHE = 32  # parsed pages kept; searching a long document must not keep them all


class Layout(str, Enum):
    """How the new text is placed relative to the old (plan section 9 LayoutMode)."""

    ALIGN_LEFT = "align_left"  # start stays; following text on the line keeps its place
    ALIGN_RIGHT = "align_right"  # end stays
    ALIGN_CENTER = "align_center"
    ALIGN_DECIMAL = "align_decimal"  # decimal separator stays
    FIT_BOX = "fit_box"  # keep start and end; tighten spacing if the new text is wider


class EditStatus(str, Enum):
    OK = "ok"
    MISSING_GLYPH = "missing_glyph"
    OVERFLOW = "overflow"
    UNSUPPORTED = "unsupported"
    CONFLICT = "conflict"  # replay: the anchored text is no longer there


class NotEditable(Exception):
    """The page or operator cannot be edited safely; message says why."""


@dataclass(frozen=True)
class GlyphInfo:
    op: int  # operator ordinal
    index: int  # glyph index within the operator
    code: int
    char: str
    bbox: tuple[float, float, float, float]  # MuPDF page coordinates (top-left origin)
    origin: tuple[float, float]
    painted: bool = True  # False: invisible text (render mode 3, or no opacity)


@dataclass
class PageModel:
    ops: list[TextOp]
    stream_xrefs: list[int]
    glyphs: list[GlyphInfo]  # texttrace order == content order
    by_op: dict[int, list[GlyphInfo]]
    span_of: list[tuple[int, str, float, tuple]]  # per glyph: (span id, font name, size, color)
    problem: str | None = None  # set when the page cannot be edited


@dataclass(frozen=True)
class Anchor:
    page: int
    op: int
    start: int  # glyph index within the operator
    end: int  # exclusive
    text: str  # text expected at [start, end)


@dataclass
class EditOutcome:
    status: EditStatus
    detail: str = ""
    width_delta_pt: float = 0.0
    overflow_pt: float = 0.0
    missing: list[str] = field(default_factory=list)
    fallback_font: str = ""  # set when the new text uses an installed font (missing glyphs)
    substituted: bool = False  # ... and that font is a stand-in, not the original's own
    anchor: Anchor | None = None  # where the new text ended up (for later edits / replay)
    rect_mu: tuple[float, float, float, float] | None = None  # area that changed


# Annotations a send-behind edit drew into the page (document/pdf/zorder.py).
FLATTENED_FORM = re.compile(rb"/(RGA\d+(?:_\d+)?)\s+Do\b")


def span_painted(span: dict) -> bool:
    """Whether a texttrace span puts ink on the page. Text in render mode 3
    (MuPDF's span type 3) or with no opacity is only there to be searched and
    copied: the OCR text layer of a searchable scan, as Acrobat or a scanner's
    software write it."""
    return span.get("type") != 3 and span.get("opacity", 1.0) > 0


def _drawn_spans(trace: list[dict]) -> list[tuple[int, dict]]:
    """The trace's spans, each piece of text once.

    Text drawn with render mode 2 (fill and stroke, the usual fake bold) is
    reported by MuPDF twice: a fill span, then a stroke span with the very same
    glyphs. The stroke half is dropped; a stroke span that is not preceded by
    its fill (render mode 1, outline text) is kept.
    """
    out = []
    prev = None
    for si, span in enumerate(trace):
        same = (prev is not None and prev["type"] == 0 and span["type"] == 1
                and [(c[0], tuple(c[2])) for c in prev["chars"]] == [(c[0], tuple(c[2])) for c in span["chars"]])
        if not same:
            out.append((si, span))
        prev = span
    return out


def _fmt_num(x: float) -> bytes:
    s = f"{x:.3f}".rstrip("0").rstrip(".")
    return (s if s not in ("-0", "") else "0").encode()


def _fmt_kern(x: float) -> bytes:
    """A kerning or ``Td`` value precise enough that a joined run draws every
    glyph where it was (1e-6 of the font size)."""
    s = f"{x:.6f}".rstrip("0").rstrip(".")
    return (s if s not in ("-0", "") else "0").encode()


def _glyph_origins(page: pymupdf.Page) -> list[tuple[int, tuple[float, float]]]:
    return [(c[0], tuple(c[2])) for s in page.get_texttrace() for c in s["chars"]]


def _num_of(tok) -> float | None:
    try:
        return float(tok.value)
    except (TypeError, ValueError):
        return None


class PdfEditor:
    """Edits one open PyMuPDF document in place. Not thread-safe: callers hold ``lock``.

    ``fallback`` (optional) supplies glyphs the embedded subset lacks from the
    installed full font (plan section 4, step 4).
    """

    def __init__(self, doc: pymupdf.Document, fallback=None):
        self.doc = doc
        self.fallback = fallback
        self.lock = threading.RLock()
        self._codecs: dict[tuple[int, str], FontCodec] = {}
        self._pages: OrderedDict[int, PageModel] = OrderedDict()  # least recently used first
        self._original: dict[int, bytes] = {}  # stream xref -> bytes before any edit
        self._extra: dict[int, set[int]] = {}  # page -> other streams (forms) its edits changed
        self._keys: dict[int, dict] = {}  # page -> {(xref, key): value before any edit}
        self.joined_runs = 0  # one-glyph runs joined when the document was opened
        for pno in range(doc.page_count):
            page = doc[pno]
            if any(f[2] == "Type3" for f in page.get_fonts(full=True)):
                self.joined_runs += self._join_runs(pno)

    # ------------------------------------------------------------ one-glyph runs

    def _join_runs(self, pno: int) -> int:
        """Join runs of text-show operators in a Type3 font that only ``x 0 Td``
        separates into one ``TJ`` each (see the module notes). A run starts at a ``Tj`` or
        ``TJ`` drawn at the start of a line (a ``Td``, ``TD``, ``Tm``, ``T*``
        or ``BT`` since the last text shown), so its first glyph is where the
        line starts; every later member follows a horizontal ``Td`` and nothing
        else, so the font and text state are the same throughout. Returns the
        number of runs joined."""
        page = self.doc[pno]
        xrefs = page.get_contents()
        streams = [self.doc.xref_stream(x) or b"" for x in xrefs]
        try:
            ops, _notes = text_ops(streams)
        except ValueError:
            return 0
        line_start = {b"BT", b"Td", b"TD", b"Tm", b"T*"}
        runs: list[list[tuple[TextOp, float]]] = []
        cur: list[tuple[TextOp, float]] = []
        last_end: dict[int, int] = {}
        for op in ops:
            si = op.stream_index
            try:
                gap = list(tokenize(streams[si][last_end.get(si, 0):op.operand_span[0]]))
            except ValueError:
                gap = None
            last_end[si] = op.operator_span[1]
            shows = op.operator in ("Tj", "TJ") and any(m.kind in ("str", "hexstr") for m in op.members)
            td = (gap is not None and len(gap) == 3 and gap[0].kind == gap[1].kind == "num"
                  and gap[2].kind == "op" and gap[2].value == b"Td" and _num_of(gap[1]) == 0.0
                  and _num_of(gap[0]) is not None)
            if cur and shows and td and cur[-1][0].stream_index == si and cur[-1][0].state == op.state:
                cur.append((op, _num_of(gap[0])))
                continue
            if len(cur) > 1:
                runs.append(cur)
            cur = []
            if shows and gap is not None and any(t.kind == "op" and t.value in line_start for t in gap):
                cur = [(op, 0.0)]
        if len(cur) > 1:
            runs.append(cur)
        patches: dict[int, list[tuple[int, int, bytes]]] = {}
        for run in runs:
            first = run[0][0]
            st = first.state
            if not st.font or st.size == 0 or st.h_scale == 0:
                continue
            try:
                codec = self._codec(page, st.font)
            except UnsupportedFont:
                continue
            if codec.subtype != "Type3":
                continue
            # A joined run places its glyphs by their widths, which the
            # original's Td did not need. MuPDF keeps widths as whole numbers
            # (other viewers use them as written), so only runs whose widths
            # are whole numbers in 1/1000 of the font size, as Chrome writes
            # its Type3 fonts, draw the same everywhere.
            codes = [c for op, _ in run for m in op.members if m.kind != "num" for c in codec.codes(m.value)]
            if any(abs(codec.width(c) - round(codec.width(c))) > 1e-6 or codec.mupdf_width(c) != codec.width(c)
                   for c in codes):
                continue
            data = streams[first.stream_index]

            def advance(op: TextOp) -> float:  # TJ units: 1/1000 of the font size, before Tz
                a = 0.0
                for m in op.members:
                    if m.kind == "num":
                        a -= _num_of(m) or 0.0
                        continue
                    for c in codec.codes(m.value):
                        a += codec.width(c) + st.char_spacing * 1000 / st.size
                        if codec.is_word_space(c):
                            a += st.word_spacing * 1000 / st.size
                return a

            parts: list[bytes] = []
            moved = 0.0
            for i, (op, _tx) in enumerate(run):
                parts += [data[m.start:m.end] for m in op.members]
                if i + 1 < len(run):
                    tx = run[i + 1][1]
                    moved += tx
                    k = advance(op) - tx * 1000 / (st.size * st.h_scale)
                    if abs(k) > 1e-6:
                        parts.append(_fmt_kern(k))
            back = -advance(run[-1][0])
            new = (b"[" + b" ".join(parts) + b"] TJ " + _fmt_kern(moved) + b" 0 Td ["
                   + _fmt_kern(back) + b"] TJ")
            patches.setdefault(first.stream_index, []).append(
                (first.operand_span[0], run[-1][0].operator_span[1], new))
        if not patches:
            return 0
        before = _glyph_origins(page)
        for si, items in patches.items():
            data = streams[si]
            for a, b, new in sorted(items, reverse=True):
                data = data[:a] + new + data[b:]
            self.doc.update_stream(xrefs[si], data)
        # the joined page must draw every glyph where the original did: if not,
        # the original streams go back and the page is left as it was
        after = _glyph_origins(self.doc[pno])
        if len(after) != len(before) or any(
                ca != cb or abs(pa[0] - pb[0]) > 1e-3 or abs(pa[1] - pb[1]) > 1e-3
                for (ca, pa), (cb, pb) in zip(before, after)):
            for si in patches:
                self.doc.update_stream(xrefs[si], streams[si])
            return 0
        return sum(len(v) for v in patches.values())

    # ------------------------------------------------------------ model

    def _codec(self, page: pymupdf.Page, resource: str) -> FontCodec:
        fonts = {f[4]: f[0] for f in page.get_fonts(full=True)}
        if resource not in fonts:
            raise UnsupportedFont(f"font resource /{resource} not found")
        key = (fonts[resource], resource)
        if key not in self._codecs:
            try:
                self._codecs[key] = load_codec(self.doc, fonts[resource], resource)
            except UnsupportedFont:
                raise
            except Exception as e:  # noqa: BLE001  damaged font objects: MuPDF raises several types
                raise UnsupportedFont(f"font /{resource} cannot be read: {e}") from e
        return self._codecs[key]

    def codec_for(self, pno: int, op: TextOp) -> FontCodec:
        if op.state.font is None:
            raise NotEditable("text shown before any font was selected")
        return self._codec(self.doc[pno], op.state.font)

    def op_codes(self, pno: int, op: TextOp) -> list[int]:
        codec = self.codec_for(pno, op)
        return [c for s in op.strings for c in codec.codes(s.value)]

    def page_model(self, pno: int) -> PageModel:
        m = self._pages.get(pno)
        if m is not None:
            self._pages.move_to_end(pno)
            return m
        page = self.doc[pno]
        xrefs = page.get_contents()
        streams = [self.doc.xref_stream(x) or b"" for x in xrefs]
        try:
            ops, notes = text_ops(streams)
        except ValueError as e:  # damaged content stream: show the page, but edit nothing on it
            ops, notes = [], [f"content stream not readable: {e}"]
        trace = page.get_texttrace()
        flat = [(si, span, ch) for si, span in _drawn_spans(trace) for ch in span["chars"]]
        glyphs: list[GlyphInfo] = []
        by_op: dict[int, list[GlyphInfo]] = {}
        span_of = []
        problem = None
        try:
            per_op = [(op, self.op_codes(pno, op)) for op in ops]
            total = sum(len(c) for _, c in per_op)
            if len(flat) > total:
                flat = self._drop_flattened(pno, streams, per_op, flat)
            if len(flat) > total and self._annotation_glyphs_follow(pno, page, per_op, flat):
                flat = flat[:total]  # the rest is the text of annotations and form fields: not editable here
            if total != len(flat):
                problem = (f"text on this page is drawn in a way ReGlyph cannot edit yet "
                           f"(texttrace {len(flat)} glyphs, content streams {total}; {', '.join(notes) or 'Type 3?'})")
            else:
                k = 0
                for op, codes in per_op:
                    lst = by_op.setdefault(op.ordinal, [])
                    for i, code in enumerate(codes):
                        si, span, ch = flat[k]
                        g = GlyphInfo(op.ordinal, i, code, chr(ch[0]) if ch[0] >= 0 else "�",
                                      tuple(ch[3]), tuple(ch[2]), span_painted(span))
                        glyphs.append(g)
                        lst.append(g)
                        span_of.append((si, span["font"], span["size"], tuple(span["color"])))
                        k += 1
        except (UnsupportedFont, NotEditable) as e:
            problem = str(e)
        m = PageModel(ops, xrefs, glyphs, by_op, span_of, problem)
        self._pages[pno] = m
        while len(self._pages) > PAGE_MODEL_CACHE:
            self._pages.popitem(last=False)  # rebuilt from the document when asked for again
        return m

    def _annotation_glyphs_follow(self, pno: int, page: pymupdf.Page, per_op, flat) -> bool:
        """True when the surplus glyphs of the trace are annotation text.

        MuPDF draws a page's own content first and its annotations and form
        fields after it, so the trace is the content's glyphs followed by theirs.
        That is only believed when the page has annotations and every leading
        glyph is the character its code maps to; anything else stays refused.
        A code with no mapping proves nothing, so at least one glyph must have
        been checked and found equal.
        """
        if page.first_annot is None and page.first_widget is None:
            return False
        k = 0
        checked = 0
        for op, codes in per_op:
            codec = self.codec_for(pno, op)
            for code in codes:
                u = codec.char_of(code)
                ch = flat[k][2][0]
                if u is not None and len(u) == 1 and ch >= 0:
                    if u != chr(ch):
                        return False
                    checked += 1
                k += 1
        return checked > 0

    def _drop_flattened(self, pno: int, streams: list[bytes], per_op, flat) -> list:
        """The trace without the glyphs of annotations that a send-behind edit
        drew into the page (zorder: the forms named RGA...), which are not page
        text. Each form's glyphs follow those of the text operators before it;
        how many it draws is counted by drawing it alone in a scratch copy of
        the page."""
        dos = sorted((si, mt.start(), mt.group(1).decode("latin-1"))
                     for si, data in enumerate(streams) for mt in FLATTENED_FORM.finditer(data))
        if not dos:
            return flat
        counts = self._form_glyphs(pno, sorted({name for _, _, name in dos}))
        pos = [(op.stream_index, op.operator_span[0], len(codes)) for op, codes in per_op]
        cuts: list[tuple[int, int]] = []
        for si, off, name in dos:
            before = sum(n for s, o, n in pos if (s, o) < (si, off)) + sum(n for _, n in cuts)
            cuts.append((before, counts.get(name, 0)))
        out = list(flat)
        for start, n in reversed(cuts):
            del out[start:start + n]
        return out

    def _form_glyphs(self, pno: int, names: list[str]) -> dict[str, int]:
        tmp = pymupdf.open()
        try:
            tmp.insert_pdf(self.doc, from_page=pno, to_page=pno, links=False, annots=False, widgets=False)
            page = tmp[0]
            xs = page.get_contents()
            out = {}
            for name in names:
                tmp.update_stream(xs[0], f"q /{name} Do Q".encode("latin-1"))
                for x in xs[1:]:
                    tmp.update_stream(x, b"")
                out[name] = sum(len(span["chars"]) for _, span in _drawn_spans(page.get_texttrace()))
            return out
        finally:
            tmp.close()

    def invalidate(self, pno: int) -> None:
        self._pages.pop(pno, None)

    # ------------------------------------------------------------ hit test

    def glyph_at(self, pno: int, x_mu: float, y_mu: float) -> tuple[PageModel, int] | None:
        """Index (into ``PageModel.glyphs``) of the glyph under a MuPDF-space point."""
        m = self.page_model(pno)
        best = None
        for i, g in enumerate(m.glyphs):
            x0, y0, x1, y1 = g.bbox
            if x0 <= x_mu <= x1 and y0 <= y_mu <= y1:
                d = abs((x0 + x1) / 2 - x_mu) + abs((y0 + y1) / 2 - y_mu)
                if best is None or d < best[0]:
                    best = (d, i)
        return (m, best[1]) if best else None

    def op_text(self, pno: int, op: int) -> str:
        return "".join(g.char for g in self.page_model(pno).by_op.get(op, []))

    # ------------------------------------------------------------ the original's look

    def _own_glyphs(self, pno: int, resource: str) -> dict[str, list]:
        """Characters the page draws in font ``resource``, with their contours
        in the embedded program."""
        m = self.page_model(pno)
        out: dict[str, list] = {}
        for op in m.ops:
            if op.state.font != resource:
                continue
            codec = self.codec_for(pno, op)
            for g in m.by_op.get(op.ordinal, []):
                if len(out) >= MAX_REFERENCE_GLYPHS:
                    return out
                if g.char in out or not g.char.isalnum():
                    continue
                contours = codec.outline(g.code)
                if contours:
                    out[g.char] = contours
        return out

    def _match_size(self, own: dict[str, list], face, new_text: str) -> SizeMatch:
        from ...fonts.embed import outlines

        wanted = reference_kind(new_text)
        refs = {c for c in own if wanted(c)}
        subs = outlines(face, refs)
        return match_size((own[c], subs[c]) for c in sorted(subs))

    # ------------------------------------------------------------ editing

    def _save_original(self, xref: int) -> None:
        if xref not in self._original:
            self._original[xref] = self.doc.xref_stream(xref) or b""

    def keep_stream(self, pno: int, xref: int) -> None:
        """Remember a stream's bytes before an edit of page ``pno`` first changes
        it: one of the page's content streams, or a form the page draws, which
        ``restore_page`` then puts back too."""
        self._save_original(xref)
        if xref not in self.doc[pno].get_contents():
            self._extra.setdefault(pno, set()).add(xref)

    def keep_key(self, pno: int, xref: int, key: str) -> None:
        """Remember an object's key before an edit of page ``pno`` first changes
        it (an annotation's flags), which ``restore_page`` then puts back."""
        keys = self._keys.setdefault(pno, {})
        if (xref, key) not in keys:
            keys[(xref, key)] = self.doc.xref_get_key(xref, key)

    def restore_page(self, pno: int) -> None:
        """Put the page's content streams, the forms its edits changed and the
        keys they set back to what they were before any edit."""
        for xref in [*self.doc[pno].get_contents(), *sorted(self._extra.get(pno, ()))]:
            if xref in self._original:
                self.doc.update_stream(xref, self._original[xref])
        for (xref, key), (t, v) in self._keys.get(pno, {}).items():
            self.doc.xref_set_key(xref, key, "null" if t == "null" else v)
        self.invalidate(pno)

    def touched_pages(self) -> set[int]:
        out = set(self._extra) | set(self._keys)
        for pno in range(self.doc.page_count):
            if any(x in self._original for x in self.doc[pno].get_contents()):
                out.add(pno)
        return out

    def resolve(self, anchor: Anchor) -> Anchor | None:
        """Find the anchored text again (replay after other edits changed the operator)."""
        m = self.page_model(anchor.page)
        if m.problem or anchor.op >= len(m.ops):
            return None
        text = self.op_text(anchor.page, anchor.op)
        if text[anchor.start:anchor.end] == anchor.text:
            return anchor
        hits = [i for i in range(len(text)) if text.startswith(anchor.text, i)]
        if len(hits) == 1:
            return Anchor(anchor.page, anchor.op, hits[0], hits[0] + len(anchor.text), anchor.text)
        if not anchor.text:
            return None
        # An earlier edit that used a fallback font split its operator into
        # several; when that edit is off, later anchors shift by a few operators.
        found = []
        for op in range(max(0, anchor.op - 4), min(len(m.ops), anchor.op + 5)):
            if op == anchor.op:
                continue
            t = self.op_text(anchor.page, op)
            found += [(op, i) for i in range(len(t)) if t.startswith(anchor.text, i)]
        if len(found) == 1:
            op, i = found[0]
            return Anchor(anchor.page, op, i, i + len(anchor.text), anchor.text)
        return None

    def replace(self, anchor: Anchor, new_text: str, layout: Layout = Layout.ALIGN_LEFT,
                allow_overflow: bool = False, dry_run: bool = False,
                preferred_font: str | None = None) -> EditOutcome:
        """Replace the glyphs at ``anchor`` with ``new_text`` in the same font.

        ``dry_run`` computes the outcome (status, widths, overflow) without
        changing the document.
        """
        with self.lock:
            pno = anchor.page
            m = self.page_model(pno)
            if m.problem:
                return EditOutcome(EditStatus.UNSUPPORTED, m.problem)
            resolved = self.resolve(anchor)
            if resolved is None:
                return EditOutcome(EditStatus.CONFLICT, f"text {anchor.text!r} is no longer at its place")
            a = resolved
            op = m.ops[a.op]
            codec = self.codec_for(pno, op)
            st = op.state
            if st.size == 0:
                return EditOutcome(EditStatus.UNSUPPORTED, "font size is zero")

            new_codes, missing = [], []
            for ch in new_text:
                c = codec.code_for(ch)
                if c is None:
                    missing.append(ch)
                else:
                    new_codes.append(c)
            fb_face = fb_widths = None
            substituted = False
            match = SizeMatch()
            if missing:
                ps = SUBSET_TAG.sub("", codec.base_font)
                uniq = list(dict.fromkeys(missing))
                kind = "embedded font" if codec.program_kind else "font"
                why = f"the {kind} {ps} has no glyph for {''.join(uniq)}"
                if self.fallback is None or op.operator not in ("Tj", "TJ"):
                    return EditOutcome(EditStatus.MISSING_GLYPH, why, missing=uniq)
                own = self._own_glyphs(pno, st.font)
                fb_face, fb_widths, substituted, reason = self.fallback.choose(
                    ps, new_text, preferred_font, class_from_strokes(own.items()))
                if fb_face is None:
                    return EditOutcome(EditStatus.MISSING_GLYPH, f"{why}; {reason}", missing=uniq)
                if substituted:
                    match = self._match_size(own, fb_face, new_text)

            # Items of the operand: ("g", code, member) and ("k", value, member).
            items: list[tuple[str, float, int]] = []
            for mi, mem in enumerate(op.members):
                if mem.kind == "num":
                    items.append(("k", float(mem.value), mi))
                else:
                    for c in codec.codes(mem.value):
                        items.append(("g", c, mi))
            g_pos = [i for i, it in enumerate(items) if it[0] == "g"]
            first, last = g_pos[a.start], g_pos[a.end - 1] if a.end > a.start else g_pos[a.start]
            old_codes = [items[i][1] for i in g_pos[a.start:a.end]]
            inner_kerns = sum(it[1] for it in items[first:last + 1] if it[0] == "k")

            # glyphs the PDF gives no width (unused in the original subset): their
            # real advance from the program, written into the font when applied
            fill = {c: codec.program_width(c) for c in set(new_codes) if codec.width_is_missing(c)}

            def adv(code: int) -> float:  # TJ units (1/1000 of the font size, before Tz)
                w = fill.get(code) or codec.width(code)
                w += st.char_spacing * 1000 / st.size
                if codec.is_word_space(code):
                    w += st.word_spacing * 1000 / st.size
                return w

            def fb_adv(ch: str) -> float:
                # full-width characters keep their pitch; others narrow with their size
                k = 1.0 if is_full_width(ch) else match.scale
                return fb_widths[ch] * k + st.char_spacing * 1000 / st.size

            old_w = sum(adv(c) for c in old_codes) - inner_kerns
            new_w = sum(fb_adv(ch) for ch in new_text) if fb_face else sum(adv(c) for c in new_codes)
            delta = new_w - old_w

            # pt per TJ unit, measured from the drawn glyphs (includes Tz and the CTM)
            sel = m.by_op[a.op][a.start:a.end]
            sx0 = min(g.bbox[0] for g in sel)
            sx1 = max(g.bbox[2] for g in sel)
            unit_pt = (sx1 - sx0) / old_w if old_w > 1e-6 else st.size * st.h_scale / 1000
            pre = post = 0.0
            gap = 0.0
            n_new = len(new_text) if fb_face else len(new_codes)
            if layout == Layout.ALIGN_LEFT:
                post = delta
            elif layout == Layout.ALIGN_RIGHT:
                pre = delta
            elif layout == Layout.ALIGN_CENTER:
                pre = post = delta / 2
            elif layout == Layout.ALIGN_DECIMAL:
                def upto_dot(codes, text, width=None):
                    i = text.find(".") if "." in text else len(text)
                    return sum(width(ch) for ch in text[:i]) if width else sum(adv(c) for c in codes[:i])
                new_dot = upto_dot(None, new_text, fb_adv) if fb_face else upto_dot(new_codes, new_text)
                pre = new_dot - upto_dot(old_codes, a.text)
                post = delta - pre
            elif layout == Layout.FIT_BOX:
                if delta > 0 and n_new >= 2:
                    gap = delta / (n_new - 1)
                    if gap > FIT_MAX_TIGHTEN * 1000 and not allow_overflow:
                        return EditOutcome(EditStatus.OVERFLOW,
                                           "the new text does not fit even with tightened spacing",
                                           width_delta_pt=delta * unit_pt,
                                           overflow_pt=(delta - FIT_MAX_TIGHTEN * 1000 * (n_new - 1)) * unit_pt)
                    gap = min(gap, FIT_MAX_TIGHTEN * 1000) if not allow_overflow else gap
                    post = delta - gap * (n_new - 1)
                else:
                    post = delta

            # Free space on the line, in pt (MuPDF coordinates: x grows right).
            grow_left = pre * unit_pt
            grow_right = (delta - pre - gap * max(0, n_new - 1)) * unit_pt
            free_left, free_right = self._free_space(m, a, sx0, sx1)
            over = max(0.0, grow_right - free_right, grow_left - free_left)
            if over > OVERFLOW_TOLERANCE_PT and not allow_overflow:
                return EditOutcome(EditStatus.OVERFLOW,
                                   f"the new text needs {over:.1f} pt more than the free space on the line",
                                   width_delta_pt=delta * unit_pt, overflow_pt=over)

            needs_kerns = abs(pre) > 1e-6 or abs(post) > 1e-6 or gap > 1e-6
            fb_name = fb_face.postscript_name if fb_face else ""
            changed = (min(sx0, sx0 - grow_left), min(g.bbox[1] for g in sel),
                       max(sx1, sx1 + grow_right), max(g.bbox[3] for g in sel))
            new_anchor = Anchor(pno, a.op, a.start, a.start + len(new_text), new_text)
            if needs_kerns and op.operator in ("'", '"'):
                return EditOutcome(EditStatus.UNSUPPORTED,
                                   f"text shown with the {op.operator!r} operator can only be replaced by text "
                                   "of the same width")
            if dry_run:
                return EditOutcome(EditStatus.OK, width_delta_pt=delta * unit_pt, overflow_pt=over,
                                   anchor=new_anchor, rect_mu=changed, fallback_font=fb_name,
                                   substituted=substituted)
            if fb_face is not None:
                done = self._replace_with_fallback(pno, m, op, a, codec, items, first, last, new_text, fb_face,
                                                   fb_widths,
                                                   pre, post, gap, delta * unit_pt, over, changed, match)
                done.substituted = substituted and done.status == EditStatus.OK
                return done

            if fill:
                self._fill_widths(codec, fill)
            as_array = needs_kerns or op.operator == "TJ"
            data = self.doc.xref_stream(m.stream_xrefs[op.stream_index]) or b""
            operand = self._build_operand(data, op, codec, items, first, last, new_codes, pre, post, gap, as_array)
            self._write(pno, op, operand, "TJ" if as_array else op.operator)
            return EditOutcome(EditStatus.OK, width_delta_pt=delta * unit_pt, overflow_pt=over,
                               anchor=new_anchor, rect_mu=changed)

    def _fill_widths(self, codec: FontCodec, fill: dict[int, float]) -> None:
        """Write real advances for glyphs the font declared without one. Only
        widths that were 0 (or absent) change, so no existing text moves, and
        writing them again is harmless (undo keeps them)."""
        doc, xref = self.doc, codec.xref
        if codec.code_len == 1:  # simple fonts: /Widths
            t, v = doc.xref_get_key(xref, "Widths")
            target = int(v.split()[0]) if t == "xref" else None
            nums = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", doc.xref_object(target) if target else v)]
            for code, w in fill.items():
                k = code - codec.first_char
                if 0 <= k < len(nums) and nums[k] == 0:
                    nums[k] = round(w)
            arr = "[" + " ".join(_fmt_num(n).decode() for n in nums) + "]"
            if target:
                doc.update_object(target, arr)
            else:
                doc.xref_set_key(xref, "Widths", arr)
        else:  # Type0: add "cid [w]" entries to the descendant's /W
            dx = descendant_font(doc, xref)
            if dx is None:
                return
            t, v = doc.xref_get_key(dx, "W")
            target = int(v.split()[0]) if t == "xref" else None
            body = (doc.xref_object(target) if target else (v if t == "array" else "[]")).strip()[1:-1]
            by_cid = {cid: w for c, w in fill.items() if (cid := codec.cid(c)) is not None}
            body += "".join(f" {c} [{round(w)}]" for c, w in sorted(by_cid.items()))
            if target:
                doc.update_object(target, f"[{body.strip()}]")
            else:
                doc.xref_set_key(dx, "W", f"[{body.strip()}]")
        for c, w in fill.items():
            if (key := codec.cid(c)) is not None:  # widths are keyed by CID in a Type0 font
                codec.widths[key] = float(round(w))
        # MuPDF caches loaded fonts (with their widths) in its global store: drop
        # it, or the page would still render the old 0 width (overlapping glyphs)
        # until the file is reopened, while the saved file is right
        pymupdf.TOOLS.store_shrink(100)
        for pno in list(self._pages):
            self.invalidate(pno)

    def _free_space(self, m: PageModel, a: Anchor, sx0: float, sx1: float) -> tuple[float, float]:
        """Distance from the selection to the nearest other glyph on the same line, each side."""
        sel = m.by_op[a.op][a.start:a.end]
        oy = sum(g.origin[1] for g in sel) / len(sel)
        h = max(g.bbox[3] - g.bbox[1] for g in sel)
        ids = {(g.op, g.index) for g in sel}
        left, right = float("inf"), float("inf")
        for g in m.glyphs:
            if (g.op, g.index) in ids or g.char.isspace() or abs(g.origin[1] - oy) > 0.3 * h:
                continue
            if g.bbox[0] >= sx1 - 0.1:
                right = min(right, g.bbox[0] - sx1)
            elif g.bbox[2] <= sx0 + 0.1:
                left = min(left, sx0 - g.bbox[2])
        page = self.doc[a.page].rect
        right = min(right, page.x1 - sx1)
        left = min(left, sx0 - page.x0)
        return max(0.0, left), max(0.0, right)

    def _build_operand(self, data: bytes, op: TextOp, codec: FontCodec, items, first: int, last: int,
                       new_codes: list[int], pre: float, post: float, gap: float, as_array: bool) -> bytes:
        """New operand bytes. Members wholly before or after the selection keep
        their exact bytes; the strings where the selection starts and ends are
        split; kerns inside the selection are dropped (they were part of the old width)."""
        members = op.members
        start_m, end_m = items[first][2], items[last][2]
        before = [int(v) for k, v, mi in items[:first] if mi == start_m and k == "g"]
        after = [int(v) for k, v, mi in items[last + 1:] if mi == end_m and k == "g"]
        if not as_array:  # same width in a Tj: keep one string operand
            return encode_string_token(members[start_m], codec.encode(before + new_codes + after))

        def raw(tok) -> bytes:
            return data[tok.start:tok.end]

        def string(codes: list[int], like) -> list[bytes]:
            return [encode_string_token(like, codec.encode(codes))] if codes else []

        out: list[bytes] = [raw(members[mi]) for mi in range(start_m)]
        out += string(before, members[start_m])
        if abs(pre) > 1e-6:
            out.append(_fmt_num(pre))
        if gap > 1e-6 and len(new_codes) > 1:
            for i, c in enumerate(new_codes):
                out += string([c], members[start_m])
                if i < len(new_codes) - 1:
                    out.append(_fmt_num(gap))
        else:
            out += string(new_codes, members[start_m])
        if abs(post) > 1e-6:
            out.append(_fmt_num(post))
        out += string(after, members[end_m])
        out += [raw(members[mi]) for mi in range(end_m + 1, len(members))]
        return b"[" + b" ".join(out) + b"]"

    def _replace_with_fallback(self, pno, m, op, a, codec, items, first, last, new_text, face, widths, pre, post, gap,
                               delta_pt, over, changed, match: SizeMatch) -> EditOutcome:
        """Split the operator: text before | switch to the fallback font, new text | switch back | text after.
        Consecutive show operators continue from the same text position, so nothing moves."""
        from ...fonts.embed import FallbackError

        page = self.doc[pno]
        try:
            fb = self.fallback.prepare(page, face, new_text)
        except FallbackError as e:
            return EditOutcome(EditStatus.MISSING_GLYPH, str(e), missing=list(dict.fromkeys(new_text)))
        res = fb.resources[page.xref]
        xref = m.stream_xrefs[op.stream_index]
        self._save_original(xref)
        data = self.doc.xref_stream(xref) or b""
        members = op.members
        start_m, end_m = items[first][2], items[last][2]
        before = [int(v) for k, v, mi in items[:first] if mi == start_m and k == "g"]
        after = [int(v) for k, v, mi in items[last + 1:] if mi == end_m and k == "g"]

        def raw(tok) -> bytes:
            return data[tok.start:tok.end]

        def string(codes, like) -> list[bytes]:
            return [encode_string_token(like, codec.encode(codes))] if codes else []

        before_items = [raw(members[mi]) for mi in range(start_m)] + string(before, members[start_m])
        after_items = string(after, members[end_m]) + [raw(members[mi]) for mi in range(end_m + 1, len(members))]
        size = _fmt_num(op.state.size)
        fb_size = _fmt_num(op.state.size * match.scale)
        # TJ numbers are thousandths of the current size: rescale them to the substitute's
        pre, post, gap = pre / match.scale, post / match.scale, gap / match.scale
        new_items: list[bytes] = []
        codes = [fb.codes[ch] for ch in new_text]
        run = b""  # hex digits of codes with no adjustment between them
        pending = pre
        for i, (ch, c) in enumerate(zip(new_text, codes)):
            # a resized full-width glyph is centred in its original advance
            pad = widths[ch] * (1 - match.scale) / 2 / match.scale if is_full_width(ch) else 0.0
            pending -= pad
            if abs(pending) > 1e-6:
                if run:
                    new_items.append(b"<" + run + b">")
                    run = b""
                new_items.append(_fmt_num(pending))
            run += c.to_bytes(2, "big").hex().encode()
            pending = -pad + (gap if gap > 1e-6 and i < len(codes) - 1 else 0.0)
        if run:
            new_items.append(b"<" + run + b">")
        if abs(pending + post) > 1e-6:
            new_items.append(_fmt_num(pending + post))
        parts: list[bytes] = []
        if before_items:
            parts.append(b"[" + b" ".join(before_items) + b"] TJ")
        parts.append(b"/" + res.encode() + b" " + fb_size + b" Tf")
        if match.shift:
            parts.append(_fmt_num(op.state.rise + match.shift * op.state.size / 1000) + b" Ts")
        if new_items:
            parts.append(b"[" + b" ".join(new_items) + b"] TJ")
        if match.shift:
            parts.append(_fmt_num(op.state.rise) + b" Ts")
        parts.append(b"/" + op.state.font.encode("latin-1") + b" " + size + b" Tf")
        if after_items:
            parts.append(b"[" + b" ".join(after_items) + b"] TJ")
        a0, _ = op.operand_span
        _, ob = op.operator_span
        self.doc.update_stream(xref, data[:a0] + b" ".join(parts) + data[ob:])
        self.invalidate(pno)
        new_op = a.op + (1 if before_items else 0)
        return EditOutcome(EditStatus.OK, width_delta_pt=delta_pt, overflow_pt=over,
                           anchor=Anchor(pno, new_op, 0, len(new_text), new_text), rect_mu=changed,
                           fallback_font=fb.face.postscript_name)

    def _write(self, pno: int, op: TextOp, operand: bytes, operator: str) -> None:
        m = self.page_model(pno)
        xref = m.stream_xrefs[op.stream_index]
        self._save_original(xref)
        data = self.doc.xref_stream(xref) or b""
        a, b = op.operand_span
        oa, ob = op.operator_span
        data = data[:a] + operand + data[b:oa] + operator.encode() + data[ob:]
        self.doc.update_stream(xref, data)
        self.invalidate(pno)

    # ------------------------------------------------------------ export

    def save_copy(self, path: Path, **kw) -> None:
        with self.lock:
            self.doc.save(str(path), **kw)
