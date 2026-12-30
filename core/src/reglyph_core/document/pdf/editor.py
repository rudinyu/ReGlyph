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
* text operators whose glyphs cannot be told (a font that cannot be read, a
  hidden layer); the rest of the page stays editable (``_glyphs_by_colour``)
* text inside a Form XObject that could not be made part of the page when the
  page was first used (``forms.inline_forms``)
* glyphs the subset font cannot draw (needs the font index of phase 4)
* text wider than the free space unless the caller allows the overflow

A ``TextStyle`` draws the new text wider, narrower, taller or lower than the
old, or in a text box of a given width (``_replace_styled``). The operator is
then split as it is for a fallback font, with one ``TJ`` per line of the box:
``Tf`` and ``Tz`` set the size, ``Ts`` the line, and kerning brings the pen
back, so the text matrix is never touched and what follows does not move.

Many PDFs draw one word or number with several operators (one for each glyph,
or "@" and "999.10" apart). Neighbouring operators that draw alike and go on
from each other form a ``Run``, and a selection may cover several of them
(``Anchor.end_op``). Such an edit first moves the selected glyphs into the
first of these operators, kerned to where they were (``_merge``); the others
keep their place in the stream and their pen movement, so nothing else moves
and the operators are counted as before. From there it is an ordinary edit.
"""

from __future__ import annotations

import re
import threading
from collections import Counter, OrderedDict
from dataclasses import dataclass, field, replace
from difflib import SequenceMatcher
from enum import Enum
from pathlib import Path

import pymupdf

from ...render.text_layer import LayerFont
from ...fonts.shape import SizeMatch, class_from_strokes, is_full_width, match_size, reference_kind
from ...text.numbers import decimal_at
from ...text.wrap import wrap
from .added_text import Layer
from .content_stream import TextOp, encode_string_token, text_ops, tokenize
from .forms import inline_forms
from .font_codec import FontCodec, UnsupportedFont, descendant_font, load_codec
from .page_space import to_mupdf
from .spacing import ALIKE, letter_gaps, respace, tracking

SUBSET_TAG = re.compile(r"^[A-Z]{6}\+")
MAX_REFERENCE_GLYPHS = 80  # of the original font, for matching a substitute to it
FIT_MAX_TIGHTEN = 0.15  # FIT_BOX may tighten each gap by at most 15 % of an em
OVERFLOW_TOLERANCE_PT = 0.5
CELL_GAP_PT = 1.0  # text that grows stops this far from the middle of its cell's side
REST = -1  # in place of a code: a further letter of a shape that stands for several, drawn with the first
SHAPE_SLOPE = 0.05  # text this little askew is read as straight
PAGE_MODEL_CACHE = 32  # parsed pages kept; searching a long document must not keep them all


class Layout(str, Enum):
    """How the new text is placed relative to the old (plan section 9 LayoutMode)."""

    ALIGN_LEFT = "align_left"  # start stays; following text on the line keeps its place
    ALIGN_RIGHT = "align_right"  # end stays
    ALIGN_CENTER = "align_center"
    ALIGN_DECIMAL = "align_decimal"  # decimal separator stays
    FIT_BOX = "fit_box"  # keep start and end; tighten spacing if the new text is wider


@dataclass(frozen=True)
class TextStyle:
    """How the new text differs from the old in size and room."""

    width: float = 1.0  # of the glyphs and their spacing, 1 = as the old text
    height: float = 1.0  # of the glyphs (and of the distance between lines)
    box_width_pt: float | None = None  # break the text into lines no wider than this
    dx_pt: float = 0.0  # moved to the right and down, as seen on the screen
    dy_pt: float = 0.0
    push: bool = False  # without room, move the text beside it on the line along
    # the side of its box the text's lines stand at ("align_left", "align_center",
    # "align_right"); None: the side the layout keeps. Only with ``box_width_pt``
    align: str | None = None
    # the fill colour of the new text (r, g, b, each 0-1); None: the old text's
    color: tuple[float, float, float] | None = None

    @property
    def plain(self) -> bool:
        """The old text's size and place (``push`` matters only without room)."""
        return (abs(self.width - 1) < 1e-4 and abs(self.height - 1) < 1e-4 and self.box_width_pt is None
                and not self.moved and self.color is None)

    @property
    def moved(self) -> bool:
        return abs(self.dx_pt) > 1e-3 or abs(self.dy_pt) > 1e-3

    @classmethod
    def of(cls, d: dict | None) -> TextStyle:
        """From an edit record. Raises ValueError for values no edit can have
        (a damaged project)."""
        d = d or {}
        w, h, box = d.get("width", 1.0), d.get("height", 1.0), d.get("box_width_pt")
        dx, dy, push = d.get("dx_pt", 0.0), d.get("dy_pt", 0.0), d.get("push", False)
        for v, low, high in ((w, 0.2, 5), (h, 0.2, 5), (dx, -20000, 20000), (dy, -20000, 20000),
                             *(((box, 1e-6, 20000),) if box is not None else ())):
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not low <= v <= high:
                raise ValueError("the size or place of the text is out of range")
        if not isinstance(push, bool):
            raise ValueError("push is neither true nor false")
        align = d.get("align")
        if align not in (None, "align_left", "align_center", "align_right"):
            raise ValueError("the text has an unknown alignment")
        color = d.get("color")
        if color is not None:
            if not isinstance(color, (list, tuple)) or len(color) != 3 or not all(
                    isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 1 for v in color):
                raise ValueError("the colour of the text is not three numbers from 0 to 1")
            color = tuple(float(v) for v in color)
        return cls(float(w), float(h), None if box is None else float(box), float(dx), float(dy), push, align,
                   color)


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
    dir: tuple[float, float] = (1.0, 0.0)  # of the baseline
    wmode: int = 0  # 1: vertical writing, the glyphs go down
    # one shape can stand for several characters ("fi", or letters that touched in a scan): it is as many
    # of these, side by side in its box, and ``index`` counts characters, not shapes
    part: int = 0  # which of its shape's characters this is
    of: int = 1  # how many there are


@dataclass(frozen=True)
class Frame:
    """The page seen along the text: ``s`` grows the way the text runs, ``t`` the
    way its lines follow each other. For horizontal text that is x and y; for
    vertical text down and to the left. Everything about room is worked out in
    these coordinates, so one code serves every direction."""

    u: tuple[float, float] = (1.0, 0.0)
    wmode: int = 0

    @classmethod
    def of(cls, g: GlyphInfo) -> Frame | None:
        """None for text at an angle that is not a right one."""
        dx, dy = (round(v) for v in g.dir)
        if abs(g.dir[0] - dx) > 0.01 or abs(g.dir[1] - dy) > 0.01 or abs(dx) + abs(dy) != 1:
            return None
        return cls((float(-dy), float(dx)) if g.wmode else (float(dx), float(dy)), g.wmode)

    def rect(self, r) -> tuple[float, float, float, float]:
        """A page rectangle in this frame."""
        (a, b), pts = self.u, ((r[0], r[1]), (r[2], r[3]))
        s = sorted(x * a + y * b for x, y in pts)
        t = sorted(-x * b + y * a for x, y in pts)
        return s[0], t[0], s[1], t[1]

    def page(self, r) -> tuple[float, float, float, float]:
        """... and back."""
        (a, b), pts = self.u, ((r[0], r[1]), (r[2], r[3]))
        x = sorted(s * a - t * b for s, t in pts)
        y = sorted(s * b + t * a for s, t in pts)
        return x[0], y[0], x[1], y[1]

    def same(self, g: GlyphInfo) -> bool:
        return Frame.of(g) == self

    def base(self, g: GlyphInfo) -> float:
        """Where the glyph's line is: its baseline, or the middle of a vertical column."""
        if self.wmode:
            r = self.rect(g.bbox)
            return (r[1] + r[3]) / 2
        return -g.origin[0] * self.u[1] + g.origin[1] * self.u[0]

    def em(self, g: GlyphInfo) -> float:
        """Size of an em across the line as drawn (pt). MuPDF makes its glyph
        boxes exactly that high; its span size is the length of an em along the
        line, another number when ``Tz`` or the matrix stretches the text."""
        r = self.rect(g.bbox)
        return r[3] - r[1]

    @property
    def band(self) -> tuple[float, float]:
        """What a line's ink takes up on both sides of ``base``, in em."""
        return (-0.5, 0.5) if self.wmode else (-0.8, 0.22)


# what may lie between two operators of a run, in em
RUN_MAX_OVERLAP = 0.15  # a kerned pair ("AV")
RUN_MIN_GAP, RUN_MAX_GAP = 0.1, 0.25  # bounds of half a space: a wider gap is a word space
RUN_HAN_GAP = 0.3  # between full-width characters, which have no word spaces
RUN_BLANK_GAP = 1.0  # beside a blank that is in the text
RUN_BASELINE = 0.05


TWIN = 0.15  # of the font size: how far a second copy of a text may stand off (a drop shadow)


def same_place(a: list[GlyphInfo], b: list[GlyphInfo], size: float) -> bool:
    """Whether two lists of the same characters are drawn over each other, glyph for glyph."""
    return len(a) == len(b) and all(max(abs(g.origin[0] - h.origin[0]), abs(g.origin[1] - h.origin[1])) <= TWIN * size
                                    and g.wmode == h.wmode for g, h in zip(a, b))


@dataclass
class Run:
    """Neighbouring operators that read as one piece of text."""

    ops: list[int] = field(default_factory=list)  # those without glyphs too (emptied by an edit)
    glyphs: list[GlyphInfo] = field(default_factory=list)
    starts: dict[int, int] = field(default_factory=dict)  # operator -> index of its first glyph here

    @property
    def text(self) -> str:
        return "".join(g.char for g in self.glyphs)

    def add(self, op: int, glyphs: list[GlyphInfo]) -> None:
        self.ops.append(op)
        self.starts[op] = len(self.glyphs)
        self.glyphs += glyphs


@dataclass
class PageModel:
    ops: list[TextOp]
    stream_xrefs: list[int]
    glyphs: list[GlyphInfo]  # texttrace order == content order
    by_op: dict[int, list[GlyphInfo]]
    span_of: list[tuple[int, str, float, tuple]]  # per glyph: (span id, font name, size, color)
    problem: str | None = None  # set when the page cannot be edited
    # what is drawn but cannot be edited: (glyph, font name, size, why). ``op`` is the
    # operator, or -1 for text that is not in the page's own streams
    locked: list[tuple[GlyphInfo, str, float, str]] = field(default_factory=list)
    look: tuple | None = field(default=None, repr=False)  # of ``PdfEditor.twins``
    runs: list[Run] | None = None  # made when first asked for (``PdfEditor.runs``)
    run_of: dict[int, Run] = field(default_factory=dict)  # operator -> its run
    drawn: list[tuple[float, float, float, float]] | None = None  # boxes of shapes and pictures (``drawn``)
    sizes: dict[int, float] | None = field(default=None, repr=False)  # of ``size_of``

    def size_of(self, g: GlyphInfo) -> float:
        """How large (pt) the page shows glyph ``g``: the size its operator names, as the text and
        page matrices scale it."""
        if self.sizes is None:
            self.sizes = {id(h): s[2] for h, s in zip(self.glyphs, self.span_of)}
        return self.sizes.get(id(g)) or self.ops[g.op].state.size


@dataclass(frozen=True)
class Anchor:
    page: int
    op: int
    start: int  # glyph index within the operator
    end: int  # exclusive
    text: str  # text expected at [start, end)
    # the last operator, when the text goes on past ``op``; ``end`` then counts on
    # through the glyphs of the run
    end_op: int | None = None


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
    overflow_axis: str = "x"  # "y": it is the lines above or below that are in the way
    room_pt: float = 0.0  # free width beside the old text, on the side(s) the new text grows to
    lines: int = 1
    # how far the text after it on the line was moved to make room; negative: the text before it, back
    pushed_pt: float = 0.0
    in_cell: bool = False  # with an overflow: it is the side of its table cell the text would go over


