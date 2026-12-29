"""Send a drawing behind the text it covers (Word's "send behind text").

A PDF draws in the order of its content stream: what comes later covers what
came earlier. Text covered by an image, an opaque filled shape or a thick line
drawn after it is still there (it can be selected and extracted) but cannot be
seen. Moving that drawing to just before the text it covers shows the text
again and leaves everything else as it was.

Annotations (comments, stamps, text boxes, shapes drawn on a page) are drawn
after the whole page, so nothing in the page can be moved above them. One that
hides text is sent behind it by drawing its appearance into the page just
before that text and setting the annotation's Hidden flag: the annotation stays
in the file (its comment, author and so on), but it is now part of the page.

``find_covers`` lists, for one page, every drawing that hides text drawn
before it, and whether it can be moved: an "image", a "shape" (a filled path),
a "line" (a stroked path) or an "annotation". ``send_behind`` moves one of
them, named by the ``target`` that ``find_covers`` gave it.

What hides text. A character is hidden when at least ``COVERED_SHARE`` of its
box lies under what the drawing paints: an image's box, a filled path's inside
(by its fill rule), a stroked path's band (its width, line ends and joins), all
within the drawing's clips. A drawing that lets what is below show through is
not counted: a fill or stroke opacity under ``OPAQUE``, or an ExtGState that
sets another blend mode, a soft mask or an alpha under ``OPAQUE``; dashed lines
neither. A character drawn again later at the same place is not hidden.

How a move is made. The page is walked with its Form XObjects, so drawings
and text inside forms are found too, and matched with MuPDF's own drawing log
(``Page.get_bboxlog``), text trace and paths. The move happens in the one
stream that both the covered text and the drawing come from: the page's
content, or a form both sit in. On the drawing's side the thing moved is the
image or path, or the form (in that stream) that draws it; on the text's side
it goes before the text object, or before the form that draws the text.

What moves is a unit: the outermost ``q ... Q`` / ``BDC ... EMC`` around the
drawing that holds nothing else that paints, so its tag (MCID), clip, colour
and ExtGState go with it; failing that the bare ``Do``, inline image, or path
with its painting operator. A shape's outline drawn as a path of its own in
the same ``q ... Q`` moves with it. The unit is blanked where it was (spaces,
same length) and a copy is inserted with a ``cm`` that gives it exactly the
transformation it had, plus the clip rectangles, ExtGStates, colours, line
style, text state and optional-content (/OC) marking it was drawn under that
the new place lacks; what the new place has set and the old did not is set
back to its default. A clip in force at the new place only is accepted when it
is a rectangle that does not cut into what the drawing paints, an ExtGState
when the drawing's transparency stays the same. Anything this cannot reproduce
is refused with a reason; nothing is guessed.

Annotations are looked at in a scratch copy of the page: every annotation is
hidden there and each one that overlaps text is drawn into the page after its
content, as ``/Artifact BMC q <matrix> cm /Name Do Q EMC`` (the content wrapped
in ``q ... Q`` so that each starts from the initial graphics state, as
annotations do); the copy is then looked at like any page, and what each
annotation's appearance hides gives one cover. Moving it inserts that
``/Artifact`` unit before the text in the real page, adds its appearance to the
page's XObject resources and sets the annotation's Hidden flag. Redaction
marks, annotations that hold a file or play media, locked ones, ones that keep
their size or angle when the page is zoomed or turned, and ones shown only
with some layers (/OC) are listed with a reason and not moved.

The page's content streams are written back joined into the first one (the
others emptied); a form is written back in place. ``keep`` is called with each
stream's xref before it is first written, and ``keep_key`` with an object's
xref and key (an annotation's flags) before they are first changed, so the
caller can restore them. An XObject name added to the page's resources is left
there when the move is undone; it draws nothing.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field

import pymupdf

from .content_stream import tokenize
from .page_space import to_mupdf

_I = pymupdf.Matrix(1, 0, 0, 1, 0, 0)
FILLS = {b"f", b"F", b"f*", b"B", b"B*", b"b", b"b*"}
STROKES = {b"S", b"s", b"B", b"B*", b"b", b"b*"}
PAINT = FILLS | STROKES
SHOW = {b"Tj", b"TJ", b"'", b'"'}
PATH_OPS = {b"m", b"l", b"c", b"v", b"y", b"h", b"re"}
DEVICE_FILL, DEVICE_STROKE = {b"rg", b"g", b"k"}, {b"RG", b"G", b"K"}
LINE = {b"w", b"J", b"j", b"M", b"d", b"ri", b"i"}
TEXT_STATE = {b"Tc", b"Tw", b"Tz", b"TL", b"Tf", b"Tr", b"Ts"}
# What a parameter the new place has set, and the old place had not, is set back to.
DEFAULTS = {b"w": b"1 w", b"J": b"0 J", b"j": b"0 j", b"M": b"10 M", b"d": b"[] 0 d",
            b"ri": b"/RelativeColorimetric ri", b"i": b"0 i", b"Tc": b"0 Tc", b"Tw": b"0 Tw",
            b"Tz": b"100 Tz", b"TL": b"0 TL", b"Tr": b"0 Tr", b"Ts": b"0 Ts"}
# Operators a unit may hold besides its one drawing: nothing else that paints.
HARMLESS = ({b"q", b"Q", b"cm", b"gs", b"W", b"W*", b"n", b"BDC", b"BMC", b"EMC", b"BX", b"EX", b"MP", b"DP",
             b"BI", b"ID", b"EI", b"Do", b"cs", b"sc", b"scn", b"CS", b"SC", b"SCN"}
            | PATH_OPS | PAINT | DEVICE_FILL | DEVICE_STROKE | LINE | TEXT_STATE)
PAGE = "page"
ANNOT = "annot"
MAX_FORM_DEPTH = 12
IMAGE_KINDS = ("image", "imagemask", "inline")
IMAGE_LOG = ("fill-image", "fill-imgmask")
PATH_LOG = ("fill-path", "stroke-path")
COVERED_SHARE = 0.6  # share of a character's box a drawing must hide
OPAQUE = 0.99  # opacity from which a drawing hides what is under it
BBOX_TOLERANCE = 0.05  # pt, when a target's box is compared on replay
PATH_TOLERANCE = 1.0  # pt, when a path is matched with MuPDF's
NORMAL_BLEND = ("/Normal", "/Compatible")
DEFAULT_EXT = (True, True, 1.0, 1.0)  # blend mode Normal, no soft mask, fill alpha, stroke alpha
F_HIDDEN, F_NOZOOM, F_NOROTATE, F_NOVIEW, F_LOCKED = 2, 8, 16, 32, 128
# Annotations that cannot become part of the page, and why.
ANNOT_REFUSED = {"Redact": "it is a redaction mark that has not been applied",
                 "FileAttachment": "it holds an attached file", "Sound": "it plays a sound",
                 "Movie": "it plays a movie", "Screen": "it plays media", "3D": "it shows a 3D model",
                 "RichMedia": "it plays media"}
_NOT_ANNOTS = (pymupdf.PDF_ANNOT_LINK, pymupdf.PDF_ANNOT_WIDGET, pymupdf.PDF_ANNOT_POPUP)


@dataclass
class GState:
    """The parts of the graphics state a moved drawing must keep."""
    ctm: pymupdf.Matrix = field(default_factory=lambda: pymupdf.Matrix(_I))
    clips: tuple = ()  # each ("rect" | "complex", points in user space)
    gs: tuple = ()  # ExtGState names set, in order
    fill: tuple = (b"",)  # operators setting the fill colour (space, then colour)
    stroke: tuple = (b"",)
    line: tuple = ()  # (operator, bytes): the last setting of each line parameter
    text: tuple = ()  # (operator, bytes): the last setting of each text state parameter
    ext: tuple = DEFAULT_EXT  # what the ExtGStates set: see DEFAULT_EXT

    def see_fill(self) -> bool:
        """A fill or image drawn now lets what is below show through."""
        bm, sm, ca, _ = self.ext
        return not bm or not sm or ca < OPAQUE

    def see_stroke(self) -> bool:
        bm, sm, _, ca = self.ext
        return not bm or not sm or ca < OPAQUE


def _snap(st: GState) -> GState:
    return GState(pymupdf.Matrix(st.ctm), st.clips, st.gs, st.fill, st.stroke, st.line, st.text, st.ext)


@dataclass(frozen=True)
class _Mark:
    tag: bytes
    props: bytes
    offset: int
    st: GState
    outer: tuple
    in_text: bool


@dataclass
class _Place:
    offset: int
    st: GState
    marked: tuple


@dataclass
class _Draw:
    """An image, a painted path or a form, drawn from one stream."""
    kind: str  # "image" | "imagemask" | "inline" | "path" | "form" | "unknown"
    name: str  # XObject name, or the painting operator of a path
    xref: int
    stream: object  # PAGE or a form's xref
    chain: tuple  # indices of the form draws leading to this stream
    own: tuple[int, int]  # the drawing's own bytes
    unit: tuple[int, int]  # what moves
    at: _Place  # state where the unit starts
    in_text: bool
    draw_st: GState  # state at the drawing itself
    wrapped: bool = False
    sets_clip: bool = False  # a path painted after W: it is also a clip
    groups: list = field(default_factory=list)  # (start, end, place, members): q/Q holding only paths
    pts: list = field(default_factory=list)  # a path's points, user space
    steps: list = field(default_factory=list)  # (operator, its points) of a path, user space
    mu_any: pymupdf.Rect | None = None  # a path's points' box, MuPDF page space
    mu_rect: pymupdf.Rect | None = None  # what a path paints (fill and stroke), as MuPDF logged it
    mu_ink: pymupdf.Rect | None = None  # the same, kept when mu_rect is widened for a group


@dataclass
class _Show:
    bt: _Place
    origin: pymupdf.Point
    axis: pymupdf.Point
    chain: tuple


@dataclass
class _Container:
    kind: str
    place: _Place
    draws: list = field(default_factory=list)
    pure: bool = True


@dataclass
class _Cand:
    """A drawing that may hide text, with what it paints."""
    d: _Draw
    li: int  # its entry in MuPDF's drawing log: text logged before it can be hidden
    kind: str  # "image" | "shape" | "line"
    colour: tuple | None = None
    subs: list | None = None  # a filled path's subpaths
    even_odd: bool = False
    lines: list | None = None  # a stroked path's subpaths, each (points, closed)
    half: float = 0.0  # half the line width, MuPDF page space
    cap: int = 0  # line cap: 0 butt, 1 round, 2 square


@dataclass
class _Annot:
    """An annotation that may hide text."""
    xref: int
    subtype: str
    ap: int  # its normal appearance stream
    rect: pymupdf.Rect  # /Rect, PDF user space
    matrix: pymupdf.Matrix  # maps the appearance onto /Rect
    reason: str = ""  # why it cannot become part of the page


def _nums(ops) -> list[float] | None:
    out = []
    for t in ops:
        try:
            out.append(float(t.value))
        except (ValueError, AttributeError):
            return None
    return out


def _array(v: tuple) -> list[float] | None:
    """The numbers of an array value from ``xref_get_key``."""
    t, s = v
    if t != "array":
        return None
    try:
        return [float(x) for x in s.strip("[]").split()]
    except ValueError:
        return None


def _number(v: tuple) -> float | None:
    t, s = v
    if t not in ("int", "float"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _matrix(doc, xref: int) -> pymupdf.Matrix:
    m = _array(doc.xref_get_key(xref, "Matrix"))
    return pymupdf.Matrix(*m) if m and len(m) == 6 else pymupdf.Matrix(_I)


def _res(doc, xref: int, page: bool = False) -> tuple[int, str] | None:
    """Where an object's Resources dictionary is: (xref, key prefix). A page's
    is looked up the page tree; None if there is none."""
    for _ in range(64):
        t, v = doc.xref_get_key(xref, "Resources")
        if t == "xref":
            return int(v.split()[0]), ""
        if t == "dict":
            return xref, "Resources/"
        if not page:
            return None
        t, v = doc.xref_get_key(xref, "Parent")
        if t != "xref":
            return None
        xref = int(v.split()[0])
    return None


def _xobjects(doc, owner: int, inherited: dict) -> dict[str, tuple[str, int]]:
    """Resource name -> (kind, xref) for the XObjects of a form."""
    t, res = doc.xref_get_key(owner, "Resources")
    if t == "null":
        return inherited
    res_x = int(res.split()[0]) if t == "xref" else owner
    t2, xo = doc.xref_get_key(res_x, "XObject" if t == "xref" else "Resources/XObject")
    if t2 == "xref":
        xo = doc.xref_object(int(xo.split()[0]), compressed=True)
    out = {}
    for name, x in re.findall(r"/([^\s/<>\[\]()]+)\s*(\d+)\s+0\s+R", xo or ""):
        out[name] = _kind(doc, int(x))
    return out


def _kind(doc, x: int) -> tuple[str, int]:
    sub = doc.xref_get_key(x, "Subtype")[1]
    if sub == "/Form":
        return "form", x
    if sub == "/Image":
        return ("imagemask" if doc.xref_get_key(x, "ImageMask")[1] == "true" else "image"), x
    return "unknown", x


def _page_xobjects(doc, page) -> dict[str, tuple[str, int]]:
    """The page's own XObjects, with resources inherited from the page tree."""
    out = {}
    for xref, name, invoker, _ in page.get_xobjects():
        if invoker == 0:
            out[name] = ("form", xref)
    for it in page.get_images(full=True):
        if it[9] == 0:
            out[it[7]] = _kind(doc, it[0])
    return out


