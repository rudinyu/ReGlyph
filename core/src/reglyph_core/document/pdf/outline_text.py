"""Text that a page draws as shapes ("converted to outlines").

Such text has no characters and no font: each glyph is a filled path. A line
of it is read by OCR; this module finds the shapes the line consists of, pairs
them with the characters read, and writes a new text by working on the shapes:

* shapes of characters that stay keep their bytes; those that move are drawn
  again at their new place with the same path, colour and clip;
* a character the line already shows is a copy of that shape;
* any other comes from the installed font whose outlines measure most like the
  line's (``fit_face``): its size, width and spacing are taken from the shapes.

A shape is taken out of its path and drawn anew right after it, inside
``q ... Q``, so the graphics state is the one the original had. Everything is
worked out in the line's own frame: ``s`` along the line, ``t`` up from its
lower edge, in points of PDF user space.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from functools import lru_cache
from statistics import median

import pymupdf

from .content_stream import PATH, PATH_END, Look, _LookTracker, _num, tokenize

MAX_SHAPES = 200_000  # of a page; a map or a drawing with more is not searched
OVERLAP = 0.45  # parts that share this much of the narrower one's width are one character ("i", "%", "=")
GOOD_FIT = 0.05  # a face that measures within this share of the line height is the line's own, or as good


class OutlineError(Exception):
    """The line cannot be edited as shapes; the message says why."""


NO_SHAPES = "there are no shapes under this line"
NOT_APART = "the characters of this line cannot be told apart in its shapes"


@dataclass
class Shape:
    """One subpath."""

    paint: int  # index of the paint operator
    start: int  # bytes of its operators in the stream
    end: int
    points: list[tuple[bytes, tuple[float, ...]]]  # operators and operands, in the operator's own space
    box: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)  # in the line's frame


@dataclass
class Paint:
    """One path-painting operator with its path."""

    stream: int
    start: int
    end: int
    op: bytes
    look: Look
    shapes: list[Shape] = field(default_factory=list)


def _cubic_range(p0: float, p1: float, p2: float, p3: float) -> tuple[float, float]:
    vals = [p0, p3]
    a, b, c = -p0 + 3 * p1 - 3 * p2 + p3, 2 * (p0 - 2 * p1 + p2), p1 - p0
    if abs(a) > 1e-12:
        d = b * b - 4 * a * c
        roots = [(-b + r) / (2 * a) for r in (math.sqrt(d), -math.sqrt(d))] if d >= 0 else []
    else:
        roots = [-c / b] if abs(b) > 1e-12 else []
    for t in roots:
        if 0 < t < 1:
            u = 1 - t
            vals.append(u * u * u * p0 + 3 * u * u * t * p1 + 3 * u * t * t * p2 + t * t * t * p3)
    return min(vals), max(vals)


def bounds(points, m: pymupdf.Matrix) -> tuple[float, float, float, float]:
    """The exact box of a path after ``m``."""
    xs: list[float] = []
    ys: list[float] = []
    cur = (0.0, 0.0)

    def at(x: float, y: float) -> tuple[float, float]:
        return x * m.a + y * m.c + m.e, x * m.b + y * m.d + m.f

    for op, n in points:
        if op == b"re":
            x, y, w, h = n
            for p in (at(x, y), at(x + w, y), at(x + w, y + h), at(x, y + h)):
                xs.append(p[0])
                ys.append(p[1])
            cur = at(x, y)
        elif op in (b"m", b"l"):
            cur = at(*n)
            xs.append(cur[0])
            ys.append(cur[1])
        elif op in (b"c", b"v", b"y"):
            p = [at(n[i], n[i + 1]) for i in range(0, len(n), 2)]
            ctrl = {b"c": p, b"v": [cur, *p], b"y": [*p, p[-1]]}[op]
            for k, out in ((0, xs), (1, ys)):
                out += _cubic_range(cur[k], ctrl[0][k], ctrl[1][k], ctrl[2][k])
            cur = ctrl[2]
    return (min(xs), min(ys), max(xs), max(ys)) if xs else (0.0, 0.0, 0.0, 0.0)


COUNT = {b"m": 2, b"l": 2, b"c": 6, b"v": 4, b"y": 4, b"h": 0, b"re": 4}


def read_paints(streams: list[bytes]) -> list[Paint]:
    """Every path the page's own streams paint. Paths that also set a clip are left out."""
    out: list[Paint] = []
    look = _LookTracker()
    total = 0
    for si, data in enumerate(streams):
        look.path_from = look.clipping = None
        operands: list = []
        depth, lead, begun = 0, 0, None
        shapes: list[Shape] = []
        clips = broken = False
        for tok in tokenize(data):
            if tok.kind == "[":
                depth += 1
                continue
            if tok.kind == "]":
                depth = max(0, depth - 1)
                operands.append(("array", tok.start, tok.end, []))
                continue
            if depth:
                continue
            if tok.kind != "op":
                operands.append(tok)
                continue
            op = tok.value
            look.step(op, operands, data, lead, tok.start)
            if op in PATH:
                nums = [_num(t) for t in operands[-COUNT[op]:]] if COUNT[op] else []
                if len(nums) != COUNT[op] or None in nums:
                    broken = True
                else:
                    if begun is None:
                        begun = lead
                    if op in (b"m", b"re") or not shapes:
                        shapes.append(Shape(len(out), lead, tok.end, []))
                    shapes[-1].points.append((op, tuple(nums)))
                    shapes[-1].end = tok.end
            elif op in (b"W", b"W*"):
                clips = True
            elif op in PATH_END:
                if op != b"n" and begun is not None and not clips and not broken:
                    total += len(shapes)
                    if total > MAX_SHAPES:
                        raise OutlineError("the page has too many shapes to look for text in them")
                    out.append(Paint(si, begun, tok.end, op, look.now, shapes))
                shapes, begun, clips, broken = [], None, False, False
            operands.clear()
            lead = tok.end
    return out