PART_OF_SHAPE = ("one shape of this font stands for several letters: select all of them to change their size, "
                 "place or colour")
NOT_PAGE_TEXT = "this text belongs to a comment, a form field or an embedded object, not to the page's own text"


def span_painted(span: dict) -> bool:
    """Whether a texttrace span puts ink on the page. Text in render mode 3
    (MuPDF's span type 3) or with no opacity is only there to be searched and
    copied: the OCR text layer of a searchable scan, as Acrobat or a scanner's
    software write it."""
    return span.get("type") != 3 and span.get("opacity", 1.0) > 0


PAGE_COVER = 0.9  # of the page: a picture this large drawn over text is what the page shows


def covered_until(page: pymupdf.Page) -> int:
    """The drawing order (a trace's ``seqno``) before which text cannot be seen: a picture over
    the whole page, that lets nothing through, is drawn on top of it, as some scanning software
    puts the scan over its OCR text. -1 when there is none."""
    whole = pymupdf.Rect(page.rect * page.derotation_matrix).normalize()

    def covers(box) -> bool:
        return (pymupdf.Rect(box) & whole).get_area() >= PAGE_COVER * whole.get_area()

    if not page.get_images() or not (big := [i for i in page.get_image_info(xrefs=True)
                                             if covers(i["bbox"]) and not i.get("has-mask")]):
        return -1
    log = page.get_bboxlog()
    last = max((i for i, (kind, box) in enumerate(log) if kind == "fill-image" and covers(box)), default=-1)
    if not any("text" in kind for kind, _ in log[:last + 1]):
        return -1
    from .zorder import _Walker

    seen = [d.draw_st.see_fill() for d in _Walker(page.parent, page).draws
            if d.kind in ("image", "inline") and (d.kind == "inline" or d.xref in {i.get("xref") for i in big})]
    return last if seen and not any(seen) else -1


def _drawn_spans(trace: list[dict]) -> list[tuple[int, dict]]:
    """The trace's spans, each piece of text once.

    Text drawn with render mode 2 (fill and stroke, the usual fake bold) is
    reported by MuPDF twice: its fill spans, then stroke spans with the very
    same glyphs. One text object can hold several spans (another font or size
    within it, as an edit in another size writes), and then all the fills come
    before all the strokes. The stroke half is dropped; stroke spans that do
    not follow their fills (render mode 1, outline text) are kept.
    """
    def glyphs(span: dict) -> list:
        return [(c[0], tuple(c[2])) for c in span["chars"]]

    out = []
    i = 0
    while i < len(trace):
        if trace[i]["type"] == 1:
            fills = strokes = 0
            while fills < i and trace[i - 1 - fills]["type"] == 0:
                fills += 1
            while i + strokes < len(trace) and trace[i + strokes]["type"] == 1:
                strokes += 1
            n = next((n for n in range(min(fills, strokes), 0, -1)
                      if all(glyphs(trace[i - n + j]) == glyphs(trace[i + j]) for j in range(n))), 0)
            if n:
                i += n
                continue
        out.append((i, trace[i]))
        i += 1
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


@dataclass
class _Push:
    """Text to move along its line to make room (``PdfEditor._push``)."""

    by: float  # pt, negative: back along the line (the text before the edit)
    end: float  # where the moved text ends then
    over: float  # ... and how far that is into something else
    rest: bool  # the rest of the edited operator on that side moves
    ops: list[TextOp]  # other operators that move, the last in the stream first


def _vertical_cell(ch, span: dict, advance: float, top: float) -> tuple[float, float, float, float]:
    """The page box of a glyph in vertical writing. MuPDF gives it no width, so
    it could not even be clicked; its origin is on the horizontal baseline at
    the left of the em square."""
    (ox, oy), (dx, dy), b = ch[2], span["dir"], ch[3]
    if abs(dx) < 0.99:  # vertical writing that is turned as well
        return tuple(b)
    em, size = b[3] - b[1], span["size"]
    y0 = oy - top * em * dx / 1000
    y1 = y0 + advance * em * dx / 1000
    x1 = ox + size * dx
    return min(ox, x1), min(y0, y1), max(ox, x1), max(y0, y1)


def _room(layout: Layout, left: float, right: float) -> float:
    """Free width (pt) a text placed by ``layout`` can grow into."""
    if layout in (Layout.ALIGN_RIGHT, Layout.ALIGN_DECIMAL):
        return left
    return 2 * min(left, right) if layout == Layout.ALIGN_CENTER else right


def _past(cell, old, new) -> tuple[float, float]:
    """How far text goes over the sides of its cell, along and across the line, if it did not
    before. All boxes are in the frame of the line."""
    if cell is None:
        return 0.0, 0.0
    along = max(min(new[2] - old[2], new[2] - cell[2] + CELL_GAP_PT), min(old[0] - new[0], cell[0] + CELL_GAP_PT - new[0]))
    across = max(min(new[3] - old[3], new[3] - cell[3]), min(old[1] - new[1], cell[1] - new[1]))
    return max(0.0, along), max(0.0, across)


def _cell_room(cell, old, left: float, right: float) -> tuple[float, float]:
    return max(0.0, min(left, old[0] - cell[0] - CELL_GAP_PT)), max(0.0, min(right, cell[2] - CELL_GAP_PT - old[2]))


def _unseen_widths(text: str, drawn: list[tuple[str, float]], room: float, extra: float) -> dict[str, int]:
    """Widths (1/1000 of the font size, without the ``extra`` spacing after each character) for
    ``text`` in an invisible layer: those of the text there (``drawn``: characters and advances),
    less where the ``room`` does not allow them."""
    def mean(full: bool) -> float | None:
        own = [w for ch, w in drawn if not ch.isspace() and is_full_width(ch) == full and w > 0]
        return sum(own) / len(own) if own else None

    wide, narrow = mean(True), mean(False)
    wide = wide or 2 * (narrow or 500.0)
    narrow = narrow or wide / 2
    like = {ch: wide if is_full_width(ch) else narrow for ch in text}
    fit = min(1.0, room / max(1e-6, sum(like[ch] for ch in text)))
    return {ch: max(1, int(w * fit - extra)) for ch, w in like.items()}