def _gs_info(doc, res, name: str) -> dict[str, str]:
    """The transparency entries of an ExtGState: BM, SMask, ca, CA (those it has)."""
    if res is None:
        return {}
    rx, pre = res
    out = {}
    for key in ("BM", "SMask", "ca", "CA"):
        t, v = doc.xref_get_key(rx, f"{pre}ExtGState/{name}/{key}")
        if t != "null":
            out[key] = v
    return out


def _normal_blend(v: str) -> bool:
    first = v.strip("[] ").split()
    return bool(first) and first[0] in NORMAL_BLEND


def _apply_ext(ext: tuple, info: dict) -> tuple:
    bm, sm, ca, CA = ext
    if "BM" in info:
        bm = _normal_blend(info["BM"])
    if "SMask" in info:
        sm = info["SMask"] == "/None"
    for key in ("ca", "CA"):
        if key in info:
            try:
                v = float(info[key])
            except ValueError:
                continue
            if key == "ca":
                ca = v
            else:
                CA = v
    return bm, sm, ca, CA


class _Walker:
    """Walks a page and its forms in drawing order."""

    def __init__(self, doc, page):
        self.doc = doc
        self.draws: list[_Draw] = []
        self.shows: list[_Show] = []
        self.streams: dict = {}
        self.res: dict = {}  # stream -> where its resources are
        self.form_box: dict[int, tuple] = {}
        self.notes: list[str] = []
        self._gs: dict = {}
        self.page_xrefs = page.get_contents()
        data = b"\n".join(doc.xref_stream(x) or b"" for x in self.page_xrefs)
        self.streams[PAGE] = data
        self.res[PAGE] = _res(doc, page.xref, page=True)
        self._walk(data, PAGE, _page_xobjects(doc, page), GState(), (), 0)

    def gs_info(self, sid, name: str) -> dict[str, str]:
        key = (sid, name)
        if key not in self._gs:
            self._gs[key] = _gs_info(self.doc, self.res.get(sid), name)
        return self._gs[key]

    def _walk(self, data: bytes, sid, xobjects: dict, st0: GState, chain: tuple, depth: int) -> None:
        st = st0
        stack: list[GState] = []
        marked: list[_Mark] = []
        cont: list[_Container] = []
        path: list = []
        path_start = None
        steps: list = []
        clip_pending = False
        operands: list = []
        depth_arr = 0
        in_text = False
        bt = None
        tm = tlm = pymupdf.Matrix(_I)
        leading = rise = 0.0
        bi_start = None
        op_start = None
        draws = self.draws

        def here(off: int) -> _Place:
            return _Place(off, _snap(st), tuple(marked))

        def add(d: _Draw) -> None:
            draws.append(d)
            for c in cont:
                c.draws.append(len(draws) - 1)

        def close(kind: str, end: int) -> None:
            while cont:
                c = cont.pop()
                if c.kind != kind:  # bad nesting: nothing around it moves as a unit
                    for o in cont:
                        o.pure = False
                    continue
                if c.pure and len(c.draws) == 1:
                    d = draws[c.draws[0]]
                    d.unit, d.at, d.wrapped = (c.place.offset, end), c.place, True
                elif c.pure and len(c.draws) > 1 and all(draws[i].kind == "path" for i in c.draws):
                    for i in c.draws:  # inner groups first
                        draws[i].groups.append((c.place.offset, end, c.place, tuple(c.draws)))
                for o in cont:
                    o.pure = o.pure and c.pure
                return

        for t in tokenize(data):
            if op_start is None:
                op_start = t.start
            if t.kind == "[":
                depth_arr += 1
                operands.append(t)
                continue
            if t.kind == "]":
                depth_arr = max(0, depth_arr - 1)
                operands.append(t)
                continue
            if t.kind != "op" or depth_arr:
                operands.append(t)
                continue
            op, args, start = t.value, operands, op_start
            operands, op_start = [], None
            raw = data[start:t.end]
            if bi_start is not None:
                if op == b"EI":
                    add(_Draw("inline", "", 0, sid, chain, (bi_start, t.end), (bi_start, t.end), here(bi_start),
                              in_text, _snap(st)))
                    bi_start = None
                continue
            if op not in HARMLESS and op != b"ET":
                for c in cont:
                    c.pure = False
            if op in TEXT_STATE:
                st.text = tuple((o, b) for o, b in st.text if o != op) + ((op, raw),)
            if op == b"q":
                cont.append(_Container("q", here(start)))
                stack.append(st)
                st = _snap(st)
            elif op == b"Q":
                st = stack.pop() if stack else _snap(st0)
                close("q", t.end)
            elif op == b"cm":
                v = _nums(args[-6:])
                if v and len(v) == 6:
                    st.ctm = pymupdf.Matrix(*v) * st.ctm
            elif op == b"gs" and args and args[-1].kind == "name":
                name = args[-1].value.decode("latin-1")
                st.gs = st.gs + (name,)
                st.ext = _apply_ext(st.ext, self.gs_info(sid, name))
            elif op in DEVICE_FILL or op == b"cs":
                st.fill = (raw,)
            elif op in (b"sc", b"scn"):
                st.fill = (st.fill[0], raw)
            elif op in DEVICE_STROKE or op == b"CS":
                st.stroke = (raw,)
            elif op in (b"SC", b"SCN"):
                st.stroke = (st.stroke[0], raw)
            elif op in LINE:
                st.line = tuple((o, b) for o, b in st.line if o != op) + ((op, raw),)
            elif op in PATH_OPS:
                if path_start is None:
                    path_start = start
                v = _nums(args) or []
                if op == b"re" and len(v) >= 4:
                    x, y, w, h = v[-4:]
                    pts = [pymupdf.Point(x, y), pymupdf.Point(x + w, y), pymupdf.Point(x + w, y + h),
                           pymupdf.Point(x, y + h)]
                    path.append(("rect", [p * st.ctm for p in pts]))
                    steps.append((op, path[-1][1]))
                elif op != b"h":
                    path.append(("complex", [pymupdf.Point(v[i], v[i + 1]) * st.ctm
                                             for i in range(0, len(v) - 1, 2)]))
                    steps.append((op, path[-1][1]))
                else:
                    steps.append((op, []))
            elif op in (b"W", b"W*"):
                clip_pending = True
            elif op in PAINT or op == b"n":
                clip = None
                if clip_pending:
                    if len(path) == 1 and path[0][0] == "rect":
                        clip = path[0]
                    else:
                        clip = ("complex", [q for _, pts in path for q in pts])
                if op in PAINT and path_start is not None:
                    # no state operator may appear inside a path: the state at its start is the state now
                    add(_Draw("path", op.decode(), 0, sid, chain, (path_start, t.end), (path_start, t.end),
                              here(path_start), in_text, _snap(st), sets_clip=clip_pending,
                              pts=[q for _, pts in path for q in pts], steps=steps))
                if clip is not None:
                    st.clips = st.clips + (clip,)
                clip_pending = False
                path, path_start, steps = [], None, []
            elif op in (b"BDC", b"BMC"):
                tag = args[0].value if args and args[0].kind == "name" else b""
                props = data[args[1].start:args[-1].end] if len(args) > 1 else b""
                cont.append(_Container("mc", here(start)))
                marked.append(_Mark(tag, props, start, _snap(st), tuple(marked), in_text))
            elif op == b"EMC":
                if marked:
                    marked.pop()
                close("mc", t.end)
            elif op == b"BT":
                in_text = True
                bt = here(t.start)
                tm = tlm = pymupdf.Matrix(_I)
            elif op == b"ET":
                in_text = False
            elif op == b"Tm":
                v = _nums(args[-6:])
                if v and len(v) == 6:
                    tm = tlm = pymupdf.Matrix(*v)
            elif op in (b"Td", b"TD"):
                v = _nums(args[-2:])
                if v and len(v) == 2:
                    if op == b"TD":
                        leading = -v[1]
                    tm = tlm = pymupdf.Matrix(1, 0, 0, 1, v[0], v[1]) * tlm
            elif op == b"TL":
                v = _nums(args[-1:])
                leading = v[0] if v else leading
            elif op == b"Ts":
                v = _nums(args[-1:])
                rise = v[0] if v else rise
            elif op == b"T*":
                tm = tlm = pymupdf.Matrix(1, 0, 0, 1, 0, -leading) * tlm
            elif op in SHOW and bt is not None:
                if op in (b"'", b'"'):
                    tm = tlm = pymupdf.Matrix(1, 0, 0, 1, 0, -leading) * tlm
                o = pymupdf.Point(0, rise) * tm * st.ctm
                ax = pymupdf.Point(1, rise) * tm * st.ctm - o
                n = abs(ax) or 1.0
                self.shows.append(_Show(bt, o, pymupdf.Point(ax.x / n, ax.y / n), chain))
            elif op == b"Do" and args and args[-1].kind == "name":
                name = args[-1].value.decode("latin-1")
                kind, x = xobjects.get(name, ("unknown", 0))
                add(_Draw(kind, name, x, sid, chain, (start, t.end), (start, t.end), here(start), in_text, _snap(st)))
                if kind == "form":
                    self._enter_form(x, len(draws) - 1, st, xobjects, sid, chain, depth)
            elif op == b"BI":
                bi_start = start

    def _enter_form(self, x: int, index: int, st: GState, xobjects: dict, sid, chain: tuple, depth: int) -> None:
        if depth >= MAX_FORM_DEPTH or index in chain:
            self.notes.append(f"forms nested deeper than {MAX_FORM_DEPTH}")
            return
        fst = _snap(st)
        fst.ctm = _matrix(self.doc, x) * st.ctm
        bb = _array(self.doc.xref_get_key(x, "BBox"))
        if bb and len(bb) == 4:
            x0, y0, x1, y1 = bb
            pts = [pymupdf.Point(x0, y0), pymupdf.Point(x1, y0), pymupdf.Point(x1, y1), pymupdf.Point(x0, y1)]
            fst.clips = fst.clips + (("rect", [p * fst.ctm for p in pts]),)
            self.form_box[index] = (x0, y0, x1, y1)
        if x not in self.streams:
            self.streams[x] = self.doc.xref_stream(x) or b""
            # a form without resources uses those of the stream drawing it (PDF 1.1)
            self.res[x] = _res(self.doc, x) or self.res.get(sid)
        self._walk(self.streams[x], x, _xobjects(self.doc, x, xobjects), fst, chain + (index,), depth + 1)