def line_frame(quad) -> tuple[pymupdf.Matrix, float, float]:
    """User space -> the line's frame, with the line's length and height. A line
    OCR sees leaning by a degree or so is taken as level."""
    tl, tr, _br, bl = [tuple(p) for p in quad]
    angle = math.atan2(tr[1] - tl[1], tr[0] - tl[0])
    level = round(angle / (math.pi / 2)) * math.pi / 2
    if abs(angle - level) < math.radians(1.5):
        angle = level
    ux, uy = math.cos(angle), math.sin(angle)
    vx, vy = -uy, ux
    pts = [(p[0] * ux + p[1] * uy, p[0] * vx + p[1] * vy) for p in quad]
    s0, t0 = min(p[0] for p in pts), min(p[1] for p in pts)
    if (tl[0] - bl[0]) * vx + (tl[1] - bl[1]) * vy <= 0:
        raise OutlineError("mirrored text drawn as shapes cannot be edited")
    return (pymupdf.Matrix(ux, vx, uy, vy, -s0, -t0), max(p[0] for p in pts) - s0, max(p[1] for p in pts) - t0)


def _matrix(look: Look) -> pymupdf.Matrix:
    return pymupdf.Matrix(*look.ctm)


@dataclass
class Glyph:
    """The shapes of one character."""

    char: str
    shapes: list[Shape]

    @property
    def box(self) -> tuple[float, float, float, float]:
        b = [s.box for s in self.shapes]
        return min(v[0] for v in b), min(v[1] for v in b), max(v[2] for v in b), max(v[3] for v in b)