class PdfEditor:
    """Edits one open PyMuPDF document in place. Not thread-safe: callers hold ``lock``.

    ``fallback`` (optional) supplies glyphs the embedded subset lacks from the
    installed full font (plan section 4, step 4).
    """

    def __init__(self, doc: pymupdf.Document, fallback=None):
        self.doc = doc
        self.fallback = fallback
        self.lock = threading.RLock()
        self.layer_font = LayerFont(doc)  # for new text in an invisible layer
        self.added = Layer(doc)  # text added to the pages, drawn after their own content
        self._codecs: dict[tuple[int, str], FontCodec] = {}
        self._pages: OrderedDict[int, PageModel] = OrderedDict()  # least recently used first
        self._original: dict[int, bytes] = {}  # stream xref -> bytes before any edit
        self._extra: dict[int, set[int]] = {}  # page -> other streams (forms) its edits changed
        self._fonts: dict[int, dict[str, int]] = {}  # page -> its font resources, until it changes
        self._prepared: set[int] = set()  # pages whose forms were made part of them
        self._keys: dict[int, dict] = {}  # page -> {(xref, key): value before any edit}
        self._cells: dict[int, list] = {}  # page -> its table cells, when first asked for (``cell_around``)
        self.joined_runs = 0  # one-glyph runs joined when the document was opened
        for pno in range(doc.page_count):
            page = doc[pno]
            if any(f[2] == "Type3" for f in page.get_fonts(full=True)):
                self.joined_runs += self._join_runs(pno)

    def prepare(self, pno: int) -> None:
        """Make the text of the page's forms text of the page (``forms``), once
        and before anything else is done to the page: the places of edits count
        on it. Done when a page is first used, since it takes a moment for each."""
        if pno in self._prepared:
            return
        self._prepared.add(pno)
        inlined = inline_forms(self.doc, pno)
        self._fonts.pop(pno, None)
        if inlined and any(f[2] == "Type3" for f in self.doc[pno].get_fonts(full=True)):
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
        fonts = self._fonts.get(page.number)
        if fonts is None:
            fonts = self._fonts[page.number] = {f[4]: f[0] for f in page.get_fonts(full=True)}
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
        self.prepare(pno)
        with self.added.off(pno):
            return self._read_page(pno)

    def _read_page(self, pno: int) -> PageModel:
        page = self.doc[pno]
        xrefs = page.get_contents()
        streams = [self.doc.xref_stream(x) or b"" for x in xrefs]
        try:
            ops, notes = text_ops(streams)
        except ValueError as e:  # damaged content stream: show the page, but edit nothing on it
            ops, notes = [], [f"content stream not readable: {e}"]
        trace = page.get_texttrace()
        under = covered_until(page)
        flat = [(si, span, ch) for si, span in _drawn_spans(trace) for ch in span["chars"]]
        glyphs: list[GlyphInfo] = []
        by_op: dict[int, list[GlyphInfo]] = {}
        span_of = []
        locked = []
        problem = None
        per_op: list[tuple[TextOp, list[int] | None]] = []  # None: the font cannot be read
        why: dict[int, str] = {}
        for op in ops:
            try:
                per_op.append((op, self.op_codes(pno, op)))
            except (UnsupportedFont, NotEditable) as e:
                per_op.append((op, None))
                why[op.ordinal] = str(e)

        def info(op: TextOp | None, i: int, code: int, entry) -> GlyphInfo:
            _, span, ch = entry
            box = tuple(ch[3])
            if span["wmode"] and code >= 0:
                box = _vertical_cell(ch, span, *self.codec_for(pno, op).vertical(code))
            return GlyphInfo(op.ordinal if op else -1, i, code, chr(ch[0]) if ch[0] >= 0 else "\ufffd",
                             box, tuple(ch[2]), span_painted(span) and span.get("seqno", 0) >= under,
                             tuple(span["dir"]), span["wmode"])

        if not why and sum(len(c) for _, c in per_op) == len(flat):
            owner, k = [], 0
            for op, codes in per_op:
                owner.append(range(k, k + len(codes)))
                k += len(codes)
        else:
            owner = self._glyphs_by_colour(pno, xrefs, streams, ops, flat)
        if owner is None:
            total = sum(len(c or ()) for _, c in per_op)
            problem = (f"text on this page is drawn in a way ReGlyph cannot edit yet "
                       f"(texttrace {len(flat)} glyphs, content streams {total}; {', '.join(notes) or 'Type 3?'})")
        else:
            owned = set()
            for (op, codes), at in zip(per_op, owner):
                owned.update(at)
                shapes = None
                if codes is not None and len(codes) != len(at):
                    shapes = self._shapes_of_several(flat, at, len(codes))
                if codes is None or len(codes) != len(at) and shapes is None:
                    reason = why.get(op.ordinal, "the characters of this text cannot be told apart")
                    locked += [(info(op, i, -1, flat[k]), flat[k][1]["font"], flat[k][1]["size"], reason)
                               for i, k in enumerate(at)]
                    continue
                lst = by_op.setdefault(op.ordinal, [])
                if shapes is not None:
                    for code, ks in zip(codes, shapes):
                        si, span, _ = flat[ks[0]]
                        whole = info(op, 0, code, flat[ks[0]])
                        for n, k in enumerate(ks):
                            g = self._part_of(whole, n, len(ks), chr(flat[k][2][0]) if flat[k][2][0] >= 0 else "\ufffd",
                                              len(lst))
                            glyphs.append(g)
                            lst.append(g)
                            span_of.append((si, span["font"], span["size"], tuple(span["color"])))
                    continue
                for i, (code, k) in enumerate(zip(codes, at)):
                    si, span, _ = flat[k]
                    g = info(op, i, code, flat[k])
                    glyphs.append(g)
                    lst.append(g)
                    span_of.append((si, span["font"], span["size"], tuple(span["color"])))
            locked += [(info(None, 0, -1, e), e[1]["font"], e[1]["size"], NOT_PAGE_TEXT)
                       for k, e in enumerate(flat) if k not in owned]
        m = PageModel(ops, xrefs, glyphs, by_op, span_of, problem, locked)
        self._pages[pno] = m
        while len(self._pages) > PAGE_MODEL_CACHE:
            self._pages.popitem(last=False)  # rebuilt from the document when asked for again
        return m

    @staticmethod
    def _shapes_of_several(flat, at, count: int) -> list[list[int]] | None:
        """The entries ``at`` of the trace by the shape they are drawn with, when that makes ``count``
        shapes: MuPDF lists a shape that stands for several characters once for each, the further ones
        without a glyph. None when it does not, or the text runs at an angle: a share of a box is not where
        a character is then (a scan put in a little askew is still straight enough)."""
        shapes: list[list[int]] = []
        for k in at:
            _, span, ch = flat[k]
            if span["wmode"] or min(abs(v) for v in span["dir"]) > SHAPE_SLOPE:
                return None
            if ch[1] == -1 and shapes and flat[shapes[-1][0]][2][2] == ch[2]:
                shapes[-1].append(k)
            else:
                shapes.append([k])
        return shapes if len(shapes) == count else None

    @staticmethod
    def _part_of(g: GlyphInfo, n: int, of: int, char: str, index: int) -> GlyphInfo:
        """Character ``n`` of the ``of`` that shape ``g`` stands for, with its share of the box."""
        if of == 1:
            return replace(g, char=char, index=index)
        x0, y0, x1, y1 = g.bbox
        dx, dy = g.dir
        a, b = (n / of, (n + 1) / of) if dx + dy > 0 else (1 - (n + 1) / of, 1 - n / of)
        if abs(dx) > abs(dy):
            box, step = (x0 + a * (x1 - x0), y0, x0 + b * (x1 - x0), y1), (x1 - x0) * n / of
        else:
            box, step = (x0, y0 + a * (y1 - y0), x1, y0 + b * (y1 - y0)), (y1 - y0) * n / of
        return replace(g, char=char, index=index, bbox=box, part=n, of=of,
                       origin=(g.origin[0] + dx * step, g.origin[1] + dy * step))

    @staticmethod
    def _shape_at(glyphs: list[GlyphInfo], index: int) -> int:
        """Which shape of its operator the character ``index`` is drawn with."""
        return sum(g.part == 0 for g in glyphs[:index + 1]) - 1

    @staticmethod
    def _gaps(glyphs: list[GlyphInfo], items, sign: int) -> list[float]:
        """What the numbers of an operand (its ``items``) add after each character, in
        TJ units along the text: after the last letter of the shape before the number."""
        after, n = Counter(), -1
        for kind, v, _ in items:
            n += kind == "g"
            if kind == "k":
                after[n] -= sign * v
        out, n = [], -1
        for g in glyphs:
            n += g.part == 0
            out.append(float(after[n]) if g.part + 1 >= g.of else 0.0)
        return out

    def _whole_shapes(self, a: Anchor) -> tuple[Anchor, str, str]:
        """``a`` made longer to whole shapes, and the characters that adds before and after it."""
        run = self.run_of(a.page, a.op)
        if run is None or a.end <= a.start:
            return a, "", ""
        start = run.starts[a.op] + a.start
        end = start + (a.end - a.start)
        i, j = start, end
        while i > 0 and i < len(run.glyphs) and run.glyphs[i].part:
            i -= 1
        while j < len(run.glyphs) and run.glyphs[j].part:
            j += 1
        if (i, j) == (start, end):
            return a, "", ""
        return self.anchor_in(a.page, run, i, j), run.text[i:start], run.text[end:j]

    def _glyphs_by_colour(self, pno: int, xrefs: list[int], streams: list[bytes], ops: list[TextOp],
                          flat) -> list[list[int]] | None:
        """Which glyphs of the trace each text operator draws (indexes into
        ``flat``), for pages where counting does not tell: text in forms,
        annotations, form fields or hidden layers, or fonts that cannot be read.

        Every operator is given a colour of its own, the page is traced, and the
        colours are read back; the streams are then put back as they were. None
        when the trace is not the same text in other colours.
        """
        if not ops:
            return []
        if len(set(xrefs)) != len(xrefs):  # one stream drawn twice: its operators have no single place
            return None
        mark = 341 / 1024  # fractions of 1024 are exact, as text and as floats

        def colour(k: int) -> tuple[float, float, float]:
            return ((k % 1000 + 1) / 1024, (k // 1000 + 1) / 1024, mark)

        patched = []
        for si, data in enumerate(streams):
            out, at = [], 0
            for op in ops:
                if op.stream_index != si:
                    continue
                c = " ".join(f"{v:.10f}" for v in colour(op.ordinal))
                end = op.operator_span[1]
                out += [data[at:op.lead], f" {c} rg {c} RG ".encode(), data[op.lead:end], b" 0 g 0 G "]
                at = end
            patched.append(b"".join(out) + data[at:])
        try:
            for x, data in zip(xrefs, patched):
                self.doc.update_stream(x, data)
            spans = _drawn_spans(self.doc[pno].get_texttrace())
        finally:
            for x, data in zip(xrefs, streams):
                self.doc.update_stream(x, data)
        seen = [(span, ch) for _, span in spans for ch in span["chars"]]
        if len(seen) != len(flat) or any(
                a[0] != b[0] or abs(a[2][0] - b[2][0]) > 1e-3 or abs(a[2][1] - b[2][1]) > 1e-3
                for (_, a), (_, _, b) in zip(seen, flat)):
            return None
        by_colour = {colour(op.ordinal): op.ordinal for op in ops}
        owner: list[list[int]] = [[] for _ in ops]
        for k, (span, _) in enumerate(seen):
            c = tuple(span["color"])
            if len(c) == 3 and (o := by_colour.get(tuple(round(v * 1024) / 1024 for v in c))) is not None \
                    and all(abs(v * 1024 - round(v * 1024)) < 1e-2 for v in c):
                owner[o].append(k)
        return owner

    def invalidate(self, pno: int) -> None:
        self._pages.pop(pno, None)
        self._fonts.pop(pno, None)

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

    # ------------------------------------------------------------ text over several operators

    def runs(self, pno: int) -> list[Run]:
        """The editable text of a page in drawing order, operators that go on
        from each other taken together."""
        m = self.page_model(pno)
        if m.runs is not None:
            return m.runs
        size_of = {id(g): s[2] for g, s in zip(m.glyphs, m.span_of)}
        runs: list[Run] = []
        last: TextOp | None = None  # the last operator with glyphs in the current run
        for op in m.ops:
            glyphs = m.by_op.get(op.ordinal)
            if glyphs is None:  # its characters cannot be told: nothing goes on past it
                last = None
                continue
            goes_on = last is not None and self._alike(last, op)
            if goes_on and glyphs:
                goes_on = self._follows(pno, op, runs[-1].glyphs[-1], glyphs[0], size_of)
            if not goes_on:
                runs.append(Run())
            runs[-1].add(op.ordinal, glyphs)
            last = op if glyphs else last if goes_on else None
        m.runs = runs
        m.run_of = {k: r for r in runs for k in r.ops}
        return runs

    @staticmethod
    def _alike(a: TextOp, b: TextOp) -> bool:
        """Whether a glyph of ``b`` can be drawn by ``a``: the same state, and
        nothing drawn in between that it would come to lie under."""
        return (a.operator in ("Tj", "TJ") and b.operator in ("Tj", "TJ") and a.stream_index == b.stream_index
                and a.state == b.state and a.state.size > 0 and a.state.h_scale > 0
                and a.painted == b.painted and a.look.render < 4 and a.look.same(b.look))

    def _follows(self, pno: int, op: TextOp, a: GlyphInfo, b: GlyphInfo, size_of: dict[int, float]) -> bool:
        """Whether glyph ``b`` goes on from glyph ``a`` as the next of a word does."""
        frame = Frame.of(a)
        if frame is None or not frame.same(b) or a.painted != b.painted:
            return False
        ra, rb, em = frame.rect(a.bbox), frame.rect(b.bbox), frame.em(a)
        if em <= 0 or abs(frame.base(a) - frame.base(b)) > RUN_BASELINE * em:
            return False
        codec, st = self.codec_for(pno, op), op.state
        unit = self._unit_pt(codec, a, frame, size_of[id(a)])
        sign = -1 if frame.wmode else 1
        gap = rb[0] - ra[2] - sign * st.char_spacing * 1000 / st.size * unit
        em = 1000 * unit  # along the line
        if gap < -RUN_MAX_OVERLAP * em or rb[0] - ra[0] < 0.3 * (ra[2] - ra[0]):  # drawn again (fake bold)
            return False
        if a.char.isspace() or b.char.isspace():
            return gap <= RUN_BLANK_GAP * em
        if is_full_width(a.char) and is_full_width(b.char):
            return gap <= RUN_HAN_GAP * em
        blank = codec.code_for(" ")
        space = codec.width(blank) / 1000 if blank is not None and not frame.wmode else 0.25
        return gap <= min(max(space / 2, RUN_MIN_GAP), RUN_MAX_GAP) * em

    @staticmethod
    def _unit_pt(codec: FontCodec, g: GlyphInfo, frame: Frame, size: float) -> float:
        """Points on the page for one TJ unit. ``size``: of the glyph's span."""
        if frame.wmode:
            r = frame.rect(g.bbox)
            return (r[2] - r[0]) / codec.vertical(g.code)[0]
        return size / 1000

    def drawn(self, pno: int) -> list[tuple[float, float, float, float]]:
        """The boxes of the page's shapes, each subpath for itself, and pictures
        (MuPDF page space): table rules, cells, logos."""
        from .outline_text import OutlineError, bounds, read_paints

        m = self.page_model(pno)
        if m.drawn is None:
            page = self.doc[pno]
            out = [tuple(i["bbox"]) for i in page.get_image_info()]
            try:
                for p in read_paints([self.doc.xref_stream(x) or b"" for x in m.stream_xrefs]):
                    to_page = pymupdf.Matrix(*p.look.ctm) * to_mupdf(page)
                    out += [bounds(s.points, to_page) for s in p.shapes]
            except (OutlineError, ValueError):
                pass  # a drawing with too many shapes, or a damaged stream: only text counts
            m.drawn = out
        return m.drawn

    def cell_around(self, pno: int, box, frame: Frame) -> tuple[float, float, float, float] | None:
        """The table cell that text stands in, both boxes in ``frame``; None when there is none
        or its sides are not certain. Edits move no rules, so a page is looked at once."""
        if pno not in self._cells:
            from ..cells import page_cells

            try:
                cells = page_cells(self.doc[pno])
            except (ValueError, RuntimeError):  # a damaged page: only text counts
                cells = []
            # (rows without rules between them: the sides of their column are certain)
            self._cells[pno] = [c.box for c in cells if c.sure or c.why == "rows"]
        mid = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        for cell in self._cells[pno]:
            c = frame.rect(cell)
            if c[0] < mid[0] < c[2] and c[1] < mid[1] < c[3]:
                return c if box[0] > c[0] - 1 and box[2] < c[2] + 1 else None
        return None

    def run_of(self, pno: int, op: int) -> Run | None:
        self.runs(pno)
        return self.page_model(pno).run_of.get(op)

    def glyphs_of(self, a: Anchor) -> list[GlyphInfo]:
        """The glyphs at an anchor, as the page is now."""
        if a.end_op is None:
            return self.page_model(a.page).by_op.get(a.op, [])[a.start:a.end]
        run = self.run_of(a.page, a.op)
        k = run.starts[a.op] if run else 0
        return run.glyphs[k + a.start:k + a.end] if run else []

    def twins(self, a: Anchor) -> list[Anchor]:
        """The other copies of the text at ``a`` that the page draws in the same place: text drawn
        twice to look bold, a drop shadow, a coloured outline, an invisible copy to be searched."""
        own = self.glyphs_of(a)
        inked = [(i, g) for i, g in enumerate(own) if not g.char.isspace()]
        if not inked:
            return []
        m = self.page_model(a.page)
        mine = {id(g) for g in own}
        if m.look is None:  # asked for each match of a replace-all
            m.look = {id(g): i for i, g in enumerate(m.glyphs)}, [(r, r.text) for r in self.runs(a.page)]
        at, texts = m.look
        size = m.span_of[at[id(inked[0][1])]][2]
        text, out = "".join(g.char for g in own), []
        for run, t in texts:
            k = -1
            while (k := t.find(text, k + 1)) >= 0:
                part = run.glyphs[k:k + len(own)]
                if not mine & {id(g) for g in part} and same_place([g for _, g in inked],
                                                                   [part[i] for i, _ in inked], size):
                    out.append(self.anchor_in(a.page, run, k, k + len(own)))
        return out

    @staticmethod
    def anchor_in(pno: int, run: Run, start: int, end: int) -> Anchor:
        """The anchor of the glyphs [start, end) of a run; one operator if they are in one."""
        sel = run.glyphs[start:end]
        first, last = sel[0], sel[-1]
        return Anchor(pno, first.op, first.index, first.index + len(sel), "".join(g.char for g in sel),
                      last.op if last.op != first.op else None)

    def _resolve_run(self, a: Anchor) -> Anchor | None:
        """``resolve`` for text over several operators."""
        run = self.run_of(a.page, a.op)
        if run is not None:
            k = run.starts[a.op] + a.start
            if run.text[k:k + len(a.text)] == a.text:
                return self.anchor_in(a.page, run, k, k + len(a.text))
        runs = self.runs(a.page)
        near = [[run]] if run is not None else []
        near += [[r for r in runs if r.ops[-1] >= a.op - reach and r.ops[0] <= a.op + reach] for reach in (4, 16, 64)]
        for some in near:
            found = [(r, i) for r in some for t in (r.text,) for i in range(len(t)) if t.startswith(a.text, i)]
            if found:
                return self.anchor_in(a.page, found[0][0], found[0][1], found[0][1] + len(a.text)) \
                    if len(found) == 1 else None
        return None

    def _advance(self, codec: FontCodec, op: TextOp, code: int, vertical: bool) -> float:
        """How far a glyph moves the pen along the text, in TJ units."""
        st, sign = op.state, -1 if vertical else 1
        w = codec.vertical(code)[0] if vertical else codec.width(code)
        w += sign * st.char_spacing * 1000 / st.size
        return w + sign * st.word_spacing * 1000 / st.size if codec.is_word_space(code) else w

    def _merge(self, pno: int, m: PageModel, a: Anchor) -> tuple[bytes, Anchor]:
        """The content stream with the selected glyphs all in the operator
        ``a.op``, each where it was, and their anchor there. Every operator still
        moves the pen as far as before, so the others do not notice."""
        sel = self.glyphs_of(a)
        op = m.ops[a.op]
        codec = self.codec_for(pno, op)
        frame = Frame.of(sel[0])
        size = next(s[2] for g, s in zip(m.glyphs, m.span_of) if g is sel[0])
        unit = self._unit_pt(codec, sel[0], frame, size)
        # a TJ number moves the pen back along horizontal text, and on in vertical text
        sign = -1 if frame.wmode else 1
        data = self.doc.xref_stream(m.stream_xrefs[op.stream_index]) or b""

        def advance(code: int) -> float:
            return self._advance(codec, op, code, bool(frame.wmode))

        def kern(back: float) -> list[bytes]:
            return [_fmt_kern(sign * back)] if abs(back) > 1e-3 else []

        patches = []
        by_op: dict[int, list[GlyphInfo]] = {}
        for g in sel:
            by_op.setdefault(g.op, []).append(g)
        for k, glyphs in by_op.items():
            other = m.ops[k]
            items = [("k", float(t.value), mi) if t.kind == "num" else ("g", c, mi)
                     for mi, t in enumerate(other.members)
                     for c in ((None,) if t.kind == "num" else codec.codes(t.value))]
            g_pos = [i for i, it in enumerate(items) if it[0] == "g"]
            first, last = (g_pos[self._shape_at(m.by_op[k], g.index)] for g in (glyphs[0], glyphs[-1]))
            moves = sum(-sign * v if kd == "k" else advance(v) for kd, v, _ in items[first:last + 1])
            head, tail = self._around(data, other, codec, items, first, last)
            if k != a.op:
                middle = kern(-moves)
            else:
                like = other.members[items[first][2]]
                middle, string, pen = [], [], 0.0
                shapes = [g for g in sel if g.part == 0]
                for i, g in enumerate(shapes):
                    string.append(g.code)
                    step = advance(g.code)
                    if i + 1 < len(shapes):
                        drawn = (frame.rect(shapes[i + 1].bbox)[0] - frame.rect(g.bbox)[0]) / unit
                        back = kern(step - drawn) if abs(step - drawn) > 0.5 else []
                        step = drawn if back else step
                    else:
                        back = []
                    pen += step
                    if back:
                        middle += [encode_string_token(like, codec.encode(string)), *back]
                        string = []
                middle += [encode_string_token(like, codec.encode(string)), *kern(pen - moves)]
            patches.append((other.operand_span[0], other.operator_span[1],
                            b"[" + b" ".join(head + middle + tail) + b"] TJ"))
        for start, end, new in sorted(patches, reverse=True):
            data = data[:start] + new + data[end:]
        return data, Anchor(pno, a.op, a.start, a.start + len(sel), a.text)

    def _merged_model(self, m: PageModel, si: int, data: bytes, a: Anchor, merged: Anchor) -> PageModel:
        """The page as it would be after ``_merge``, without changing it."""
        sel = {id(g) for g in self.glyphs_of(a)}
        ops, _ = text_ops([data if i == si else self.doc.xref_stream(x) or b"" for i, x in enumerate(m.stream_xrefs)])
        glyphs, by_op = [], {k: [] for k in m.by_op}
        for g in m.glyphs:
            k = merged.op if id(g) in sel else g.op
            g = replace(g, op=k, index=len(by_op[k]))
            glyphs.append(g)
            by_op[k].append(g)
        return PageModel(ops, m.stream_xrefs, glyphs, by_op, m.span_of, None, m.locked)

    def _replace_run(self, anchor: Anchor, new_text: str, layout: Layout, allow_overflow: bool, dry_run: bool,
                     preferred_font: str | None, style: TextStyle | None) -> EditOutcome:
        """``replace`` for text over several operators."""
        pno = anchor.page
        m = self.page_model(pno)
        if m.problem:
            return EditOutcome(EditStatus.UNSUPPORTED, m.problem)
        a = self._resolve_run(anchor)
        if a is None:
            return EditOutcome(EditStatus.CONFLICT, f"text {anchor.text!r} is no longer at its place")
        if a.end_op is None:
            return self.replace(a, new_text, layout, allow_overflow, dry_run, preferred_font, style)
        si = m.ops[a.op].stream_index
        data, merged = self._merge(pno, m, a)
        out = self._replace_op(merged, new_text, layout, allow_overflow, True, preferred_font, style,
                               self._merged_model(m, si, data, a, merged))
        if dry_run or out.status != EditStatus.OK:
            return out
        xref = m.stream_xrefs[si]
        self._save_original(xref)
        before = self.doc.xref_stream(xref) or b""
        done = False
        try:
            self.doc.update_stream(xref, data)
            self.invalidate(pno)
            now = self.page_model(pno)
            em = Frame().em(m.by_op[a.op][a.start])
            if now.problem or len(now.glyphs) != len(m.glyphs) or any(
                    g.code != h.code or max(abs(g.origin[0] - h.origin[0]), abs(g.origin[1] - h.origin[1]))
                    > max(0.02, (RUN_BASELINE + 0.02) * em if h.op == a.op else 0.0)
                    for g, h in zip(m.glyphs, now.glyphs)):
                return EditOutcome(EditStatus.UNSUPPORTED, "the parts of this text cannot be joined")
            out = self._replace_op(merged, new_text, layout, allow_overflow, False, preferred_font, style, now)
            done = out.status == EditStatus.OK
            return out
        finally:
            if not done:
                self.doc.update_stream(xref, before)
                self.invalidate(pno)

    # ------------------------------------------------------------ the original's look

    def _own_glyphs(self, pno: int, resource: str) -> dict[str, list]:
        """Characters the page draws in font ``resource``, with their contours
        in the embedded program."""
        m = self.page_model(pno)
        out: dict[str, list] = {}
        for op in m.ops:
            if op.state.font != resource or op.ordinal not in m.by_op:
                continue
            codec = self.codec_for(pno, op)
            for g in m.by_op.get(op.ordinal, []):
                if len(out) >= MAX_REFERENCE_GLYPHS:
                    return out
                if g.char in out or not g.char.isalnum() or g.of > 1:
                    continue
                contours = codec.outline(g.code)
                if contours:
                    out[g.char] = contours
        return out

    def _codes_for(self, m: PageModel, op: TextOp, codec: FontCodec, sel: list[GlyphInfo],
                   text: str) -> list[int | None]:
        """The code to write each character of ``text`` with, in place of ``sel``; None for one
        the font does not have. A font made from a scan has many shapes for one letter, some of
        them traced or read wrongly: a character that stays keeps its own code, and one that is
        typed takes the code the text around it has for it, then the one the page uses most.
        A shape that stands for several characters is one code, then ``REST`` for each further one."""
        kept: dict[int, int] = {}
        for i, j, n in SequenceMatcher(None, [g.char for g in sel], list(text), autojunk=False).get_matching_blocks():
            for k in range(n):
                g = sel[i + k]
                if g.of == 1:
                    kept[j + k] = g.code
                elif g.part == 0 and k + g.of <= n and codec.glyph_has_outline(g.code):  # all of the shape stays
                    kept.update((j + k + q, REST if q else g.code) for q in range(g.of))
        near = {g.char: g.code for g in reversed(sel) if g.of == 1}
        used: Counter | None = None
        out: list[int | None] = []
        for j, ch in enumerate(text):
            if kept.get(j) == REST or kept.get(j + 1) == REST and j in kept:
                out.append(kept[j])
                continue
            code = codec.code_for(ch)
            if code is not None:  # (a font that is not embedded has none: its codes are not taken either)
                if j in kept or ch in near:
                    code = kept.get(j, near.get(ch))
                elif len(alike := [c for c, u in codec.to_unicode.items() if u == ch]) > 1 and not ch.isspace():
                    if used is None:
                        used = Counter(g.code for o in m.ops if o.state.font == op.state.font
                                       for g in m.by_op.get(o.ordinal, ()))
                    code = max((c for c in alike if used[c] and codec.glyph_has_outline(c)),
                               key=lambda c: (used[c], -c), default=code)
            elif j in kept and codec.program_kind and codec.glyph_has_outline(kept[j]):
                code = kept[j]  # the font does not say what it reads, but it stays
            out.append(code)
        return out

    def _own_face(self, m: PageModel, op: TextOp, codec: FontCodec, sel: list[GlyphInfo], missing: set[str],
                  text: str):
        """A font of the letters of ``text`` as they are drawn now, and their widths, when those
        ``missing`` from the font by themselves stand in a shape of ``sel`` with others: they are cut
        out of it. The word's other shapes of several letters are cut too, as the new font has none.
        None when others are missing too."""
        from ...fonts.own_shapes import make_face, split

        cut: dict[str, tuple[list, float]] = {}
        for i, g in enumerate(sel):
            if g.of == 1 or g.part or i + g.of > len(sel):
                continue
            parts = split(codec.outline(g.code) or [], codec.width(g.code), "".join(h.char for h in sel[i:i + g.of]))
            for h, part in zip(sel[i:i + g.of], parts or ()):
                if part[0]:
                    cut.setdefault(h.char, part)
        if not missing <= set(cut):
            return None
        near = {g.char: g.code for g in reversed(sel) if g.of == 1}
        letters = {}
        # (with the font's other letters, so that the word can be changed again)
        others = {g.char for o in m.ops if o.state.font == op.state.font for g in m.by_op.get(o.ordinal, ())}
        for ch in {*text, *others}:
            code = near.get(ch) if near.get(ch) is not None else codec.code_for(ch)
            contours = codec.outline(code) if code is not None else None
            if ch == " " and code is not None:
                letters[ch] = [], codec.width(code)
            elif contours:
                letters[ch] = contours, codec.width(code)
            elif ch in cut:
                letters[ch] = cut[ch]
        if any(ch not in letters and not ch.isspace() for ch in text):
            return None
        return (make_face(SUBSET_TAG.sub("", codec.base_font), letters),
                {ch: letters[ch][1] if ch in letters else 250.0 for ch in text})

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
        if xref not in self.contents(pno):
            self._extra.setdefault(pno, set()).add(xref)

    def keep_key(self, pno: int, xref: int, key: str) -> None:
        """Remember an object's key before an edit of page ``pno`` first changes
        it (an annotation's flags), which ``restore_page`` then puts back."""
        keys = self._keys.setdefault(pno, {})
        if (xref, key) not in keys:
            keys[(xref, key)] = self.doc.xref_get_key(xref, key)

    def restore_page(self, pno: int) -> None:
        """Put the page's content streams, the forms its edits changed and the
        keys they set back to what they were before any edit, without added text."""
        self.added.remove(pno)
        self.prepare(pno)
        for xref in [*self.doc[pno].get_contents(), *sorted(self._extra.get(pno, ()))]:
            if xref in self._original:
                self.doc.update_stream(xref, self._original[xref])
        for (xref, key), (t, v) in self._keys.get(pno, {}).items():
            self.doc.xref_set_key(xref, key, "null" if t == "null" else v)
        self.invalidate(pno)

    def contents(self, pno: int) -> list[int]:
        """The page's own content streams, without that of added text."""
        added = self.added.streams(pno)
        return [x for x in self.doc[pno].get_contents() if x not in added]

    def touched_pages(self) -> set[int]:
        out = set(self._extra) | set(self._keys) | set(self.added.pages())
        for pno in range(self.doc.page_count):
            if any(x in self._original for x in self.doc[pno].get_contents()):
                out.add(pno)
        return out

    def resolve(self, anchor: Anchor) -> Anchor | None:
        """Find the anchored text again (replay after other edits changed the operator)."""
        if anchor.end_op is not None:
            return None if self.page_model(anchor.page).problem else self._resolve_run(anchor)
        m = self.page_model(anchor.page)
        if m.problem or not m.ops:
            return None
        text = self.op_text(anchor.page, anchor.op)
        if anchor.op < len(m.ops) and text[anchor.start:anchor.end] == anchor.text:
            return anchor
        hits = [i for i in range(len(text)) if text.startswith(anchor.text, i)]  # none past the last operator
        if len(hits) == 1:
            return Anchor(anchor.page, anchor.op, hits[0], hits[0] + len(anchor.text), anchor.text)
        if not anchor.text:
            return None
        # An earlier edit that used a fallback font split its operator into
        # several (a text box: one for each line); when that edit is off, later
        # anchors shift by as many. The nearest place decides.
        for reach in (4, 16, 64):
            found = []
            for op in range(max(0, anchor.op - reach), min(len(m.ops), anchor.op + reach + 1)):
                if op == anchor.op:
                    continue
                t = self.op_text(anchor.page, op)
                found += [(op, i) for i in range(len(t)) if t.startswith(anchor.text, i)]
            if found:
                break
        if len(found) == 1:
            op, i = found[0]
            return Anchor(anchor.page, op, i, i + len(anchor.text), anchor.text)
        return None

    def replace(self, anchor: Anchor, new_text: str, layout: Layout = Layout.ALIGN_LEFT,
                allow_overflow: bool = False, dry_run: bool = False,
                preferred_font: str | None = None, style: TextStyle | None = None) -> EditOutcome:
        """Replace the glyphs at ``anchor`` with ``new_text`` in the same font.

        ``dry_run`` computes the outcome (status, widths, overflow) without
        changing the document. ``style`` sets the new text's size and box; a
        line break in ``new_text`` starts a new line.
        """
        with self.lock:
            before = after = ""
            if not self.page_model(anchor.page).problem and (found := self.resolve(anchor)) is not None:
                whole, before, after = self._whole_shapes(found)
            if not before and not after:
                act = self._replace_run if anchor.end_op is not None else self._replace_op
                return act(anchor, new_text, layout, allow_overflow, dry_run, preferred_font, style)
            # a part of a shape cannot be changed by itself: its other letters are written again
            if style is not None and not style.plain:
                return EditOutcome(EditStatus.UNSUPPORTED, PART_OF_SHAPE)
            act = self._replace_run if whole.end_op is not None else self._replace_op
            out = act(whole, before + new_text + after, layout, allow_overflow, dry_run, preferred_font, style)
            if out.anchor is not None:
                t = out.anchor.text
                t = t[len(before):len(t) - len(after)] if t.endswith(after) else t[len(before):]
                start = out.anchor.start + len(before)
                out.anchor = replace(out.anchor, start=start, end=start + len(t), text=t)
            return out

    def _replace_op(self, anchor: Anchor, new_text: str, layout: Layout, allow_overflow: bool, dry_run: bool,
                    preferred_font: str | None, style: TextStyle | None, model: PageModel | None = None,
                    squeeze: float = 0.0) -> EditOutcome:
        """``replace`` for text in one operator. ``model``: the page with the
        parts of the text joined (``_merge``). ``squeeze``: the share of the
        spacing between the letters that is given up."""
        style = style or TextStyle()
        # line breaks are not characters of the font: kept apart from the text
        paragraphs = new_text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        new_text = "".join(paragraphs)
        styled = not style.plain or len(paragraphs) > 1
        with self.lock:
            pno = anchor.page
            m = model or self.page_model(pno)
            if m.problem:
                return EditOutcome(EditStatus.UNSUPPORTED, m.problem)
            resolved = anchor if model else self.resolve(anchor)
            if resolved is None:
                return EditOutcome(EditStatus.CONFLICT, f"text {anchor.text!r} is no longer at its place")
            a = resolved
            op = m.ops[a.op]
            codec = self.codec_for(pno, op)
            st = op.state
            if st.size == 0:
                return EditOutcome(EditStatus.UNSUPPORTED, "font size is zero")
            sel = m.by_op[a.op][a.start:a.end]
            vertical = bool(sel and sel[0].wmode)
            turned = Frame.of(sel[0]) if sel else None
            frame = turned or Frame()

            new_codes, missing = [], []
            for ch, c in zip(new_text, self._codes_for(m, op, codec, sel, new_text)):
                if c is None:
                    missing.append(ch)
                else:
                    new_codes.append(c)
            fb_face = fb_widths = None
            substituted = False
            match = SizeMatch()
            # invisible text needs no letter shapes: it has them written by a font without any,
            # as the layers of ReGlyph and of OCR programs often are all through
            unseen = (bool(sel) and not any(g.painted for g in sel) and not vertical and not styled
                      and op.operator in ("Tj", "TJ"))
            own_face = None  # the word's own letters, when only the rest of a shape is missing
            if missing and not unseen and not vertical and not preferred_font and op.operator in ("Tj", "TJ"):
                own_face = self._own_face(m, op, codec, sel, set(missing), new_text)
            if own_face is not None:
                from ...fonts.embed import FallbackFonts

                fb_face, fb_widths = own_face
                self.fallback = self.fallback or FallbackFonts(self.doc, None)
            elif missing and not unseen:
                ps = SUBSET_TAG.sub("", codec.base_font)
                uniq = list(dict.fromkeys(missing))
                kind = "embedded font" if codec.program_kind else "font"
                why = f"the {kind} {ps} has no glyph for {''.join(uniq)}"
                if self.fallback is None or op.operator not in ("Tj", "TJ"):
                    return EditOutcome(EditStatus.MISSING_GLYPH, why, missing=uniq)
                own = self._own_glyphs(pno, st.font)
                fb_face, fb_widths, substituted, reason = self.fallback.choose(
                    ps, new_text, preferred_font, class_from_strokes(own.items()), own)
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
            chars = m.by_op[a.op]  # (``a`` is of whole shapes: ``replace``)
            s0 = self._shape_at(chars, a.start)
            s1 = self._shape_at(chars, a.end - 1) if a.end > a.start else s0
            first, last = g_pos[s0], g_pos[s1]
            old_codes = [items[i][1] for i in g_pos[s0:s1 + 1]] if a.end > a.start else []
            inner_kerns = sum(it[1] for it in items[first:last + 1] if it[0] == "k")

            sign = -1 if vertical else 1  # of spacing, and of TJ numbers (which move the pen back)
            # glyphs the PDF gives no width (unused in the original subset): their
            # real advance from the program, written into the font when applied
            fill = {c: codec.program_width(c) for c in set(new_codes) - {REST} if codec.width_is_missing(c)}

            def adv(code: int) -> float:  # TJ units (1/1000 of the font size, before Tz)
                # (in vertical writing positive spacing brings glyphs together)
                if code == REST:
                    return 0.0
                w = codec.vertical(code)[0] if vertical else fill.get(code) or codec.width(code)
                w += sign * st.char_spacing * 1000 / st.size
                if codec.is_word_space(code):
                    w += sign * st.word_spacing * 1000 / st.size
                return w

            def fb_adv(ch: str) -> float:
                if vertical:
                    return 1000.0 - st.char_spacing * 1000 / st.size
                # full-width characters keep their pitch; others narrow with their size
                k = 1.0 if is_full_width(ch) else match.scale
                return fb_widths[ch] * k + st.char_spacing * 1000 / st.size

            old_w = sum(adv(c) for c in old_codes) - sign * inner_kerns
            by_shape = iter(adv(c) for c in old_codes)
            old_advs = [0.0 if g.part else next(by_shape) for g in sel]  # of each character
            # what the numbers between the glyphs add after each character (``spacing``)
            op_gaps = self._gaps(chars, items, sign)
            old_gaps = op_gaps[a.start:a.end]
            old_advs = [w + g for w, g in zip(old_advs, [*old_gaps[:-1], 0.0])]
            new_gaps, slack = [0.0] * len(new_text), 0.0
            if any(op_gaps) and (fb_face or not missing):
                def between(glyphs, gaps):
                    return letter_gaps([g.char for g in glyphs], gaps, [g.part + 1 < g.of for g in glyphs])

                own = between(sel, old_gaps)
                common = tracking(own if len(own) > 1 else between(chars, op_gaps))
                joined = [False] * len(new_text) if fb_face else [c == REST for c in [*new_codes[1:], None]]
                new_gaps = respace([g.char for g in sel], old_gaps, new_text, joined, common,
                                   exact=not fb_face or own_face is not None)
                loose = [0 < g <= common + ALIKE for g in new_gaps]  # the letters' own spacing, not a blank
                slack = sum(g for g, on in zip(new_gaps, loose) if on and common)
                new_gaps = [g * (1 - squeeze) if on and common else g for g, on in zip(new_gaps, loose)]

            def new_advs() -> list[float]:
                advs = [fb_adv(ch) for ch in new_text] if fb_widths else [adv(c) for c in new_codes]
                return [w + g for w, g in zip(advs, new_gaps)]

            new_w = sum(new_advs())
            # pt per TJ unit, measured from the drawn glyphs (includes Tz and the CTM)
            boxes = [frame.rect(g.bbox) for g in sel]
            sx0, sx1 = min(b[0] for b in boxes), max(b[2] for b in boxes)
            unit_pt = (sx1 - sx0) / old_w if old_w > 1e-6 else st.size * st.h_scale / 1000
            if vertical:
                unit_pt = (boxes[0][2] - boxes[0][0]) / codec.vertical(old_codes[0])[0]
            if unseen:
                # it may not run into what follows: that would be found and copied in a wrong order
                after = m.by_op[a.op][a.end:a.end + 1]
                room = frame.rect(after[0].bbox)[0] - sx1 if after else self._free_space(m, a, sx0, sx1, frame)[1]
                room = old_w + max(0.0, room) / max(unit_pt, 1e-6)
                unseen = bool(missing) or new_w > max(old_w, room) + 1
            if unseen:
                extra = st.char_spacing * 1000 / st.size
                fb_widths = _unseen_widths(new_text, [(g.char, adv(g.code) / g.of) for g in chars], room, extra)
                new_gaps, slack = [0.0] * len(new_text), 0.0
                new_w = sum(new_advs())
            delta = new_w - old_w

            def write_styled() -> EditOutcome:
                if turned is None:
                    return EditOutcome(EditStatus.UNSUPPORTED, "text at a slant cannot be resized, wrapped or moved")
                out = self._replace_styled(
                    pno, m, op, a, codec, items, first, last, new_text, paragraphs, new_codes, new_advs(), new_gaps,
                    fill, frame, old_w, unit_pt, old_advs, style, layout, fb_face, fb_widths, match,
                    substituted, allow_overflow, dry_run)
                if own_face is not None:
                    out.fallback_font = ""  # not another font for whoever looks at it
                return out

            if styled or vertical:
                return write_styled()
            pre = post = 0.0
            gap = 0.0
            n_new = len(new_text) if fb_widths else sum(c != REST for c in new_codes)
            if layout == Layout.ALIGN_LEFT:
                post = delta
            elif layout == Layout.ALIGN_RIGHT:
                pre = delta
            elif layout == Layout.ALIGN_CENTER:
                pre = post = delta / 2
            elif layout == Layout.ALIGN_DECIMAL:
                def upto_dot(advs, text):
                    return sum(advs[:decimal_at(text)])
                pre = upto_dot(new_advs(), new_text) - upto_dot(old_advs, a.text)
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

            # Free space on the line, in pt (along the text).
            grow_left = pre * unit_pt
            grow_right = (delta - pre - gap * max(0, n_new - 1)) * unit_pt
            free_left, free_right = self._free_space(m, a, sx0, sx1, frame)
            over = max(0.0, grow_right - free_right, grow_left - free_left)
            line = (sx0, min(b[1] for b in boxes), sx1, max(b[3] for b in boxes))
            cell = self.cell_around(pno, line, frame) if dry_run or not allow_overflow else None
            # (what goes over a side of the cell is not helped by pushing the text beside it)
            past = max(_past(cell, line, (sx0 - grow_left, line[1], sx1 + grow_right, line[3])))
            if cell is not None:
                free_left, free_right = _cell_room(cell, line, free_left, free_right)
            room = _room(layout, free_left, free_right)
            need = max(over, past)
            if need > OVERFLOW_TOLERANCE_PT and slack > 0 and not squeeze:
                # letters set apart move together, as far as they must, before the text is said not to fit
                part = need / (slack * unit_pt)
                for part in sorted({min(1.0, part), min(1.0, 2 * part), 1.0}):  # (twice: grown to both sides)
                    if self._replace_op(anchor, new_text, layout, False, True, preferred_font, style, model,
                                        part).status == EditStatus.OK:
                        return self._replace_op(anchor, new_text, layout, allow_overflow, dry_run, preferred_font,
                                                style, model, part)
            if style.push and over > OVERFLOW_TOLERANCE_PT and turned is not None \
                    and op.operator in ("Tj", "TJ"):
                pushed = write_styled()
                if pushed.pushed_pt:
                    return pushed
            in_cell, over = past > max(over, OVERFLOW_TOLERANCE_PT), max(over, past)
            if over > OVERFLOW_TOLERANCE_PT and not allow_overflow:
                return EditOutcome(EditStatus.OVERFLOW,
                                   f"the new text goes {over:.1f} pt over the side of its table cell" if in_cell else
                                   f"the new text needs {over:.1f} pt more than the free space on the line",
                                   width_delta_pt=delta * unit_pt, overflow_pt=over, room_pt=room, in_cell=in_cell)

            kerns = [gap - g for g in new_gaps]  # the TJ number after each character but the last
            needs_kerns = max(abs(pre), abs(post), *(abs(k) for k in kerns[:-1])) > 1e-6
            fb_name = fb_face.postscript_name if fb_face and own_face is None else ""
            changed = frame.page((min(sx0, sx0 - grow_left), min(b[1] for b in boxes),
                                  max(sx1, sx1 + grow_right), max(b[3] for b in boxes)))
            new_anchor = Anchor(pno, a.op, a.start, a.start + len(new_text), new_text)
            if needs_kerns and op.operator in ("'", '"'):
                return EditOutcome(EditStatus.UNSUPPORTED,
                                   f"text shown with the {op.operator!r} operator can only be replaced by text "
                                   "of the same width")
            if dry_run:
                return EditOutcome(EditStatus.OK, width_delta_pt=delta * unit_pt, overflow_pt=over,
                                   anchor=new_anchor, rect_mu=changed, fallback_font=fb_name,
                                   substituted=substituted, room_pt=room, in_cell=in_cell)
            if fb_widths is not None:
                done = self._replace_with_fallback(pno, m, op, a, codec, items, first, last, new_text, fb_face,
                                                   fb_widths,
                                                   pre, post, kerns, delta * unit_pt, over, changed, match)
                done.substituted = substituted and done.status == EditStatus.OK
                done.fallback_font = done.fallback_font and fb_name
                return done

            if fill:
                self._fill_widths(codec, fill)
            as_array = needs_kerns or op.operator == "TJ"
            data = self.doc.xref_stream(m.stream_xrefs[op.stream_index]) or b""
            operand = self._build_operand(data, op, codec, items, first, last, new_codes, pre, post, kerns, as_array)
            self._write(pno, op, operand, "TJ" if as_array else op.operator)
            return EditOutcome(EditStatus.OK, width_delta_pt=delta * unit_pt, overflow_pt=over,
                               anchor=new_anchor, rect_mu=changed)

    def _replace_styled(self, pno, m: PageModel, op: TextOp, a: Anchor, codec: FontCodec, items, first: int,
                        last: int, text: str, paragraphs: list[str], codes: list[int], advs: list[float],
                        gaps: list[float], fill: dict[int, float], frame: Frame, old_w: float, unit_pt: float,
                        old_advs: list[float], style: TextStyle, layout: Layout, face, fb_widths, match: SizeMatch, substituted: bool,
                        allow_overflow: bool, dry_run: bool) -> EditOutcome:
        """The new text at another size, or in lines (see ``TextStyle``).
        Lengths are in the old text's TJ units unless their name says pt. ``gaps``: the
        spacing after each character, which its advance (``advs``) has in it."""
        st = op.state
        if op.operator not in ("Tj", "TJ"):
            return EditOutcome(EditStatus.UNSUPPORTED,
                               f"text shown with the {op.operator!r} operator cannot be resized or wrapped")
        if unit_pt <= 0 or not text:
            return EditOutcome(EditStatus.UNSUPPORTED, "there is no text to resize or wrap")
        sel = m.by_op[a.op][a.start:a.end]
        boxes = [frame.rect(g.bbox) for g in sel]
        if not frame.wmode and frame.base(sel[0]) < (boxes[0][1] + boxes[0][3]) / 2:
            return EditOutcome(EditStatus.UNSUPPORTED, "mirrored text cannot be resized or wrapped")
        # Width and height are meant as seen on the screen: for text running down,
        # the height is along the line.
        upright = (abs(frame.u[0]) > 0.5) == (self.doc[pno].rotation % 180 == 0)
        along, cross = (style.width, style.height) if upright else (style.height, style.width)
        em_pt = frame.em(sel[0])

        # ------------------------------------------------ the lines
        widths = [w * along for w in advs]
        box = style.box_width_pt / unit_pt if style.box_width_pt is not None else None
        lines: list[tuple[int, int]] = []
        k = 0
        for par in paragraphs:
            lines += [(k + i, k + j) for i, j in wrap(par, widths[k:k + len(par)], box)]
            k += len(par)
        for n in range(1, len(lines)):  # a shape is not cut at the end of a line
            while face is None and lines[n][0] < lines[n][1] and codes[lines[n][0]] == REST:
                lines[n - 1], lines[n] = (lines[n - 1][0], lines[n][0] + 1), (lines[n][0] + 1, lines[n][1])

        def inked(i: int, j: int) -> float:  # without the blanks at the end
            while j > i and text[j - 1].isspace():
                j -= 1
            return sum(widths[i:j]) - (gaps[j - 1] * along if j > i else 0.0)

        sizes = [inked(i, j) for i, j in lines]
        if len(lines) > 1 and layout == Layout.ALIGN_DECIMAL:
            layout = Layout.ALIGN_RIGHT
        if layout == Layout.ALIGN_RIGHT:
            starts = [old_w - w for w in sizes]
        elif layout == Layout.ALIGN_CENTER:
            starts = [(old_w - w) / 2 for w in sizes]
        elif layout == Layout.ALIGN_DECIMAL:
            def upto(s: str, ws: list[float]) -> float:
                return sum(ws[:decimal_at(s)])
            starts = [upto(a.text, old_advs) - upto(text, widths)]
        else:
            starts = [0.0] * len(lines)
        if box is not None and style.align is not None:
            # the layout says where the box is, ``align`` where the lines are in it
            left = {Layout.ALIGN_RIGHT: old_w - box, Layout.ALIGN_CENTER: (old_w - box) / 2}.get(layout, 0.0)
            part = {"align_right": 1.0, "align_center": 0.5}.get(style.align, 0.0)
            starts = [left + (box - w) * part for w in sizes]

        # ------------------------------------------------ is there room
        sx0, sx1 = min(b[0] for b in boxes), max(b[2] for b in boxes)
        base = frame.base(sel[0])
        near, far = frame.band
        lead_pt = self._leading(m, sel, frame) * cross
        ds, dt = self._along(pno, frame, style)
        starts = [x + ds / unit_pt for x in starts]
        rects = [(sx0 + x * unit_pt, base + dt + n * lead_pt + near * em_pt * cross,
                  sx0 + (x + w) * unit_pt, base + dt + n * lead_pt + far * em_pt * cross)
                 for n, (x, w) in enumerate(zip(starts, sizes))]
        free_left, free_right = self._free_space(m, a, sx0, sx1, frame)
        page = frame.rect(self._page_box(pno))
        grow_right, grow_left = rects[0][2] - sx1, sx0 - rects[0][0]
        after: _Push | None = None
        before: _Push | None = None
        if style.moved:  # whatever is at the new place counts, its own line too
            on_line = 0.0
        else:
            if style.push and grow_right - free_right > OVERFLOW_TOLERANCE_PT:
                after = self._push(pno, m, a, frame, sx1, grow_right)
            if style.push and grow_left - free_left > OVERFLOW_TOLERANCE_PT:
                before = self._push(pno, m, a, frame, sx0, grow_left, before=True)
            on_line = max(after.over if after else grow_right - free_right,
                          before.over if before else grow_left - free_left)
        pushes = [p for p in (after, before) if p]
        over_x = max(0.0, on_line, *(max(r[2] - page[2], page[0] - r[0]) for r in rects))
        over_y = max(0.0, rects[-1][3] - page[3], page[1] - rects[0][1],
                     self._overlap_y(m, sel, rects, (sx0, base + near * em_pt, sx1, base + far * em_pt), frame,
                                     style.moved))
        over, axis = (over_y, "y") if over_y > over_x else (over_x, "x")
        in_cell = False
        if dry_run or not allow_overflow:
            old = (sx0, base + near * em_pt, sx1, base + far * em_pt)
            # (moved text is held by the cell it was put in)
            put = (old[0] + ds, old[1] + dt, old[2] + ds, old[3] + dt)
            cell = self.cell_around(pno, put, frame)
            new = (min(*(r[0] for r in rects), before.end if before else rects[0][0]), rects[0][1],
                   max(*(r[2] for r in rects), after.end if after else rects[0][2]), rects[-1][3])
            past_x, past_y = _past(cell, put, new)
            if max(past_x, past_y) > max(over, OVERFLOW_TOLERANCE_PT):
                over, axis, in_cell = max(past_x, past_y), "y" if past_y > past_x else "x", True
            if cell is not None:
                free_left, free_right = _cell_room(cell, old, free_left, free_right)
        delta_pt = (max(sizes) - old_w) * unit_pt
        # with descenders, and a fallback font's lower and higher glyphs
        high, low = ((0.6, 0.6) if frame.wmode else (1.2, 0.35))
        changed = frame.page((min(sx0, *(r[0] for r in rects), before.end if before else sx0) - 0.1 * em_pt,
                              min(min(b[1] for b in boxes), base + dt - high * em_pt * cross),
                              max(sx1, *(r[2] for r in rects), after.end if after else sx1) + 0.1 * em_pt,
                              max(max(b[3] for b in boxes),
                                  base + dt + (len(lines) - 1) * lead_pt + low * em_pt * cross)))
        before_codes = [int(v) for kd, v, mi in items[:first] if mi == items[first][2] and kd == "g"]
        split = 1 if before_codes or items[first][2] > 0 else 0
        i0, j0 = lines[0]
        out = EditOutcome(EditStatus.OK, width_delta_pt=delta_pt, overflow_pt=over, overflow_axis=axis,
                          anchor=Anchor(pno, a.op + split, 0, j0 - i0, text[i0:j0]), rect_mu=changed,
                          fallback_font=face.postscript_name if face else "", substituted=substituted,
                          room_pt=_room(layout, free_left, free_right), lines=len(lines),
                          pushed_pt=pushes[0].by if pushes else 0.0, in_cell=in_cell)
        if over > OVERFLOW_TOLERANCE_PT and not allow_overflow:
            out.status = EditStatus.OVERFLOW
            out.anchor = out.rect_mu = None
            out.detail = (f"the new text goes {over:.1f} pt over the side of its table cell" if in_cell
                          else f"the new text needs {over:.1f} pt more than the free space on the line" if axis == "x"
                          else f"the new text reaches {over:.1f} pt into the text beside it")
            return out
        if dry_run:
            return out

        # ------------------------------------------------ write it
        from ...fonts.embed import FallbackError, FallbackFonts

        font, sideways, page_ = st.font, "", self.doc[pno]
        column_shifts = frame.wmode and (len(lines) > 1 or abs(dt) > 1e-6)
        if column_shifts:
            # a font already used for horizontal text, or one added for the purpose
            sideways = next((m.ops[g.op].state.font for g in m.glyphs if not g.wmode
                             and m.ops[g.op].stream_index == op.stream_index), "")
            if not sideways:
                self.fallback = self.fallback or FallbackFonts(self.doc, None)
                try:
                    sideways = self.fallback.horizontal(page_)
                except FallbackError as e:
                    return EditOutcome(EditStatus.UNSUPPORTED, str(e))
        if face is not None:
            try:
                fb = self.fallback.prepare(page_, face, text, bool(frame.wmode))
            except FallbackError as e:
                return EditOutcome(EditStatus.MISSING_GLYPH, str(e), missing=list(dict.fromkeys(text)))
            font = fb.resources[page_.xref]
            out.fallback_font = fb.face.postscript_name
        elif fill:
            self._fill_widths(codec, fill)
        own_at = (op.stream_index, op.operand_span[0])
        # from the end of the stream, so that the places of the others stay right
        shifts = sorted(((other, p.by) for p in pushes for other in p.ops), reverse=True,
                        key=lambda v: (v[0].stream_index, v[0].operand_span[0]))
        for other, by in shifts:
            if (other.stream_index, other.operand_span[0]) > own_at:
                self._shift_op(pno, m, other, frame, by)
        scale = match.scale if face is not None else 1.0
        like = op.members[items[first][2]]

        def show(i: int, j: int) -> bytes:
            """Glyphs ``i`` to ``j`` as one string operand."""
            if face is not None:
                return b"<" + b"".join(fb.codes[c].to_bytes(2, "big").hex().encode() for c in text[i:j]) + b">"
            return encode_string_token(like, codec.encode([c for c in codes[i:j] if c != REST]))

        def kern(d: float) -> bytes:
            """Move the pen by ``d``: in the new size's units, TJ numbers move back."""
            return _fmt_kern((d if frame.wmode else -d) / (scale * along))

        xref = m.stream_xrefs[op.stream_index]
        self._save_original(xref)
        data = self.doc.xref_stream(xref) or b""
        head, tail = self._around(data, op, codec, items, first, last)
        if head and before and before.rest:
            k = before.by / unit_pt * (1 if frame.wmode else -1)
            head = [_fmt_kern(k), *head, _fmt_kern(-k)]
        parts: list[bytes] = [b"[" + b" ".join(head) + b"] TJ"] if head else []
        restore_fill = b""
        if style.color is not None:  # the new text in its own colour; what follows in the one it had
            restore_fill = self._fill_before(m, op)
            if restore_fill is None:
                return EditOutcome(EditStatus.UNSUPPORTED, "the colour of this text cannot be told, so it "
                                                           "cannot be given another")
            parts.append(b" ".join(_fmt_kern(v) for v in style.color) + b" rg")
        # Tf sizes both directions and Tz the horizontal one of the font, which is
        # along the line except in vertical writing
        tf, tz = (along, cross / along) if frame.wmode else (cross, along / cross)
        use_font = [b"/" + font.encode("latin-1") + b" " + _fmt_kern(st.size * scale * tf) + b" Tf",
                    _fmt_kern(st.h_scale * 100 * tz) + b" Tz"]
        parts += use_font
        # spacing is not scaled by the font size, only by Tz
        if st.char_spacing:
            parts.append(_fmt_kern(st.char_spacing * tf) + b" Tc")
        if st.word_spacing:
            parts.append(_fmt_kern(st.word_spacing * tf) + b" Tw")
        shift = match.shift * st.size * cross / 1000 if face is not None and not frame.wmode else 0.0

        def column(d: float) -> list[bytes]:
            """Move the pen ``d`` columns on (to the left) with the horizontal font."""
            return [b"/" + sideways.encode("latin-1") + b" " + _fmt_kern(st.size) + b" Tf 100 Tz",
                    b"[" + _fmt_kern(d * lead_pt / em_pt * st.h_scale * 1000) + b"] TJ"]

        lead = lead_pt / em_pt * st.size  # text space
        drop = dt / em_pt * st.size
        tail_by = after.by / unit_pt if after and after.rest else 0.0
        pen = 0.0
        for n, ((i, j), x) in enumerate(zip(lines, starts)):
            if not frame.wmode:
                parts.append(_fmt_kern(st.rise + shift - drop - n * lead) + b" Ts")
            elif n or column_shifts and abs(dt) > 1e-6:
                parts += column(1 if n else dt / lead_pt) + use_font
            arr = [kern(x - pen)] if abs(x - pen) > 1e-6 else []
            pen = x
            run = i  # start of the glyphs not written yet
            for c in range(i, j):
                # a resized full-width glyph is centred in its original advance
                pad = 0.0
                if face is not None and (frame.wmode or is_full_width(text[c])):
                    pad = (1000.0 if frame.wmode else fb_widths[text[c]]) * (1 - scale) / 2 * along
                if pad:
                    arr += [show(run, c)] if c > run else []
                    arr += [kern(pad), show(c, c + 1), kern(pad)]
                    run = c + 1
                pen += widths[c]
                if gaps[c] and c == j - 1:  # (the pen goes to the next line, or to what follows, from here)
                    pen -= gaps[c] * along
                elif gaps[c]:
                    arr += [show(run, c + 1)] if c + 1 > run else []
                    arr.append(kern(gaps[c] * along))
                    run = c + 1
            if j > run:
                arr.append(show(run, j))
            if n == len(lines) - 1 and abs(old_w + tail_by - pen) > 1e-6:
                arr.append(kern(old_w + tail_by - pen))
            if arr:
                parts.append(b"[" + b" ".join(arr) + b"] TJ")
        if column_shifts:
            parts += column(1 - len(lines) - dt / lead_pt)
        if restore_fill:
            parts.append(restore_fill)
        parts.append(b"/" + st.font.encode("latin-1") + b" " + _fmt_kern(st.size) + b" Tf")
        parts.append(_fmt_kern(st.h_scale * 100) + b" Tz")
        if not frame.wmode:
            parts.append(_fmt_kern(st.rise) + b" Ts")
        if st.char_spacing:
            parts.append(_fmt_kern(st.char_spacing) + b" Tc")
        if st.word_spacing:
            parts.append(_fmt_kern(st.word_spacing) + b" Tw")
        if tail:
            # what comes after this operator starts where it did
            back = [_fmt_kern(-tail_by if frame.wmode else tail_by)] if tail_by else []
            parts.append(b"[" + b" ".join(tail + back) + b"] TJ")
        self.doc.update_stream(xref, data[:op.operand_span[0]] + b" ".join(parts) + data[op.operator_span[1]:])
        for other, by in shifts:
            if (other.stream_index, other.operand_span[0]) < own_at:
                self._shift_op(pno, m, other, frame, by)
        self.invalidate(pno)
        return out

    def _fill_before(self, m: PageModel, op: TextOp) -> bytes | None:
        """The operators that set the fill colour in force where ``op`` is drawn (its
        colour space and colour, as written), from the page's content before it; the
        default black when nothing set one. None when it cannot be told (a colour set
        in a way this does not follow)."""
        from .content_stream import tokenize

        data = b"\n".join(self.doc.xref_stream(x) or b"" for x in m.stream_xrefs[:op.stream_index])
        own = self.doc.xref_stream(m.stream_xrefs[op.stream_index]) or b""
        data = data + b"\n" + own[:op.operand_span[0]] if data else own[:op.operand_span[0]]
        space, colour = b"", b"0 g"
        stack: list[tuple[bytes, bytes]] = []
        operands: list = []
        try:
            for t in tokenize(data):
                if t.kind != "op":
                    operands.append(t)
                    continue
                o = t.value
                if o == b"q":
                    stack.append((space, colour))
                elif o == b"Q":
                    if stack:
                        space, colour = stack.pop()
                elif o == b"cs":
                    space, colour = data[operands[0].start:t.end] if operands else b"", b""
                elif o in (b"sc", b"scn"):
                    colour = data[operands[0].start:t.end] if operands else b""
                elif o in (b"g", b"rg", b"k"):
                    space, colour = b"", data[operands[0].start:t.end] if operands else o
                operands = []
        except (ValueError, IndexError):
            return None
        out = b" ".join(v for v in (space, colour) if v)
        return out or None

    def _along(self, pno: int, frame: Frame, style: TextStyle) -> tuple[float, float]:
        """The move of ``style`` (right and down on the screen) in ``frame``."""
        if not style.moved:
            return 0.0, 0.0
        turn = self.doc[pno].derotation_matrix
        x = style.dx_pt * turn.a + style.dy_pt * turn.c
        y = style.dx_pt * turn.b + style.dy_pt * turn.d
        (a, b) = frame.u
        return x * a + y * b, -x * b + y * a

    def _push(self, pno: int, m: PageModel, a: Anchor, frame: Frame, edge: float, by: float,
              before: bool = False) -> _Push | None:
        """Move what follows the selection on its line by ``by`` (pt), or with
        ``before`` what it follows, the other way. Only text that goes on from
        it, less than an em apart: the next column of a table stays. ``edge``:
        the selection's end (or start). None when nothing is that close, or it
        cannot be moved by itself."""
        sel = m.by_op[a.op][a.start:a.end]
        base, em = frame.base(sel[0]), frame.em(sel[0])
        near, far = base + frame.band[0] * em, base + frame.band[1] * em
        own = range(a.start, len(m.by_op[a.op])) if before else range(a.end)
        stays = {(a.op, i) for i in own}

        def away(b) -> tuple[float, float]:
            """Where a box starts and ends, counted away from the selection."""
            return (-b[2], -b[0]) if before else (b[0], b[2])

        edge = -edge if before else edge
        line, blocks = [], []
        for g in m.glyphs:
            if (g.op, g.index) in stays or g.char.isspace():
                continue
            b = frame.rect(g.bbox)
            s0, s1 = away(b)
            if frame.same(g) and abs(frame.base(g) - base) <= 0.3 * em:
                if s0 >= edge - 0.1:
                    line.append((s0, s1, g))
            elif s0 >= edge - 0.1 and b[1] < far and b[3] > near:
                blocks.append(s0)
        line.sort(key=lambda v: (v[0], v[1]))
        ops, last = set(), edge
        for s0, s1, g in line:
            if s0 - last >= em and g.op not in ops:
                break
            ops.add(g.op)
            last = max(last, s1)
        if not ops:
            return None
        # blanks drawn on their own between these go along, or copied text would have
        # them in the wrong place
        for k, glyphs in m.by_op.items():
            if k not in ops and k != a.op and glyphs and m.ops[k].operator in ("Tj", "TJ") and all(
                    g.char.isspace() and frame.same(g) and abs(frame.base(g) - base) <= 0.3 * em
                    and edge - 0.1 <= away(frame.rect(g.bbox))[0] < last for g in glyphs):
                ops.add(k)
        for k in ops - {a.op}:  # an operator moves whole
            if m.ops[k].operator not in ("Tj", "TJ"):
                return None
            for g in m.by_op[k]:
                if not g.char.isspace() and (not frame.same(g) or abs(frame.base(g) - base) > 0.3 * em
                                             or away(frame.rect(g.bbox))[0] < edge - 0.1):
                    return None
        stop = min([s0 for s0, _, g in line if g.op not in ops] + blocks
                   + [away(frame.rect(self._page_box(pno)))[1]])
        others = sorted((m.ops[k] for k in ops - {a.op}), key=lambda o: (o.stream_index, o.operand_span[0]),
                        reverse=True)
        end = last + by
        return _Push(-by if before else by, -end if before else end, max(0.0, end - stop), a.op in ops, others)

    def _shift_op(self, pno: int, m: PageModel, op: TextOp, frame: Frame, by: float) -> None:
        """Draw one operator's text ``by`` pt further along; the pen ends where it did."""
        g = m.by_op[op.ordinal][0]
        if frame.wmode:
            r = frame.rect(g.bbox)
            k = by * self.codec_for(pno, op).vertical(g.code)[0] / (r[2] - r[0])
        else:
            k = -by * 1000 / next(s[2] for v, s in zip(m.glyphs, m.span_of) if v is g)
        xref = m.stream_xrefs[op.stream_index]
        self._save_original(xref)
        data = self.doc.xref_stream(xref) or b""
        parts = [_fmt_kern(k), *(data[t.start:t.end] for t in op.members), _fmt_kern(-k)]
        self.doc.update_stream(xref, data[:op.operand_span[0]] + b"[" + b" ".join(parts) + b"] TJ"
                               + data[op.operator_span[1]:])

    def _around(self, data: bytes, op: TextOp, codec: FontCodec, items, first: int,
                last: int) -> tuple[list[bytes], list[bytes]]:
        """The TJ members before and after the selection; the strings it starts
        and ends in are split, the others keep their bytes."""
        members = op.members
        start_m, end_m = items[first][2], items[last][2]
        before = [int(v) for k, v, mi in items[:first] if mi == start_m and k == "g"]
        after = [int(v) for k, v, mi in items[last + 1:] if mi == end_m and k == "g"]

        def raw(tok) -> bytes:
            return data[tok.start:tok.end]

        def string(codes, like) -> list[bytes]:
            return [encode_string_token(like, codec.encode(codes))] if codes else []

        return ([raw(members[mi]) for mi in range(start_m)] + string(before, members[start_m]),
                string(after, members[end_m]) + [raw(members[mi]) for mi in range(end_m + 1, len(members))])

    def _page_box(self, pno: int) -> pymupdf.Rect:
        """The page in the coordinates of its glyphs, which /Rotate does not turn."""
        page = self.doc[pno]
        return page.rect * page.derotation_matrix

    def _leading(self, m: PageModel, sel: list[GlyphInfo], frame: Frame) -> float:
        """The distance between lines (pt) of the text around the selection:
        to the nearest line of the same size below or above it, or a usual one."""
        em_pt, y = frame.em(sel[0]), frame.base(sel[0])
        boxes = [frame.rect(g.bbox) for g in sel]
        x0, x1 = min(b[0] for b in boxes), max(b[2] for b in boxes)
        near = {1: [], -1: []}
        for g in m.glyphs:
            if g.char.isspace() or not frame.same(g):
                continue
            d, b = frame.base(g) - y, frame.rect(g.bbox)
            # (columns of vertical text stand further apart than lines)
            if (1.0 * em_pt <= abs(d) <= (2.5 if frame.wmode else 2.0) * em_pt
                    and abs(frame.em(g) - em_pt) < 0.05 * em_pt and b[0] < x1 and b[2] > x0):
                near[1 if d > 0 else -1].append(abs(d))
        return min(near[1] or near[-1] or [(1.5 if frame.wmode else 1.3) * em_pt])

    def _overlap_y(self, m: PageModel, sel: list[GlyphInfo], rects, old, frame: Frame,
                   moved: bool = False) -> float:
        """How far the new lines (``rects``) reach into text of other lines, beyond
        what the old text (``old``) did already. ``moved``: the first line is not
        on the old one either."""
        ids = {(g.op, g.index) for g in sel}
        base = frame.base(sel[0])
        worst = 0.0

        def common(r, top: float, bottom: float, b) -> float:
            if b[0] > r[2] - 0.1 or b[2] < r[0] + 0.1:
                return 0.0
            return max(0.0, min(r[3], bottom) - max(r[1], top))

        for g in m.glyphs:
            if (g.op, g.index) in ids or g.char.isspace() or not g.painted:
                continue
            b = frame.rect(g.bbox)
            if frame.same(g):
                y, size = frame.base(g), frame.em(g)
                top, bottom = (y - 0.45 * size, y + 0.45 * size) if frame.wmode else (y - 0.75 * size, y + 0.1 * size)
                # the neighbours on the old line are what the free space is measured to
                later = rects[1:] if abs(y - base) <= 0.3 * size and not moved else rects
            else:  # text running another way: its whole box is in the way
                top, bottom, later = b[1], b[3], rects[1:] if b[1] < old[3] and b[3] > old[1] and not moved else rects
            worst = max([worst] + [common(r, top, bottom, b) - common(old, top, bottom, b) for r in later])
        # boxes of tight lines touch without their ink doing so
        return worst if worst > 0.12 * (old[3] - old[1]) else 0.0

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

    def _free_space(self, m: PageModel, a: Anchor, sx0: float, sx1: float, frame: Frame) -> tuple[float, float]:
        """Distance from the selection to the nearest other glyph on the same line, each side."""
        sel = m.by_op[a.op][a.start:a.end]
        oy = sum(frame.base(g) for g in sel) / len(sel)
        h = max(frame.em(g) for g in sel)
        near, far = oy + frame.band[0] * h, oy + frame.band[1] * h
        ids = {(g.op, g.index) for g in sel}
        left, right = float("inf"), float("inf")
        for g in [*m.glyphs, *(x[0] for x in m.locked if x[0].op >= 0)]:
            if (g.op, g.index) in ids or g.char.isspace():
                continue
            b = frame.rect(g.bbox)
            if frame.same(g):
                if abs(frame.base(g) - oy) > 0.3 * h:
                    continue
            elif not (b[1] < far and b[3] > near):  # running another way, and not across this line
                continue
            if b[0] >= sx1 - 0.1:
                right = min(right, b[0] - sx1)
            elif b[2] <= sx0 + 0.1:
                left = min(left, sx0 - b[2])
        page = frame.rect(self._page_box(a.page))
        right = min(right, page[2] - sx1)
        left = min(left, sx0 - page[0])
        return max(0.0, left), max(0.0, right)

    def _build_operand(self, data: bytes, op: TextOp, codec: FontCodec, items, first: int, last: int,
                       new_codes: list[int], pre: float, post: float, kerns: list[float], as_array: bool) -> bytes:
        """New operand bytes. Members wholly before or after the selection keep
        their exact bytes; the strings where the selection starts and ends are
        split; ``kerns`` are the numbers after each new code but the last."""
        members = op.members
        start_m, end_m = items[first][2], items[last][2]
        before = [int(v) for k, v, mi in items[:first] if mi == start_m and k == "g"]
        after = [int(v) for k, v, mi in items[last + 1:] if mi == end_m and k == "g"]
        if not as_array:  # same width in a Tj: keep one string operand
            return encode_string_token(members[start_m], codec.encode(
                before + [c for c in new_codes if c != REST] + after))

        def raw(tok) -> bytes:
            return data[tok.start:tok.end]

        def string(codes: list[int], like) -> list[bytes]:
            return [encode_string_token(like, codec.encode(codes))] if codes else []

        out: list[bytes] = [raw(members[mi]) for mi in range(start_m)]
        out += string(before, members[start_m])
        if abs(pre) > 1e-6:
            out.append(_fmt_num(pre))
        run: list[int] = []  # codes with no number between them
        for i, c in enumerate(new_codes):
            if c != REST:
                run.append(c)
            shape_ends = i + 1 < len(new_codes) and new_codes[i + 1] != REST
            if shape_ends and abs(kerns[i]) > 1e-6:
                out += [*string(run, members[start_m]), _fmt_num(kerns[i])]
                run = []
        out += string(run, members[start_m])
        if abs(post) > 1e-6:
            out.append(_fmt_num(post))
        out += string(after, members[end_m])
        out += [raw(members[mi]) for mi in range(end_m + 1, len(members))]
        return b"[" + b" ".join(out) + b"]"

    def _replace_with_fallback(self, pno, m, op, a, codec, items, first, last, new_text, face, widths, pre, post,
                               kerns, delta_pt, over, changed, match: SizeMatch) -> EditOutcome:
        """Split the operator: text before | switch to the fallback font, new text | switch back | text after.
        Consecutive show operators continue from the same text position, so nothing moves."""
        from ...fonts.embed import FallbackError

        page = self.doc[pno]
        if face is None:  # invisible text
            res, fb_codes = self.layer_font.prepare(page, widths)
            for key in [k for k in self._codecs if k[0] == self.layer_font.xrefs["font"]]:
                del self._codecs[key]  # read before the font had these characters
        else:
            try:
                fb = self.fallback.prepare(page, face, new_text)
            except FallbackError as e:
                return EditOutcome(EditStatus.MISSING_GLYPH, str(e), missing=list(dict.fromkeys(new_text)))
            res, fb_codes = fb.resources[page.xref], fb.codes
        xref = m.stream_xrefs[op.stream_index]
        self._save_original(xref)
        data = self.doc.xref_stream(xref) or b""
        before_items, after_items = self._around(data, op, codec, items, first, last)
        size = _fmt_num(op.state.size)
        fb_size = _fmt_num(op.state.size * match.scale)
        # TJ numbers are thousandths of the current size: rescale them to the substitute's
        pre, post, kerns = pre / match.scale, post / match.scale, [k / match.scale for k in kerns]
        new_items: list[bytes] = []
        codes = [fb_codes[ch] for ch in new_text]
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
            pending = -pad + (kerns[i] if i < len(codes) - 1 else 0.0)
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
                           fallback_font=face.postscript_name if face else "")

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