@dataclass
class Cover:
    """A drawing that hides text drawn before it."""
    target: dict  # names the drawing for ``send_behind`` (also after other edits)
    kind: str  # "image" | "shape" | "line" | "annotation"
    colour: tuple | None  # a shape's fill or a line's colour, RGB 0..1
    area: pymupdf.Rect  # what the drawing covers, MuPDF page space
    text: str  # the hidden characters, in drawing order
    char_rects: list  # their boxes, MuPDF page space
    reason: str = ""  # why it cannot be moved; "" if it can
    notes: list = field(default_factory=list)  # what else changes when it moves
    _seqnos: list = field(default_factory=list, repr=False)
    _hit: list = field(default_factory=list, repr=False)  # (index in the page's characters, seqno, char, box)
    _plan: object = field(default=None, repr=False)


@dataclass
class _Plan:
    stream: object
    blank: tuple[int, int] | None
    insert_at: int
    insert: bytes
    area: pymupdf.Rect  # what changes on the page, MuPDF page space
    annot: tuple | None = None  # (_Annot, XObject name): an annotation drawn into the page


@dataclass
class MoveOutcome:
    status: str  # "ok" | "conflict" | "unsupported"
    detail: str = ""
    area: pymupdf.Rect | None = None  # what changed, MuPDF page space


