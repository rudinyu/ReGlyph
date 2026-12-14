"""Send a drawing behind the text it covers (Word's "send behind text").

A PDF draws in the order of its content stream: what comes later covers what
came earlier. Text covered by an image or an opaque filled shape drawn after it
is still there (it can be selected and extracted) but cannot be seen. Moving
that drawing to just before the text it covers shows the text again and
leaves everything else as it was.

``find_covers`` lists, for one page, every image and opaque shape that hides
text drawn before it, and whether it can be moved. ``send_behind`` moves one
of them, named by the ``target`` that ``find_covers`` gave it.

How a move is made. The page is walked with its Form XObjects, so drawings
and text inside forms are found too, and matched with MuPDF's own drawing log
(``Page.get_bboxlog``), text trace and paths. The move happens in the one
stream that both the covered text and the drawing come from: the page's
content, or a form both sit in. On the drawing's side the thing moved is the
image or shape, or the form (in that stream) that draws it; on the text's side
it goes before the text object, or before the form that draws the text.

What moves is a unit: the outermost ``q ... Q`` / ``BDC ... EMC`` around the
drawing that holds nothing else that paints, so its tag (MCID), clip, colour
and ExtGState go with it; failing that the bare ``Do``, inline image, or path
with its painting operator. A shape's outline drawn as a path of its own in
the same ``q ... Q`` moves with it. The unit is blanked where it was (spaces,
same length) and a copy is inserted with a ``cm`` that gives it exactly the
transformation it had, plus the clip rectangles, ExtGStates, colours, line
style and optional-content (/OC) marking it was drawn under that the new place
lacks. Anything this cannot reproduce is refused with a reason; nothing is
guessed.

The page's content streams are written back joined into the first one (the
others emptied); a form is written back in place. ``keep`` is called with each
stream's xref before it is first written, so the caller can restore it.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field

import pymupdf

from .content_stream import tokenize

_I = pymupdf.Matrix(1, 0, 0, 1, 0, 0)
FILLS = {b"f", b"F", b"f*", b"B", b"B*", b"b", b"b*"}
STROKES = {b"S", b"s", b"B", b"B*", b"b", b"b*"}
PAINT = FILLS | STROKES
SHOW = {b"Tj", b"TJ", b"'", b'"'}
PATH_OPS = {b"m", b"l", b"c", b"v", b"y", b"h", b"re"}
DEVICE_FILL, DEVICE_STROKE = {b"rg", b"g", b"k"}, {b"RG", b"G", b"K"}
LINE = {b"w", b"J", b"j", b"M", b"d", b"ri", b"i"}
# Operators a unit may hold besides its one drawing: nothing else that paints.
HARMLESS = ({b"q", b"Q", b"cm", b"gs", b"W", b"W*", b"n", b"BDC", b"BMC", b"EMC", b"BX", b"EX", b"MP", b"DP",
             b"BI", b"ID", b"EI", b"Do", b"cs", b"sc", b"scn", b"CS", b"SC", b"SCN"}
            | PATH_OPS | PAINT | DEVICE_FILL | DEVICE_STROKE | LINE)
PAGE = "page"
MAX_FORM_DEPTH = 12
IMAGE_KINDS = ("image", "imagemask", "inline")
IMAGE_LOG = ("fill-image", "fill-imgmask")
COVERED_SHARE = 0.6  # share of a character's box a drawing must hide
OPAQUE = 0.99  # fill opacity from which a shape hides what is under it
BBOX_TOLERANCE = 0.05  # pt, when a target's box is compared on replay


@dataclass
class GState:
    """The parts of the graphics state a moved drawing must keep."""
    ctm: pymupdf.Matrix = field(default_factory=lambda: pymupdf.Matrix(_I))
    clips: tuple = ()  # each ("rect" | "complex", points in user space)
    gs: tuple = ()  # ExtGState names set, in order
    fill: tuple = (b"",)  # operators setting the fill colour (space, then colour)
    stroke: tuple = (b"",)
    line: tuple = ()  # (operator, bytes): the last setting of each line parameter


def _snap(st: GState) -> GState:
    return GState(pymupdf.Matrix(st.ctm), st.clips, st.gs, st.fill, st.stroke, st.line)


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
    mu_any: pymupdf.Rect | None = None  # a path's box, MuPDF page space
    mu_rect: pymupdf.Rect | None = None  # a filled path's box as MuPDF logged it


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


def _nums(ops) -> list[float] | None:
    out = []
    for t in ops:
        try:
            out.append(float(t.value))
        except (ValueError, AttributeError):
            return None
    return out


def _matrix(doc, xref: int) -> pymupdf.Matrix:
    m = doc.xref_get_key(xref, "Matrix")[1]
    try:
        return pymupdf.Matrix(*[float(v) for v in m.strip("[]").split()]) if m.startswith("[") \
            else pymupdf.Matrix(_I)
    except (TypeError, ValueError):
        return pymupdf.Matrix(_I)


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


class _Walker:
    """Walks a page and its forms in drawing order."""

    def __init__(self, doc, page):
        self.doc = doc
        self.draws: list[_Draw] = []
        self.shows: list[_Show] = []
        self.streams: dict = {}
        self.form_box: dict[int, tuple] = {}
        self.notes: list[str] = []
        self.page_xrefs = page.get_contents()
        data = b"\n".join(doc.xref_stream(x) or b"" for x in self.page_xrefs)
        self.streams[PAGE] = data
        self._walk(data, PAGE, _page_xobjects(doc, page), GState(), (), 0)

    def _walk(self, data: bytes, sid, xobjects: dict, st0: GState, chain: tuple, depth: int) -> None:
        st = st0
        stack: list[GState] = []
        marked: list[_Mark] = []
        cont: list[_Container] = []
        path: list = []
        path_start = None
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
                st.gs = st.gs + (args[-1].value.decode("latin-1"),)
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
                elif op != b"h":
                    path.append(("complex", [pymupdf.Point(v[i], v[i + 1]) * st.ctm
                                             for i in range(0, len(v) - 1, 2)]))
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
                              pts=[q for _, pts in path for q in pts]))
                if clip is not None:
                    st.clips = st.clips + (clip,)
                clip_pending = False
                path, path_start = [], None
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
                    self._enter_form(x, len(draws) - 1, st, xobjects, chain, depth)
            elif op == b"BI":
                bi_start = start

    def _enter_form(self, x: int, index: int, st: GState, xobjects: dict, chain: tuple, depth: int) -> None:
        if depth >= MAX_FORM_DEPTH or index in chain:
            self.notes.append(f"forms nested deeper than {MAX_FORM_DEPTH}")
            return
        fst = _snap(st)
        fst.ctm = _matrix(self.doc, x) * st.ctm
        bb = self.doc.xref_get_key(x, "BBox")[1]
        try:
            x0, y0, x1, y1 = [float(v) for v in bb.strip("[]").split()]
        except ValueError:
            x0 = y0 = x1 = y1 = None
        if x0 is not None:
            pts = [pymupdf.Point(x0, y0), pymupdf.Point(x1, y0), pymupdf.Point(x1, y1), pymupdf.Point(x0, y1)]
            fst.clips = fst.clips + (("rect", [p * fst.ctm for p in pts]),)
            self.form_box[index] = (x0, y0, x1, y1)
        if x not in self.streams:
            self.streams[x] = self.doc.xref_stream(x) or b""
        self._walk(self.streams[x], x, _xobjects(self.doc, x, xobjects), fst, chain + (index,), depth + 1)


@dataclass
class Cover:
    """A drawing that hides text drawn before it."""
    target: dict  # names the drawing for ``send_behind`` (also after other edits)
    kind: str  # "image" | "shape"
    colour: tuple | None  # a shape's fill, RGB 0..1
    area: pymupdf.Rect  # what the drawing covers, MuPDF page space
    text: str  # the hidden characters, in drawing order
    char_rects: list  # their boxes, MuPDF page space
    reason: str = ""  # why it cannot be moved; "" if it can
    notes: list = field(default_factory=list)  # what else changes when it moves
    _seqnos: list = field(default_factory=list, repr=False)
    _plan: object = field(default=None, repr=False)


@dataclass
class _Plan:
    stream: object
    blank: tuple[int, int]
    insert_at: int
    insert: bytes
    area: pymupdf.Rect  # what changes on the page, MuPDF page space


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


def may_cover(page) -> bool:
    """Cheap test from MuPDF's log alone: is any text overlapped by an image or a
    filled path drawn after it? False means ``find_covers`` would find nothing."""
    chars = _chars(page)
    if not chars:
        return False
    first = min(s for s, _, _ in chars)
    for i, (kind, bb) in enumerate(page.get_bboxlog()):
        if i > first and (kind in IMAGE_LOG or kind == "fill-path"):
            b = pymupdf.Rect(bb)
            if any(s < i and (r & b).get_area() >= COVERED_SHARE * r.get_area() for s, _, r in chars):
                return True
    return False


def _shape(drawing) -> list[list[pymupdf.Point]]:
    """Subpaths of a ``get_drawings`` path as point lists (curves flattened)."""
    subs, cur = [], None
    for it in drawing["items"]:
        if it[0] == "re":
            r = pymupdf.Rect(it[1])
            subs.append([r.tl, r.tr, r.br, r.bl])
            cur = None
        elif it[0] == "qu":
            q = it[1]
            subs.append([q.ul, q.ur, q.lr, q.ll])
            cur = None
        elif it[0] in ("l", "c"):
            p0 = pymupdf.Point(it[1])
            if cur is None or abs(cur[-1] - p0) > 1e-3:
                cur = [p0]
                subs.append(cur)
            if it[0] == "l":
                cur.append(pymupdf.Point(it[2]))
            else:
                a, b, c, d = (pymupdf.Point(p) for p in it[1:5])
                for k in range(1, 9):
                    t = k / 8
                    u = 1 - t
                    cur.append(a * (u ** 3) + b * (3 * u * u * t) + c * (3 * u * t * t) + d * (t ** 3))
    return subs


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


def _covered_share(r: pymupdf.Rect, subs, even_odd: bool, clip: pymupdf.Rect) -> float:
    pts = [pymupdf.Point(r.x0 + r.width * (i + 0.5) / 5, r.y0 + r.height * (j + 0.5) / 3)
           for i in range(5) for j in range(3)]
    return sum(1 for p in pts if p in clip and _inside(p, subs, even_odd)) / len(pts)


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


class _Analysis:
    """One look at a page: its drawings, the text each hides, and how to move it."""

    def __init__(self, doc, pno: int):
        self.doc = doc
        self.page = page = doc[pno]
        self.covers: list[Cover] = []
        self._draw_of: list[_Draw] = []
        self.w = None
        if not may_cover(page):
            return
        self.w = w = _Walker(doc, page)
        self.pdf2mu = page.transformation_matrix
        self.mu2pdf = ~self.pdf2mu
        log = page.get_bboxlog()
        chars = _chars(page)
        cands = []  # (draw, log index, kind, colour, subpaths, even_odd)
        imgs = [d for d in w.draws if d.kind in IMAGE_KINDS]
        img_log = [i for i, (k, _) in enumerate(log) if k in IMAGE_LOG]
        if len(imgs) == len(img_log):  # the k-th image drawn is the k-th image logged
            cands += [(d, i, "image", None, None, None) for d, i in zip(imgs, img_log)]
        self._match_paths(log, cands)
        # A character drawn again later at the same place is not hidden.
        last: dict = {}
        for sq, ch, r in chars:
            key = (ch, round(r.x0 * 2), round(r.y0 * 2))
            last[key] = max(last.get(key, -1), sq)

        def hidden(sq, ch, r, li):
            return last.get((ch, round(r.x0 * 2), round(r.y0 * 2)), -1) < li

        seen: dict = {}
        for d, li, kind, colour, subs, eo in cands:
            area = self._visible(d)
            if kind == "image":
                hit = [(s, ch, r) for s, ch, r in chars if s < li and hidden(s, ch, r, li)
                       and (r & area).get_area() >= COVERED_SHARE * r.get_area()]
            else:
                hit = [(s, ch, r) for s, ch, r in chars if s < li and r.intersects(area) and hidden(s, ch, r, li)
                       and _covered_share(r, subs, eo, area) >= COVERED_SHARE]
            if not hit:
                continue
            target = self._fingerprint(d, "image" if kind == "image" else "shape", seen)
            cover = Cover(target, "image" if kind == "image" else "shape", colour, area,
                          "".join(ch for _, ch, _ in hit), [r for _, _, r in hit],
                          _seqnos=sorted({s for s, _, _ in hit}))
            self.covers.append(cover)
            self._draw_of.append(d)
        for c, d in zip(self.covers, self._draw_of):
            plan = self._plan(c, d)
            if isinstance(plan, str):
                c.reason = plan
            else:
                c._plan = plan

    def _match_paths(self, log, cands) -> None:
        """Pair each filled path with MuPDF's fill entry of the same box, in order;
        a path MuPDF did not log (or the other way round) is skipped."""
        paths = [d for d in self.w.draws if d.kind == "path"]
        for d in paths:
            if d.pts:
                d.mu_any = pymupdf.Rect(min(p.x for p in d.pts), min(p.y for p in d.pts),
                                        max(p.x for p in d.pts), max(p.y for p in d.pts)) * self.pdf2mu
        mine = [d for d in paths if d.name.encode() in FILLS and d.mu_any is not None]
        fills = [i for i, (k, _) in enumerate(log) if k == "fill-path"]
        if not mine or not fills:
            return
        drawings = {dr["seqno"]: dr for dr in self.page.get_drawings()}
        j = 0
        for d in mine:
            k = next((k for k in range(j, min(j + 200, len(fills)))
                      if all(abs(u - v) <= 1.0 for u, v in zip(d.mu_any, pymupdf.Rect(log[fills[k]][1])))), None)
            if k is None:
                continue
            i, j = fills[k], k + 1
            dr = drawings.get(i)
            if dr is None or dr.get("fill") is None:
                continue
            if (dr.get("fill_opacity") or 1.0) < OPAQUE:
                continue  # text shows through it
            d.mu_rect = pymupdf.Rect(dr["rect"])
            cands.append((d, i, "shape", tuple(round(c, 4) for c in dr["fill"]), _shape(dr),
                          bool(dr.get("even_odd"))))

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
            return "the shape is also a clipping path"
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
                    obj = _Draw("path", obj.name, 0, obj.stream, obj.chain, obj.own, (g0, g1), place,
                                obj.in_text, obj.draw_st, True, mu_any=near, mu_rect=near)
                    if len(members) > 1:
                        cover.notes.append("outline")
                    break
            else:
                if obj.sets_clip:
                    return "the shape is also a clipping path"
        if obj.in_text:
            return f"the {what} is drawn inside a text object"
        base = min((p[2] for p in places), key=lambda p: p.offset)
        unit_marks = {m.offset for m in obj.at.marked}
        own = [m for m in base.marked if m.offset not in unit_marks and not m.in_text]
        tgt = _Place(own[0].offset, own[0].st, own[0].outer) if own else base
        if tgt.offset > obj.unit[0]:
            return f"the hidden text is drawn after the {what}"
        a, b = obj.at.st, tgt.st
        if not _prefix(b.clips, a.clips):
            return f"the {what} would lose or gain a clip at the new place"
        if any(c[0] == "complex" for c in a.clips[len(b.clips):]):
            return f"the {what} is clipped by a path that is not a rectangle"
        if not _prefix(b.gs, a.gs):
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
        for clip in a.clips[len(b.clips):]:
            ins += _poly(clip[1], inv)
        for g in a.gs[len(b.gs):]:
            ins += f"/{g} gs\n".encode()
        # Colours and line style differ only if set after the new place, in this
        # same stream, so their resource names are valid there.
        if a.fill != b.fill:
            ins += b" ".join(a.fill) + b"\n"
        if a.stroke != b.stroke:
            ins += b" ".join(a.stroke) + b"\n"
        for op_raw in a.line:
            if op_raw not in b.line:
                ins += op_raw[1] + b"\n"
        m = a.ctm * inv
        if m != _I:
            ins += f"{m.a:.6f} {m.b:.6f} {m.c:.6f} {m.d:.6f} {m.e:.4f} {m.f:.4f} cm\n".encode()
        ins += w.streams[sid][obj.unit[0]:obj.unit[1]] + b"\n" + b"EMC\n" * len(oc) + b"Q\n"
        area = self._visible(obj) | cover.area
        for r in cover.char_rects:
            area |= r
        return _Plan(sid, obj.unit, tgt.offset, bytes(ins), area)

    def apply(self, cover: Cover, keep) -> pymupdf.Rect:
        plan: _Plan = cover._plan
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
    """Every image and opaque shape on page ``pno`` that hides text drawn before
    it, in drawing order, each with a ``target`` and, if it cannot be moved,
    the ``reason``."""
    return _Analysis(doc, pno).covers


def send_behind(doc, pno: int, target: dict, keep=lambda xref: None) -> MoveOutcome:
    """Move the drawing ``target`` names behind the text it hides on page ``pno``.
    ``keep(xref)`` is called before a stream is first written."""
    a = _Analysis(doc, pno)
    cover = a.find(target)
    if cover is None:
        return MoveOutcome("conflict", "the drawing is not on the page, or hides no text now")
    if cover.reason:
        return MoveOutcome("unsupported", cover.reason)
    return MoveOutcome("ok", area=a.apply(cover, keep))