def _pair(shapes: list[Shape], chars: list[tuple[str, float]], h: float) -> list[Glyph]:
    """The shapes of each character: ``chars`` are the characters read and the
    middle of each, in order. The recogniser's places are rough, so the order
    and the distances decide together."""
    blobs: list[list[Shape]] = []
    for s in sorted(shapes, key=lambda v: (v.box[0], v.box[2])):
        if blobs:
            a0, a1 = min(v.box[0] for v in blobs[-1]), max(v.box[2] for v in blobs[-1])
            shared = min(a1, s.box[2]) - max(a0, s.box[0])
            if shared > OVERLAP * max(1e-6, min(a1 - a0, s.box[2] - s.box[0])):
                blobs[-1].append(s)
                continue
        blobs.append([s])
    n, m = len(chars), len(blobs)
    if m < n or m > 6 * n:
        raise OutlineError(NOT_APART)
    left = [min(v.box[0] for v in b) for b in blobs]
    right = [max(v.box[2] for v in b) for b in blobs]
    inf = float("inf")
    best = [[inf] * (m + 1) for _ in range(n + 1)]
    back = [[0] * (m + 1) for _ in range(n + 1)]
    best[0][0] = 0.0
    for i, (_, mid) in enumerate(chars):
        for j in range(i, m):
            if best[i][j] == inf:
                continue
            for k in range(j + 1, min(m - (n - i - 1), j + 6) + 1):
                w = right[k - 1] - left[j]
                cost = abs((left[j] + right[k - 1]) / 2 - mid) / h + (max(0.0, w / h - 1.15) * 5)
                if best[i][j] + cost < best[i + 1][k]:
                    best[i + 1][k], back[i + 1][k] = best[i][j] + cost, j
    if best[n][m] / n > 0.6:
        raise OutlineError(NOT_APART)
    cuts = [m]
    for i in range(n, 0, -1):
        cuts.append(back[i][cuts[-1]])
    cuts.reverse()
    return [Glyph(c, [s for b in blobs[cuts[i]:cuts[i + 1]] for s in b]) for i, (c, _) in enumerate(chars)]


# ---------------------------------------------------------------- the font


@lru_cache(maxsize=24)
def _font(path: str, index: int):
    from fontTools.ttLib import TTFont

    f = TTFont(path, fontNumber=index, lazy=True)
    return f, f.getBestCmap() or {}, f.getGlyphSet(), 1 / f["head"].unitsPerEm


@lru_cache(maxsize=4096)
def font_glyph(path: str, index: int, char: str):
    """(advance, box, path operators) of a character in em, or None."""
    from fontTools.pens.basePen import decomposeQuadraticSegment
    from fontTools.pens.recordingPen import DecomposingRecordingPen

    _f, cmap, glyphs, k = _font(path, index)
    name = cmap.get(ord(char))
    if name is None:
        return None
    pen = DecomposingRecordingPen(glyphs)
    glyphs[name].draw(pen)
    out: list[tuple[bytes, tuple[float, ...]]] = []
    cur = (0.0, 0.0)

    def quad(c, p):
        nonlocal cur
        a = (cur[0] + 2 / 3 * (c[0] - cur[0]), cur[1] + 2 / 3 * (c[1] - cur[1]))
        b = (p[0] + 2 / 3 * (c[0] - p[0]), p[1] + 2 / 3 * (c[1] - p[1]))
        out.append((b"c", (*a, *b, *p)))
        cur = p

    for op, args in pen.value:
        if op == "moveTo":
            cur = args[0]
            out.append((b"m", tuple(cur)))
        elif op == "lineTo":
            cur = args[0]
            out.append((b"l", tuple(cur)))
        elif op == "curveTo" and len(args) == 3:
            cur = args[2]
            out.append((b"c", (*args[0], *args[1], *args[2])))
        elif op == "qCurveTo":
            if args[-1] is None:  # a TrueType contour without a point on the curve
                pts = list(args[:-1])
                cur = ((pts[-1][0] + pts[0][0]) / 2, (pts[-1][1] + pts[0][1]) / 2)
                out.append((b"m", tuple(cur)))
                args = (*pts, cur)
            for c, p in decomposeQuadraticSegment(args):
                quad(c, p)
        elif op == "closePath":
            out.append((b"h", ()))
    path_ = [(op, tuple(v * k for v in n)) for op, n in out]
    return glyphs[name].width * k, bounds(path_, pymupdf.Matrix(1, 0, 0, 1, 0, 0)), path_


@dataclass(frozen=True)
class Face:
    path: str
    index: int
    name: str = ""


@dataclass
class Fit:
    face: Face
    kx: float  # points per em along the line, and across
    ky: float
    base: float  # t of the baseline
    tracking: float  # extra distance between characters
    error: float  # how far the boxes are off, as a share of the line height

    def glyph(self, c: str):
        return font_glyph(self.face.path, self.face.index, c)

    def advance(self, c: str) -> float:
        g = self.glyph(" " if c.isspace() else c)
        return (g[0] if g else 0.28) * self.kx + self.tracking