def _chars(page) -> list[tuple[int, str, pymupdf.Rect]]:
    out = []
    for span in page.get_texttrace():
        if span["type"] == 3:  # invisible text (render mode 3) hides nothing
            continue
        for c in span["chars"]:
            r = pymupdf.Rect(c[3])
            if not r.is_empty:
                out.append((span["seqno"], chr(c[0]), r))
    return out


def _drawings_may_cover(page, chars) -> bool:
    """Is any text overlapped by an image or a painted path drawn after it?"""
    first = min(s for s, _, _ in chars)
    for i, (kind, bb) in enumerate(page.get_bboxlog()):
        if i > first and (kind in IMAGE_LOG or kind in PATH_LOG):
            b = pymupdf.Rect(bb)
            if any(s < i and (r & b).get_area() >= COVERED_SHARE * r.get_area() for s, _, r in chars):
                return True
    return False


def may_cover(page) -> bool:
    """Cheap test from MuPDF's log alone: is any text overlapped by an image or a
    painted path drawn after it, or by an annotation? False means ``find_covers``
    would find nothing."""
    chars = _chars(page)
    return bool(chars) and (_drawings_may_cover(page, chars) or bool(_annotations(page.parent, page, chars)))


def _annotations(doc, page, chars) -> list[_Annot]:
    """The page's annotations, shown on screen and opaque, that overlap text."""
    out = []
    pdf2mu = to_mupdf(page)
    for x, t, _ in page.annot_xrefs():
        if t in _NOT_ANNOTS:
            continue
        ft, fv = doc.xref_get_key(x, "F")
        flags = int(fv) if ft == "int" else 0
        if flags & (F_HIDDEN | F_NOVIEW):
            continue
        ca = _number(doc.xref_get_key(x, "CA"))
        if ca is not None and ca < OPAQUE:
            continue  # text shows through it
        bt, bv = doc.xref_get_key(x, "BM")
        if bt != "null" and not _normal_blend(bv):
            continue
        ap = _appearance(doc, x)
        r = _array(doc.xref_get_key(x, "Rect"))
        if not ap or not r or len(r) != 4:
            continue
        rect = pymupdf.Rect(*r).normalize()
        mu = rect * pdf2mu
        if not any((c & mu).get_area() >= COVERED_SHARE * c.get_area() for _, _, c in chars):
            continue
        m = _ap_matrix(doc, ap, rect)
        if m is None:
            continue
        sub = doc.xref_get_key(x, "Subtype")[1].lstrip("/")
        reason = ""
        if sub in ANNOT_REFUSED:
            reason = f"this annotation cannot become part of the page: {ANNOT_REFUSED[sub]}"
        elif flags & F_LOCKED:
            reason = "the annotation is locked"
        elif flags & (F_NOZOOM | F_NOROTATE):
            reason = "the annotation keeps its size or angle when the page is zoomed or turned"
        elif doc.xref_get_key(x, "OC")[0] != "null":
            reason = "the annotation is shown only with some layers"
        out.append(_Annot(x, sub, ap, rect, m, reason))
    return out


def _appearance(doc, x: int) -> int:
    """The xref of an annotation's normal appearance (in its current state), or 0."""
    t, v = doc.xref_get_key(x, "AP/N")
    if t == "dict":
        st, sv = doc.xref_get_key(x, "AS")
        if st != "name":
            return 0
        t, v = doc.xref_get_key(x, "AP/N/" + sv.lstrip("/"))
    return int(v.split()[0]) if t == "xref" else 0


def _ap_matrix(doc, ap: int, rect: pymupdf.Rect) -> pymupdf.Matrix | None:
    """The matrix that maps an appearance's box, transformed by its /Matrix,
    onto the annotation's rectangle (PDF 32000-1, 12.5.5)."""
    bb = _array(doc.xref_get_key(ap, "BBox"))
    if not bb or len(bb) != 4:
        return None
    tb = pymupdf.Rect(*bb).normalize() * _matrix(doc, ap)
    if tb.width <= 0 or tb.height <= 0 or rect.width <= 0 or rect.height <= 0:
        return None
    sx, sy = rect.width / tb.width, rect.height / tb.height
    return pymupdf.Matrix(sx, 0, 0, sy, rect.x0 - tb.x0 * sx, rect.y0 - tb.y0 * sy)


def _subpaths(drawing) -> list[tuple[list[pymupdf.Point], bool]]:
    """Subpaths of a ``get_drawings`` path as point lists (curves flattened),
    each with whether it is closed."""
    subs, cur = [], None
    for it in drawing["items"]:
        if it[0] == "re":
            r = pymupdf.Rect(it[1])
            subs.append(([r.tl, r.tr, r.br, r.bl], True))
            cur = None
        elif it[0] == "qu":
            q = it[1]
            subs.append(([q.ul, q.ur, q.lr, q.ll], True))
            cur = None
        elif it[0] in ("l", "c"):
            p0 = pymupdf.Point(it[1])
            if cur is None or abs(cur[-1] - p0) > 1e-3:
                cur = [p0]
                subs.append((cur, False))
            if it[0] == "l":
                cur.append(pymupdf.Point(it[2]))
            else:
                a, b, c, d = (pymupdf.Point(p) for p in it[1:5])
                for k in range(1, 9):
                    t = k / 8
                    u = 1 - t
                    cur.append(a * (u ** 3) + b * (3 * u * u * t) + c * (3 * u * t * t) + d * (t ** 3))
    closed = bool(drawing.get("closePath"))
    return [(pts, box or closed or (len(pts) > 2 and abs(pts[0] - pts[-1]) <= 1e-3)) for pts, box in subs]


def _shape(drawing) -> list[list[pymupdf.Point]]:
    """Subpaths of a ``get_drawings`` path as point lists (curves flattened)."""
    return [pts for pts, _ in _subpaths(drawing)]


def _inside(pt: pymupdf.Point, subs, even_odd: bool) -> bool:
    wind = cross = 0
    for poly in subs:
        n = len(poly)
        for i in range(n):
            a, b = poly[i], poly[(i + 1) % n]
            if (a.y <= pt.y) != (b.y <= pt.y):
                x = a.x + (pt.y - a.y) * (b.x - a.x) / (b.y - a.y)
                if x > pt.x:
                    cross += 1
                    wind += 1 if b.y > a.y else -1
    return cross % 2 == 1 if even_odd else wind != 0


def _on_line(pt: pymupdf.Point, lines, half: float, cap: int) -> bool:
    """Is ``pt`` inside the band a stroke of width 2 * ``half`` paints along
    ``lines``? Joins are taken as round, so a miter's tip is not counted and a
    bevel's corner is counted a little."""
    for pts, closed in lines:
        n = len(pts)
        if n == 1:
            if cap and abs(pt - pts[0]) <= half:
                return True
            continue
        segs = list(zip(pts, pts[1:])) + ([(pts[-1], pts[0])] if closed else [])
        for k, (a, b) in enumerate(segs):
            v = b - a
            length = abs(v)
            if length < 1e-9:
                continue
            t = ((pt.x - a.x) * v.x + (pt.y - a.y) * v.y) / (length * length)
            perp = abs((pt.x - a.x) * v.y - (pt.y - a.y) * v.x) / length
            ext = half / length if cap == 2 else 0.0
            lo = -ext if k == 0 and not closed else 0.0
            hi = 1 + ext if k == len(segs) - 1 and not closed else 1.0
            if lo <= t <= hi and perp <= half:
                return True
        joins = pts if closed else pts[1:-1]
        if any(abs(pt - q) <= half for q in joins):
            return True
        if cap == 1 and not closed and (abs(pt - pts[0]) <= half or abs(pt - pts[-1]) <= half):
            return True
    return False


def _covered_share(r: pymupdf.Rect, c: _Cand, clip: pymupdf.Rect) -> float:
    pts = [pymupdf.Point(r.x0 + r.width * (i + 0.5) / 5, r.y0 + r.height * (j + 0.5) / 3)
           for i in range(5) for j in range(3)]

    def painted(p):
        return ((c.subs is not None and _inside(p, c.subs, c.even_odd))
                or (c.lines is not None and _on_line(p, c.lines, c.half, c.cap)))

    return sum(1 for p in pts if p in clip and painted(p)) / len(pts)


def _clip_rect(st: GState) -> pymupdf.Rect:
    r = pymupdf.Rect(-1e9, -1e9, 1e9, 1e9)
    for _, pts in st.clips:
        if pts:
            r &= pymupdf.Rect(min(p.x for p in pts), min(p.y for p in pts),
                              max(p.x for p in pts), max(p.y for p in pts))
    return r


def _poly(pts, inv: pymupdf.Matrix) -> bytes:
    q = [p * inv for p in pts]
    return (f"{q[0].x:.4f} {q[0].y:.4f} m " + " ".join(f"{p.x:.4f} {p.y:.4f} l" for p in q[1:])
            + " h W n\n").encode()


def _prefix(a: tuple, b: tuple) -> bool:
    return a == b[:len(a)]


def _common(a: tuple, b: tuple) -> tuple:
    n = 0
    while n < len(a) and n < len(b) and a[n] == b[n]:
        n += 1
    return a[:n]


def _same_box(a, b) -> bool:
    return all(abs(u - v) <= PATH_TOLERANCE for u, v in zip(a, b))


def _solid(drawing) -> bool:
    d = (drawing.get("dashes") or "[] 0").strip()
    return d.startswith("[]") or d.startswith("[ ]")