def fit_face(glyphs: list[Glyph | None], faces: list[Face], h: float) -> Fit | None:
    """The face whose outlines measure most like the line's. ``glyphs``: one per
    character of the line, None for blanks."""
    best: Fit | None = None
    real = [g for g in glyphs if g is not None]
    for face in faces:
        try:
            own = [(g.box, font_glyph(face.path, face.index, g.char)) for g in real]
        except Exception:  # noqa: BLE001  a damaged font file: fontTools raises several types
            continue
        own = [(b, f) for b, f in own if f is not None and f[2]]
        if len(own) < max(1, 0.6 * len(real)):
            continue
        tall = [(b, f) for b, f in own if f[1][3] - f[1][1] > 0.3] or own
        ky = median((b[3] - b[1]) / max(1e-6, f[1][3] - f[1][1]) for b, f in tall)
        wide = [(b, f) for b, f in own if f[1][2] - f[1][0] > 0.2] or own
        kx = median((b[2] - b[0]) / max(1e-6, f[1][2] - f[1][0]) for b, f in wide)
        base = median(b[1] - ky * f[1][1] for b, f in own)
        off = [abs(b[2] - b[0] - kx * (f[1][2] - f[1][0])) + abs(b[3] - base - ky * f[1][3])
               + abs(b[1] - base - ky * f[1][1]) for b, f in own]
        steps = []
        for a, b in zip(glyphs, glyphs[1:]):
            if a is None or b is None:
                continue
            fa, fb = font_glyph(face.path, face.index, a.char), font_glyph(face.path, face.index, b.char)
            if fa and fb:
                steps.append((b.box[0] - kx * fb[1][0]) - (a.box[0] - kx * fa[1][0]) - kx * fa[0])
        tracking = median(steps) if steps else 0.0
        uneven = sum(abs(v - tracking) for v in steps) / len(steps) if steps else 0.0
        fit = Fit(face, kx, ky, base, tracking, (sum(off) / len(off) + uneven) / h)
        if best is None or fit.error < best.error - 1e-4:
            best = fit
    return best


# ---------------------------------------------------------------- the edit


@dataclass
class OutlineOutcome:
    status: str  # ok | overflow
    detail: str = ""
    overflow_pt: float = 0.0
    copied: int = 0  # characters drawn with a shape of the line itself
    rect: tuple[float, float, float, float] | None = None  # user space: what changed
    face: Face | None = None
    fit_error: float = 0.0
    width_delta_pt: float = 0.0  # how much longer the new text is
    in_cell: bool = False  # with an overflow: it is the side of its table cell the text would go over


@dataclass
class Line:
    """A line of shapes, ready to be edited."""

    paints: list[Paint]
    frame: pymupdf.Matrix  # user space -> line
    length: float
    height: float
    text: str
    glyphs: list[Glyph | None]  # per character of ``text``

    @property
    def box(self) -> tuple[float, float, float, float]:
        b = [g.box for g in self.glyphs if g is not None]
        return min(v[0] for v in b), min(v[1] for v in b), max(v[2] for v in b), max(v[3] for v in b)


def find_line(streams: list[bytes], quad, chars: list[tuple[str, list]]) -> Line:
    """The shapes of a recognised line. ``chars``: each character with its quad
    (user space). Raises ``OutlineError``."""
    frame, length, h = line_frame(quad)
    if h <= 0 or not any(not c.isspace() for c, _ in chars):
        raise OutlineError(NO_SHAPES)
    paints = read_paints(streams)
    found = []
    for p in paints:
        m = _matrix(p.look) * frame
        for s in p.shapes:
            s.box = b = bounds(s.points, m)
            w, t = b[2] - b[0], b[3] - b[1]
            cs, ct = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
            if (-0.3 * h <= cs <= length + 0.3 * h and -0.1 * h <= ct <= 1.1 * h
                    and t <= 1.3 * h and w <= 1.6 * h and max(w, t) > 0.02 * h):
                found.append(s)
    if not found:
        raise OutlineError(NO_SHAPES)
    read = []
    for c, q in chars:
        if not c.isspace():
            mid = [pymupdf.Point(*p) * frame for p in q]
            read.append((c, sum(p.x for p in mid) / len(mid)))
    paired = iter(_pair(found, read, h))
    return Line(paints, frame, length, h, "".join(c for c, _ in chars),
                [None if c.isspace() else next(paired) for c, _ in chars])