class _Analysis:
    """One look at a page: its drawings, the text each hides, and how to move it.

    With ``limit`` (annotations drawn into a scratch copy of the page) only
    text logged before ``limit`` is page text, and only drawings logged from
    ``limit`` on are annotations; the moves are not planned here."""

    def __init__(self, doc, pno: int, limit: int | None = None):
        self.doc = doc
        self.page = page = doc[pno]
        self.covers: list[Cover] = []
        self._draw_of: list[_Draw] = []
        self.w = None
        self.limit = limit
        chars = _chars(page)
        if not chars:
            return
        if limit is not None:
            self._look([c for c in chars if c[0] < limit])
            return
        if _drawings_may_cover(page, chars):
            self._look(chars)
        annots = _annotations(doc, page, chars)
        if annots:
            self.covers += _annot_covers(doc, pno, annots)

    def _look(self, chars) -> None:
        doc, page = self.doc, self.page
        self.w = w = _Walker(doc, page)
        self.pdf2mu = to_mupdf(page)
        self.mu2pdf = ~self.pdf2mu
        log = page.get_bboxlog()
        cands: list[_Cand] = []
        imgs = [d for d in w.draws if d.kind in IMAGE_KINDS]
        img_log = [i for i, (k, _) in enumerate(log) if k in IMAGE_LOG]
        if len(imgs) == len(img_log):  # the k-th image drawn is the k-th image logged
            cands += [_Cand(d, i, "image") for d, i in zip(imgs, img_log) if not d.draw_st.see_fill()]
        self._match_paths(log, cands)
        if self.limit is not None:
            cands = [c for c in cands if c.li >= self.limit]
        # A character drawn again later at the same place is not hidden.
        last: dict = {}
        for sq, ch, r in chars:
            key = (ch, round(r.x0 * 2), round(r.y0 * 2))
            last[key] = max(last.get(key, -1), sq)

        def hidden(sq, ch, r, li):
            return last.get((ch, round(r.x0 * 2), round(r.y0 * 2)), -1) < li

        seen: dict = {}
        for c in sorted(cands, key=lambda c: c.li):
            d, li = c.d, c.li
            area = self._visible(d)
            if c.kind == "image":
                hit = [(k, s, ch, r) for k, (s, ch, r) in enumerate(chars) if s < li and hidden(s, ch, r, li)
                       and (r & area).get_area() >= COVERED_SHARE * r.get_area()]
            else:
                hit = [(k, s, ch, r) for k, (s, ch, r) in enumerate(chars)
                       if s < li and r.intersects(area) and hidden(s, ch, r, li)
                       and _covered_share(r, c, area) >= COVERED_SHARE]
            if not hit:
                continue
            target = self._fingerprint(d, c.kind, seen)
            cover = Cover(target, c.kind, c.colour, area, "".join(ch for _, _, ch, _ in hit),
                          [r for _, _, _, r in hit], _seqnos=sorted({s for _, s, _, _ in hit}), _hit=hit)
            self.covers.append(cover)
            self._draw_of.append(d)
        if self.limit is not None:
            return
        for cv, d in zip(self.covers, self._draw_of):
            plan = self._plan(cv, d)
            if isinstance(plan, str):
                cv.reason = plan
            else:
                cv._plan = plan

    def _match_paths(self, log, cands: list) -> None:
        """Pair each painted path with MuPDF's path of the same box, in order; a
        path MuPDF did not log (or the other way round) is skipped. MuPDF
        reports a fill and the stroke of the same path that follows it as one
        ("fs"): its fill is logged at ``seqno``, its stroke at ``seqno + 1``."""
        paths = [d for d in self.w.draws if d.kind == "path"]
        for d in paths:
            if d.pts:
                d.mu_any = pymupdf.Rect(min(p.x for p in d.pts), min(p.y for p in d.pts),
                                        max(p.x for p in d.pts), max(p.y for p in d.pts)) * self.pdf2mu
        drs = sorted(self.page.get_drawings(), key=lambda dr: dr["seqno"])
        j = 0
        pending = None  # a fill MuPDF merged with the stroke of the next path
        for d in paths:
            if d.mu_any is None:
                continue
            op = d.name.encode()
            fill, stroke = op in FILLS, op in STROKES
            if pending is not None and stroke and not fill and _same_box(pending["rect"], d.mu_any):
                dr, part = pending, "stroke"
                pending = None
            else:
                pending = None
                want = ("fs",) if fill and stroke else ("f", "fs") if fill else ("s",)
                k = next((k for k in range(j, min(j + 200, len(drs)))
                          if drs[k]["type"] in want and _same_box(drs[k]["rect"], d.mu_any)), None)
                if k is None:
                    continue
                dr, j = drs[k], k + 1
                part = "both" if fill and stroke else "fill" if fill else "stroke"
                if part == "fill" and dr["type"] == "fs":
                    pending = dr
            i_fill = dr["seqno"]
            i_stroke = i_fill + 1 if dr["type"] == "fs" else i_fill
            ink = None
            for i in ([i_fill] if part == "fill" else [i_stroke] if part == "stroke" else [i_fill, i_stroke]):
                if i < len(log) and log[i][0] in PATH_LOG:
                    b = pymupdf.Rect(log[i][1])
                    ink = b if ink is None else ink | b
            if ink is None:
                continue
            d.mu_rect = d.mu_ink = ink
            fill_op = dr.get("fill_opacity")
            stroke_op = dr.get("stroke_opacity")
            fills = (part != "stroke" and dr.get("fill") is not None
                     and (1.0 if fill_op is None else fill_op) >= OPAQUE and not d.draw_st.see_fill())
            strokes = (part != "fill" and dr.get("color") is not None and (dr.get("width") or 0) > 0
                       and (1.0 if stroke_op is None else stroke_op) >= OPAQUE and _solid(dr)
                       and not d.draw_st.see_stroke())
            if not (fills or strokes):
                continue  # text shows through it
            subs = _subpaths(dr)
            cap = (dr.get("lineCap") or (0,))[0]
            cands.append(_Cand(d, i_fill if fills else i_stroke, "shape" if fills else "line",
                               tuple(round(v, 4) for v in (dr["fill"] if fills else dr["color"])),
                               [p for p, _ in subs] if fills else None, bool(dr.get("even_odd")),
                               subs if strokes else None, (dr.get("width") or 0) / 2, int(cap or 0)))

    def _visible(self, d: _Draw) -> pymupdf.Rect:
        """What a drawing can cover, MuPDF page space: its box within its clips."""
        if d.kind == "form":
            x0, y0, x1, y1 = self.w.form_box.get(self.w.draws.index(d), (0, 0, 0, 0))
            r = pymupdf.Rect(x0, y0, x1, y1) * (_matrix(self.doc, d.xref) * d.draw_st.ctm)
        elif d.kind == "path":
            box = d.mu_rect if d.mu_rect is not None else d.mu_any
            return pymupdf.Rect(box) & (_clip_rect(d.draw_st) * self.pdf2mu)
        else:
            r = pymupdf.Rect(0, 0, 1, 1) * d.draw_st.ctm
        return pymupdf.Rect(r & _clip_rect(d.draw_st)) * self.pdf2mu

    def _user_box(self, d: _Draw) -> list[float]:
        if d.kind == "path":
            r = pymupdf.Rect(min(p.x for p in d.pts), min(p.y for p in d.pts),
                             max(p.x for p in d.pts), max(p.y for p in d.pts))
        else:
            r = pymupdf.Rect(0, 0, 1, 1) * d.draw_st.ctm
        return [round(v, 2) for v in r]

    def _fingerprint(self, d: _Draw, kind: str, seen: dict) -> dict:
        own = self.w.streams[d.stream][d.own[0]:d.own[1]]
        key = (str(d.stream), kind, hashlib.sha1(own).hexdigest(), tuple(self._user_box(d)))
        n = seen.get(key, 0)
        seen[key] = n + 1
        return {"stream": d.stream if d.stream == PAGE else int(d.stream), "kind": kind, "sha1": key[2],
                "bbox": list(key[3]), "n": n}

    def find(self, target: dict) -> Cover | None:
        return match(self.covers, target)

    def _plan(self, cover: Cover, d: _Draw):
        """How to move ``d`` behind the text it hides, or why it cannot be."""
        w = self.w
        what = cover.kind
        if d.kind == "path" and d.sets_clip and not d.groups:
            return f"the {what} is also a clipping path"
        trace = {s["seqno"]: s for s in self.page.get_texttrace()}
        targets = []
        for sq in cover._seqnos:
            o = pymupdf.Point(trace[sq]["chars"][0][2]) * self.mu2pdf
            best = min(w.shows, key=lambda s: abs(s.origin - o), default=None)
            if best is not None and abs(best.origin - o) > 1.0:
                # a span can start inside a text operator: the nearest operator before it on its baseline
                def along(s, o=o):
                    dv = o - s.origin
                    return dv.x * s.axis.x + dv.y * s.axis.y, abs(dv.x * s.axis.y - dv.y * s.axis.x)
                on_line = [(a, s) for s in w.shows for a, perp in [along(s)] if perp < 0.5 and a >= -0.5]
                best = min(on_line, key=lambda t: t[0])[1] if on_line else None
            if best is None:
                return "the hidden text could not be matched to the page's text operators"
            targets.append(best)
        places = []
        for s in targets:
            com = _common(d.chain, s.chain)
            sid = w.draws[com[-1]].xref if com else PAGE
            obj = w.draws[d.chain[len(com)]] if len(d.chain) > len(com) else d
            if len(s.chain) > len(com):
                fd = w.draws[s.chain[len(com)]]
                places.append((sid, obj, _Place(fd.unit[0], fd.at.st, fd.at.marked)))
            else:
                places.append((sid, obj, s.bt))
        if len({(p[0], id(p[1])) for p in places}) != 1:
            return "the hidden text is spread over different forms"
        sid, obj, _ = places[0]
        if obj.kind == "form":
            cover.notes.append("form")
            oi = w.draws.index(obj)
            if any(oi in s.chain for s in w.shows):
                cover.notes.append("form_text")
        elif obj.kind == "path" and obj.groups and obj.mu_any is not None:
            # a shape's outline is often a path of its own beside the fill, in the same q/Q
            near = pymupdf.Rect(obj.mu_any) + (-3, -3, 3, 3)
            for g0, g1, place, members in reversed(obj.groups):
                if all(w.draws[i].mu_any is not None and w.draws[i].mu_any in near for i in members):
                    ink = pymupdf.Rect(near)
                    for i in members:
                        if w.draws[i].mu_ink is not None:
                            ink |= w.draws[i].mu_ink
                    obj = _Draw("path", obj.name, 0, obj.stream, obj.chain, obj.own, (g0, g1), place,
                                obj.in_text, obj.draw_st, True, mu_any=near, mu_rect=ink)
                    if len(members) > 1:
                        cover.notes.append("outline")
                    break
            else:
                if obj.sets_clip:
                    return f"the {what} is also a clipping path"
        if obj.in_text:
            return f"the {what} is drawn inside a text object"
        base = min((p[2] for p in places), key=lambda p: p.offset)
        unit_marks = {m.offset for m in obj.at.marked}
        own = [m for m in base.marked if m.offset not in unit_marks and not m.in_text]
        tgt = _Place(own[0].offset, own[0].st, own[0].outer) if own else base
        if tgt.offset > obj.unit[0]:
            return f"the hidden text is drawn after the {what}"
        a, b = obj.at.st, tgt.st
        k = len(_common(a.clips, b.clips))
        lost, gained = a.clips[k:], b.clips[k:]
        if gained:
            # a clip only the new place has must not cut into what the drawing paints
            paint = self._visible(obj) * self.mu2pdf
            if paint.width > 0.02 and paint.height > 0.02:
                paint += (0.01, 0.01, -0.01, -0.01)
            corners = [paint.tl, paint.tr, paint.br, paint.bl]
            for kind, pts in gained:
                if kind != "rect" or not all(_inside(p, [pts], False) for p in corners):
                    return f"the {what} would be clipped at the new place"
        if any(c[0] == "complex" for c in lost):
            return f"the {what} is clipped by a path that is not a rectangle"
        kg = len(_common(a.gs, b.gs))
        ext = b.ext
        for g in a.gs[kg:]:
            ext = _apply_ext(ext, w.gs_info(sid, g))
        if ext != a.ext:
            return f"the {what} would be drawn with other transparency settings at the new place"
        if abs(b.ctm.a * b.ctm.d - b.ctm.b * b.ctm.c) < 1e-12:
            return "the new place has a degenerate transformation"
        inv = ~b.ctm
        tgt_marks = {m.offset for m in tgt.marked}
        oc = [m for m in obj.at.marked if m.offset not in tgt_marks and m.tag == b"OC"]
        if any(m.offset not in tgt_marks and m.tag != b"OC" for m in obj.at.marked):
            cover.notes.append("tag")
        if sid != PAGE:
            # A form is one object: changing it changes every page that draws it.
            if any(xo[0] == sid for q in self.doc if q.number != self.page.number for xo in q.get_xobjects()):
                return f"the {what} is in a form that other pages draw too"
            if sum(1 for x in w.draws if x.kind == "form" and x.xref == sid) > 1:
                cover.notes.append("shared_form")
        ins = bytearray(b"\nq\n")
        for m in oc:
            ins += b"/OC " + m.props + b" BDC\n"
        for clip in lost:
            ins += _poly(clip[1], inv)
        for g in a.gs[kg:]:
            ins += f"/{g} gs\n".encode()
        # What differs was set after the new place, in this same stream, so the
        # resource names it uses are valid there.
        if a.fill != b.fill:
            ins += (b" ".join(a.fill) if a.fill != (b"",) else b"0 g") + b"\n"
        if a.stroke != b.stroke:
            ins += (b" ".join(a.stroke) if a.stroke != (b"",) else b"0 G") + b"\n"
        for av, bv in ((a.line, b.line), (a.text, b.text)):
            mine = {o for o, _ in av}
            for o, _ in bv:
                if o not in mine and o in DEFAULTS:
                    ins += DEFAULTS[o] + b"\n"
            for op_raw in av:
                if op_raw not in bv:
                    ins += op_raw[1] + b"\n"
        m = a.ctm * inv
        if m != _I:
            ins += f"{m.a:.6f} {m.b:.6f} {m.c:.6f} {m.d:.6f} {m.e:.4f} {m.f:.4f} cm\n".encode()
        ins += w.streams[sid][obj.unit[0]:obj.unit[1]] + b"\n" + b"EMC\n" * len(oc) + b"Q\n"
        area = self._visible(obj) | cover.area
        for r in cover.char_rects:
            area |= r
        return _Plan(sid, obj.unit, tgt.offset, bytes(ins), area)

    def _by_annotation(self, annots: list[_Annot], base_len: int) -> list[tuple[_Annot, Cover, object]]:
        """In a scratch page with ``annots`` drawn after ``base_len`` bytes of
        content: each annotation that hides text, with one cover for all it
        hides and how to draw it before that text (or why it cannot be)."""
        w = self.w
        if w is None:
            return []
        wraps = [i for i, d in enumerate(w.draws)
                 if d.kind == "form" and d.stream == PAGE and not d.chain and d.own[0] >= base_len]
        if len(wraps) != len(annots):
            return []
        out = []
        for wi, an in zip(wraps, annots):
            els = [(c, d) for c, d in zip(self.covers, self._draw_of) if d.chain and d.chain[0] == wi]
            if not els:
                continue
            hit = sorted({h[0]: h for c, _ in els for h in c._hit}.values())
            first = max(els, key=lambda e: len(e[0]._hit))[0]
            area = pymupdf.Rect(els[0][0].area)
            for c, _ in els[1:]:
                area |= c.area
            cover = Cover({}, "annotation", first.colour, area, "".join(ch for _, _, ch, _ in hit),
                          [r for _, _, _, r in hit], _seqnos=sorted({s for _, s, _, _ in hit}), _hit=hit)
            plan = self._plan(cover, els[0][1])
            cover.notes = ["annotation"] + [n for n in cover.notes if n not in ("form", "form_text", "shared_form")]
            out.append((an, cover, plan))
        return out

    def apply(self, cover: Cover, keep, keep_key) -> pymupdf.Rect:
        plan: _Plan = cover._plan
        if plan.annot is not None:
            return _flatten(self.doc, self.page, plan, keep, keep_key)
        w = self.w
        data = w.streams[plan.stream]
        out = data[:plan.insert_at] + plan.insert + data[plan.insert_at:plan.blank[0]] \
            + b" " * (plan.blank[1] - plan.blank[0]) + data[plan.blank[1]:]
        if plan.stream == PAGE:
            for x in w.page_xrefs:
                keep(x)
            self.doc.update_stream(w.page_xrefs[0], out)
            for x in w.page_xrefs[1:]:
                self.doc.update_stream(x, b"")
        else:
            keep(plan.stream)
            self.doc.update_stream(plan.stream, out)
        return plan.area


def _xobject_name(doc, res, ap: int) -> str:
    """A name for ``ap`` among the XObjects of ``res``: free, or already naming it."""
    rx, pre = res
    base = name = f"RGA{ap}"
    i = 1
    while True:
        t, v = doc.xref_get_key(rx, f"{pre}XObject/{name}")
        if t == "null" or (t == "xref" and int(v.split()[0]) == ap):
            return name
        i += 1
        name = f"{base}_{i}"


def _add_xobject(doc, res, name: str, ap: int) -> None:
    rx, pre = res
    t, v = doc.xref_get_key(rx, pre + "XObject")
    if t == "xref":
        doc.xref_set_key(int(v.split()[0]), name, f"{ap} 0 R")
    elif t == "dict":
        doc.xref_set_key(rx, f"{pre}XObject/{name}", f"{ap} 0 R")
    else:
        doc.xref_set_key(rx, pre + "XObject", f"<< /{name} {ap} 0 R >>")


def _annot_covers(doc, pno: int, annots: list[_Annot]) -> list[Cover]:
    """What each of ``annots`` hides, looked at in a scratch copy of the page
    with every annotation hidden and these drawn into it after its content."""
    page = doc[pno]
    res = _res(doc, page.xref, page=True)
    if res is None:
        return []
    names = [_xobject_name(doc, res, a.ap) for a in annots]
    tmp = pymupdf.open()
    try:
        tmp.insert_pdf(doc, from_page=pno, to_page=pno, links=False, widgets=False)
        tp = tmp[0]
        mine = [x for x, t, _ in page.annot_xrefs() if t not in _NOT_ANNOTS]
        theirs = [x for x, t, _ in tp.annot_xrefs() if t not in _NOT_ANNOTS]
        if len(mine) != len(theirs) or any(doc.xref_get_key(a, "Subtype") != tmp.xref_get_key(b, "Subtype")
                                           for a, b in zip(mine, theirs)):
            return []
        to_tmp = dict(zip(mine, theirs))
        for x, _, _ in tp.annot_xrefs():
            ft, fv = tmp.xref_get_key(x, "F")
            tmp.xref_set_key(x, "F", str((int(fv) if ft == "int" else 0) | F_HIDDEN))
        limit = len(tp.get_bboxlog())
        tres = _res(tmp, tp.xref, page=True)
        xs = tp.get_contents()
        if tres is None or not xs:
            return []
        wrap = bytearray()
        for a, name in zip(annots, names):
            tap = _appearance(tmp, to_tmp[a.xref])
            if not tap:
                return []
            if tmp.xref_get_key(tap, "Subtype")[0] == "null":
                tmp.xref_set_key(tap, "Subtype", "/Form")
            _add_xobject(tmp, tres, name, tap)
            m = a.matrix
            wrap += (f"\n/Artifact BMC q {m.a:.6f} 0 0 {m.d:.6f} {m.e:.4f} {m.f:.4f} cm /{name} Do Q EMC"
                     .encode())
        base = b"q\n" + b"\n".join(tmp.xref_stream(x) or b"" for x in xs) + b"\nQ"
        tmp.update_stream(xs[0], base + bytes(wrap) + b"\n")
        for x in xs[1:]:
            tmp.update_stream(x, b"")
        sub = _Analysis(tmp, 0, limit=limit)
        found = sub._by_annotation(annots, len(base))
    finally:
        tmp.close()
    out, seen = [], {}
    for (a, cover, plan), name in ((f, names[annots.index(f[0])]) for f in found):
        own = doc.xref_stream(a.ap) or b""
        key = (a.subtype, hashlib.sha1(a.subtype.encode() + b"\0" + own).hexdigest(),
               tuple(round(v, 2) for v in a.rect))
        n = seen.get(key, 0)
        seen[key] = n + 1
        cover.target = {"stream": ANNOT, "kind": "annotation", "sha1": key[1], "bbox": list(key[2]), "n": n}
        if a.reason:
            cover.reason = a.reason
        elif isinstance(plan, str):
            cover.reason = plan
        elif plan.stream != PAGE or plan.insert_at < 2:
            cover.reason = "the annotation could not be placed before the text"
        else:
            # the scratch content starts with "q\n", which the real page does not have
            cover._plan = _Plan(PAGE, None, plan.insert_at - 2, plan.insert, plan.area, (a, name))
        out.append(cover)
    return out