def _num_text(v: float) -> bytes:
    s = f"{v:.6f}".rstrip("0").rstrip(".")
    return (s if s not in ("-0", "") else "0").encode()


def _path_text(points) -> bytes:
    return b" ".join(b" ".join([*(_num_text(v) for v in n), op]) for op, n in points)


def _cm(m: pymupdf.Matrix) -> bytes:
    return b" ".join(_num_text(v) for v in (m.a, m.b, m.c, m.d, m.e, m.f)) + b" cm"


NUMBER = re.compile(rb"[-+]?(?:\d+\.?\d*|\.\d+)")


def _clip_box(look: Look, frame: pymupdf.Matrix) -> tuple[float, float, float, float]:
    """The box (in the line's frame) that the clips in force leave."""
    out = (-1e9, -1e9, 1e9, 1e9)
    for ctm, path, _op in look.clip:
        points, nums = [], []
        for word in path.split():
            if word in COUNT:
                if len(nums) >= COUNT[word]:
                    points.append((word, tuple(nums[len(nums) - COUNT[word]:]) if COUNT[word] else ()))
                nums = []
            elif NUMBER.fullmatch(word):
                nums.append(float(word))
        if points:
            b = bounds(points, pymupdf.Matrix(*ctm) * frame)
            out = max(out[0], b[0]), max(out[1], b[1]), min(out[2], b[2]), min(out[3], b[3])
    return out