def _flatten(doc, page, plan: _Plan, keep, keep_key) -> pymupdf.Rect:
    """Draw an annotation into the page before the text it hides, and hide it."""
    a, name = plan.annot
    xs = page.get_contents()
    data = b"\n".join(doc.xref_stream(x) or b"" for x in xs)
    out = data[:plan.insert_at] + plan.insert + data[plan.insert_at:]
    for x in xs:
        keep(x)
    doc.update_stream(xs[0], out)
    for x in xs[1:]:
        doc.update_stream(x, b"")
    if doc.xref_get_key(a.ap, "Subtype")[0] == "null":  # an appearance needs no /Subtype; a Do does
        doc.xref_set_key(a.ap, "Subtype", "/Form")
    _add_xobject(doc, _res(doc, page.xref, page=True), name, a.ap)
    keep_key(a.xref, "F")
    ft, fv = doc.xref_get_key(a.xref, "F")
    doc.xref_set_key(a.xref, "F", str((int(fv) if ft == "int" else 0) | F_HIDDEN))
    return plan.area


def match(covers: list[Cover], target: dict) -> Cover | None:
    """The cover ``target`` names; None if that drawing is gone or hides no text now."""
    for c in covers:
        t = c.target
        try:
            if (t["stream"] == target.get("stream") and t["kind"] == target.get("kind")
                    and t["sha1"] == target.get("sha1") and t["n"] == target.get("n", 0)
                    and len(target["bbox"]) == 4
                    and all(abs(a - float(b)) <= BBOX_TOLERANCE for a, b in zip(t["bbox"], target["bbox"]))):
                return c
        except (KeyError, TypeError, ValueError):
            return None
    return None


def find_covers(doc, pno: int) -> list[Cover]:
    """Every drawing on page ``pno`` that hides text drawn before it: images,
    shapes and lines in drawing order, then annotations. Each has a ``target``
    and, if it cannot be moved, the ``reason``."""
    return _Analysis(doc, pno).covers


def send_behind(doc, pno: int, target: dict, keep=lambda xref: None,
                keep_key=lambda xref, key: None) -> MoveOutcome:
    """Move the drawing ``target`` names behind the text it hides on page ``pno``.
    ``keep(xref)`` is called before a stream is first written, ``keep_key(xref,
    key)`` before an object's key is changed."""
    a = _Analysis(doc, pno)
    cover = a.find(target)
    if cover is None:
        return MoveOutcome("conflict", "the drawing is not on the page, or hides no text now")
    if cover.reason:
        return MoveOutcome("unsupported", cover.reason)
    return MoveOutcome("ok", area=a.apply(cover, keep, keep_key))