def edit_line(line: Line, new_text: str, layout: str, faces: list[Face], obstacles, allow_overflow: bool = False,
              scale: tuple[float, float] = (1.0, 1.0), move: tuple[float, float] = (0.0, 0.0),
              ) -> tuple[OutlineOutcome, list[tuple[int, int, int, bytes]]]:
    """The patches (stream, start, end, new bytes) that write ``new_text`` in
    place of the line. ``obstacles``: boxes (user space) of what else is on the
    page; ``scale`` (along, across) and ``move`` (in the line's frame) resize
    and move the line."""
    old, glyphs, h = line.text, line.glyphs, line.height
    if not new_text.strip():
        raise OutlineError("there is no new text")
    n = min(len(old), len(new_text))
    a = 0
    while a < n and old[a] == new_text[a]:
        a += 1
    z = 0
    while z < n - a and old[-1 - z] == new_text[-1 - z]:
        z += 1
    middle = new_text[a:len(new_text) - z]
    fit = fit_face(glyphs, faces, h)
    if fit is None:
        raise OutlineError("no installed font has the characters of this line")

    def origin(i: int) -> float:
        g = glyphs[i]
        f = fit.glyph(g.char)
        return g.box[0] - (f[1][0] * fit.kx if f else 0.0)

    def pen(i: int) -> float:
        """Where the character at ``i`` of the old text starts, or would."""
        if i < len(old) and glyphs[i] is not None:
            return origin(i)
        j = i - 1
        while j >= 0 and glyphs[j] is None:
            j -= 1
        if j < 0:
            k = next(k for k in range(i, len(old)) if glyphs[k] is not None)
            return origin(k) - (k - i) * fit.advance(" ")
        return origin(j) + fit.advance(old[j]) + (i - j - 1) * fit.advance(" ")

    # where everything goes, before the layout: (shapes or font path, x shift, char)
    own: dict[str, Glyph] = {}
    for g in glyphs:
        if g is not None:
            own.setdefault(g.char, g)
    at = pen(a)
    placed: list[tuple[str, float]] = []
    missing = []
    for c in middle:
        if not c.isspace():
            if c not in own and not ((f := fit.glyph(c)) and f[2]):
                missing.append(c)
            placed.append((c, at))
        at += fit.advance(c)
    if missing:
        raise OutlineError(f"no shape and no font for {''.join(dict.fromkeys(missing))}")
    delta = at - pen(len(old) - z)
    shift = 0.0  # of the prefix and the new characters; the suffix moves by shift + delta
    if layout == "align_right":
        shift = -delta
    elif layout == "align_center":
        shift = -delta / 2
    elif layout == "align_decimal":
        if "." in old[len(old) - z:]:
            shift = -delta
        elif "." in middle and "." in old[a:len(old) - z]:
            was = origin(a + old[a:len(old) - z].index("."))
            shift = was - placed[[c for c, _ in placed].index(".")][1]
        elif "." not in old[:a]:
            shift = -delta

    moves: list[tuple[Glyph, float, bool]] = []  # existing shapes: (glyph, shift, is a copy)
    drawn: list[tuple[str, float]] = []  # from the font: (char, origin)
    for i, g in enumerate(glyphs):
        if g is not None and (i < a or i >= len(old) - z):
            moves.append((g, shift if i < a else shift + delta, False))
    for c, x in placed:
        if c in own:
            g = own[c]
            f = fit.glyph(c)
            moves.append((g, x + shift + (f[1][0] * fit.kx if f else 0.0) - g.box[0], True))
        else:
            drawn.append((c, x + shift))
    copied = sum(1 for _, _, copy in moves if copy)

    # size and place of the whole line
    x0, _, x1, _ = line.box
    anchor = x1 if layout == "align_right" else x0
    placing = (pymupdf.Matrix(1, 0, 0, 1, -anchor, -fit.base) * pymupdf.Matrix(*_diag(scale))
               * pymupdf.Matrix(1, 0, 0, 1, anchor + move[0], fit.base + move[1]))
    styled = scale != (1.0, 1.0) or move != (0.0, 0.0)

    def moved(box, dx: float):
        b = pymupdf.Rect(box[0] + dx, box[1], box[2] + dx, box[3]) * placing
        return b.x0, b.y0, b.x1, b.y1

    boxes = [moved(g.box, dx) for g, dx, _ in moves]
    for c, x in drawn:
        f = fit.glyph(c)[1]
        boxes.append(moved((x + f[0] * fit.kx, fit.base + f[1] * fit.ky, x + f[2] * fit.kx, fit.base + f[3] * fit.ky), 0))
    new = min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)

    # ------------------------------------------------ is there room
    mine = {id(s) for g in glyphs if g is not None for s in g.shapes}
    band = fit.base + 0.1 * h, fit.base + 0.6 * h
    others = [s.box for p in line.paints for s in p.shapes if id(s) not in mine]
    for r in obstacles:
        b = pymupdf.Rect(r) * line.frame
        others.append((b.x0, b.y0, b.x1, b.y1))
    over = 0.0
    for b in others:
        if b[0] <= x0 + 0.1 * h and b[2] >= x1 - 0.1 * h:  # the ground the line stands on, or a rule along it
            if styled and (b[3] - b[1] > 0.1 * h or not new[1] < (b[1] + b[3]) / 2 < new[3]):
                continue
            if not styled:
                continue
        if styled:
            if b[0] < new[2] and b[2] > new[0] and b[1] < new[3] - 0.1 * h and b[3] > new[1] + 0.1 * h:
                over = max(over, min(new[2] - b[0], b[2] - new[0], new[3] - b[1], b[3] - new[1]))
        elif b[1] < band[1] and b[3] > band[0]:
            if b[0] >= x1 - 0.05 * h:
                over = max(over, new[2] - b[0])
            elif b[2] <= x0 + 0.05 * h:
                over = max(over, b[2] - new[0])
    out = OutlineOutcome("ok", copied=copied, face=fit.face, fit_error=fit.error, width_delta_pt=delta)
    page = pymupdf.Rect(obstacles.page) * line.frame
    over = max(over, new[2] - page.x1, page.x0 - new[0], new[3] - page.y1, page.y0 - new[1])
    if obstacles.cell is not None:
        c, old_box = pymupdf.Rect(obstacles.cell) * line.frame, line.box
        past = max(min(new[2] - old_box[2], new[2] - c.x1), min(old_box[0] - new[0], c.x0 - new[0]),
                   min(new[3] - old_box[3], new[3] - c.y1), min(old_box[1] - new[1], c.y0 - new[1]))
        # (the rule itself is a shape in the way, a little nearer than the middle of it)
        out.in_cell = past > max(over - 1.5, 0.5)
        over = max(over, past)
    if over > 0.5:
        out.overflow_pt = over
        if not allow_overflow:
            out.status, out.detail = "overflow", (f"the new text goes {over:.1f} pt over the side of its table cell"
                                                  if out.in_cell else
                                                  f"the new text needs {over:.1f} pt more than the free space")
            return out, []

    # ------------------------------------------------ write it
    back = ~line.frame
    gone: dict[int, set[int]] = {}  # paint -> shapes taken out (by their place in the path)
    extra: dict[int, list[bytes]] = {}
    number = {id(s): k for p in line.paints for k, s in enumerate(p.shapes)}

    def local(m: pymupdf.Matrix, p: Paint) -> pymupdf.Matrix:
        """A change in the line's frame, as one in the operator's own space."""
        ctm = _matrix(p.look)
        if abs(ctm.a * ctm.d - ctm.b * ctm.c) < 1e-12:
            raise OutlineError("the shapes are drawn with a scale of zero")
        return ctm * line.frame * m * back * ~ctm

    def inside(p: Paint, b) -> None:
        c = _clip_box(p.look, line.frame)
        if b[0] < c[0] - 0.5 or b[1] < c[1] - 0.5 or b[2] > c[2] + 0.5 or b[3] > c[3] + 0.5:
            raise OutlineError("the new text would be cut off: the page shows these shapes only within a frame")

    kept = {id(s) for g, dx, copy in moves if not copy and not styled and abs(dx) < 1e-6 for s in g.shapes}
    for g in glyphs:
        for s in (g.shapes if g is not None else ()):
            if id(s) not in kept:
                gone.setdefault(s.paint, set()).add(number[id(s)])
    for (g, dx, _copy), b in zip(moves, boxes):
        if not styled and abs(dx) < 1e-6 and id(g.shapes[0]) in kept:
            continue
        m = pymupdf.Matrix(1, 0, 0, 1, dx, 0) * placing
        by_paint: dict[int, list[Shape]] = {}
        for s in g.shapes:
            by_paint.setdefault(s.paint, []).append(s)
        for k, shapes in by_paint.items():
            p = line.paints[k]
            inside(p, b)
            path = _path_text([pt for s in shapes for pt in s.points])
            extra.setdefault(k, []).append(b"q " + _cm(local(m, p)) + b" " + path + b" " + p.op + b" Q")
    if drawn:
        i = next((i for i in range(a, len(old)) if glyphs[i] is not None),
                 next(i for i in range(len(old) - 1, -1, -1) if glyphs[i] is not None))
        host = line.paints[glyphs[i].shapes[0].paint]
        if host.op in (b"S", b"s"):
            raise OutlineError(f"no shape of the line to copy for {''.join(c for c, _ in drawn)}")
        for (c, x), b in zip(drawn, boxes[len(moves):]):
            inside(host, b)
            m = pymupdf.Matrix(fit.kx, 0, 0, fit.ky, x, fit.base) * placing * back * ~_matrix(host.look)
            extra.setdefault(glyphs[i].shapes[0].paint, []).append(
                b"q " + _cm(m) + b" " + _path_text(fit.glyph(c)[2]) + b" f Q")
    patches = []
    for k in gone.keys() | extra.keys():
        p = line.paints[k]
        left = [s for j, s in enumerate(p.shapes) if j not in gone.get(k, ())]
        patches.append((p, left, extra.get(k, [])))
    x = min(x0, new[0]), min(line.box[1], new[1]), max(x1, new[2]), max(line.box[3], new[3])
    r = pymupdf.Rect(x) * back
    out.rect = r.x0, r.y0, r.x1, r.y1
    return out, [(p.stream, p.start, p.end, [(s.start, s.end) for s in left], p.op, more) for p, left, more in patches]


def _diag(scale: tuple[float, float]) -> tuple[float, ...]:
    return scale[0], 0.0, 0.0, scale[1], 0.0, 0.0


class Obstacles(list):
    """Boxes of the page's other content (user space), with the page's own box and that of the
    table cell the text stands in."""

    def __init__(self, boxes, page, cell=None):
        super().__init__(boxes)
        self.page = page
        self.cell = cell


def write(streams: list[bytes], patches) -> dict[int, bytes]:
    """The changed streams."""
    out: dict[int, bytes] = {}
    for si in {p[0] for p in patches}:
        data = streams[si]
        for _, start, end, left, op, more in sorted((p for p in patches if p[0] == si), key=lambda p: p[1], reverse=True):
            parts = [streams[si][a:b].strip() for a, b in left] + ([op] if left else [])
            data = data[:start] + b" " + b" ".join([*parts, *more]) + b" " + data[end:]
        out[si] = data
    return out
