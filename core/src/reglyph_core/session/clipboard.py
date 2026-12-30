"""The clip tool beyond one scanned page: a part copied or cut from one page and
pasted on another, and parts of pages of PDF text copied, cut and erased.

A part of a scan copied on its own page stays a ``clip`` raster edit
(``render.raster_edit.paste_clip``), which reads the page's pixels as they are
when it is replayed. A part taken to another page, or from or to a page of PDF
text, is a picture of the part as the page shows it when it is pasted, kept in
the edit itself, so that changing the page it came from later does not change
it:

- on a scan (or a picture's own image) it is a ``piece`` raster edit: darker
  wins, as with a copy on its own page;
- on a page of PDF text it is a ``paste`` edit: an image with its paper
  transparent, drawn over the page's own content and under added text.

Taking off what lies over the text (``upper``: a stamp, a watermark, a picture) leaves the
text: on a scan the coloured ink is separated from the black print (``render.lift``); on a
page of PDF text, and for what is drawn over a scan, the comments, forms, pictures, coloured
lines and marks in the part are taken off as objects. It goes back by turning that edit
off, a seal only while nothing under it changed (``EditSession.set_enabled``; LOCKED, see
``render.locked``).

Erasing a part of a page of PDF text deletes the characters whose middle lies
in it (each run of them a PDF text edit that deletes it, the rest of its line
staying where it is) and fills the part of each picture in it like the paper
around it. Lines and shapes stay: a table keeps its rules. A cut is the paste
and the erasing of its own place, one edit to undo.

A searchable scan's invisible OCR text goes with its picture: the invisible
characters in a part pasted as pixels are drawn at the place it lands, still
invisible (``hidden``: a form made of the source page with only those
characters left), and those in a part cut or erased from a scan are deleted
(``hidden_drop``), so that search and copy find what the page now shows.

A scan with text, lines or other pictures drawn over it (text rebuilt over a
scan whose letters were taken off it, a signature put on) shows more than its
pixels. A part of a scan is pasted as two layers, as the page has them: the
scan's own pixels (the ``piece``), and what is drawn over the scan in the part
(``over``: a form made of the source page without the scan, with its text,
lines, other pictures and invisible text). Text over the scan in a font that is
installed becomes added text that can be edited, as from PDF text; the rest stays
text that can be searched. Cutting or erasing the part also deletes the
characters over it (``hidden_drop``) and erases the pictures in it.
"""

from __future__ import annotations

import base64
import uuid
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
import pymupdf

from ..document.pdf.page_space import to_mupdf
from ..files import imwrite

PDF_DPI = 300  # a part pasted on a page of PDF text is kept at this resolution
MAX_SIDE = 4000  # pixels, the longest side of a part kept
PREVIEW_SCALE = 2.0


class ClipError(Exception):
    """Why a part cannot be copied or erased there (``code``: an RPC error kind)."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _png(pixels: np.ndarray) -> str:
    import cv2

    ok, buf = cv2.imencode(".png", pixels)
    if not ok:
        raise ClipError("internal", "the part could not be kept")
    return base64.b64encode(buf.tobytes()).decode("ascii")


def unpng(data: str) -> np.ndarray:
    import cv2

    pixels = cv2.imdecode(np.frombuffer(base64.b64decode(data), np.uint8), cv2.IMREAD_COLOR)
    if pixels is None:
        raise ValueError("a pasted part that cannot be read")
    return pixels


def name_at(doc: pymupdf.Document, pno: int, name: str) -> tuple[int, str] | None:
    """Where the page names XObject ``name`` in its own resources: (object, key), or None
    (resources inherited from the page tree)."""
    page = doc.page_xref(pno)
    kind, value = doc.xref_get_key(page, "Resources")
    if kind not in ("xref", "dict"):
        return None
    holder, prefix = (int(value.split()[0]), "") if kind == "xref" else (page, "Resources/")
    kind, value = doc.xref_get_key(holder, prefix + "XObject")
    if kind == "xref":
        holder, prefix = int(value.split()[0]), ""
    elif kind == "dict":
        prefix += "XObject/"
    else:
        return None
    return (holder, prefix + name) if doc.xref_get_key(holder, prefix + name)[0] == "xref" else None


def empty_form(doc: pymupdf.Document, cache: dict) -> int:
    """A form that draws nothing (one per document)."""
    key = id(doc)
    if key not in cache:
        x = doc.get_new_xref()
        doc.update_object(x, "<< /Type /XObject /Subtype /Form /BBox [0 0 1 1] >>")
        doc.update_stream(x, b" ")
        cache[key] = x
    return cache[key]


def _path_boxes(page, w, forms: bool = False):
    """(drawing, its points' box, that with half its line's width), MuPDF page space, of each
    path the page draws in its own content (``w``: its ``zorder._Walker``); with ``forms`` of
    each one drawn in a form instead."""
    import math

    from ..document.pdf import zorder

    for d in w.draws:
        if d.kind != "path" or (d.stream == zorder.PAGE) == forms or not d.pts:
            continue
        box = pymupdf.Rect(min(p.x for p in d.pts), min(p.y for p in d.pts),
                           max(p.x for p in d.pts), max(p.y for p in d.pts)) * to_mupdf(page)
        half = 0.0
        if d.name.encode() in zorder.STROKES:
            width = next((raw for op, raw in d.draw_st.line if op == b"w"), b"1 w").split()
            try:
                c = d.draw_st.ctm
                half = abs(float(width[0])) * math.sqrt(abs(c.a * c.d - c.b * c.c)) / 2
            except (ValueError, IndexError):
                half = 0.5
        yield d, box, pymupdf.Rect(box.x0 - half, box.y0 - half, box.x1 + half, box.y1 + half)


def _rules(d, page) -> list[pymupdf.Rect] | None:
    """The lines a path is made of, when all of them run across or down (a rule, a frame, a
    table's grid), MuPDF page space; None for any other shape."""
    lines, first, at = [], None, None
    for op, pts in d.steps:
        if op == b"re":
            lines += zip(pts, pts[1:] + pts[:1])
            first = at = pts[0]
        elif op == b"m" and pts:
            first = at = pts[0]
        elif op == b"l" and pts and at is not None:
            lines.append((at, pts[0]))
            at = pts[0]
        elif op == b"h":
            if first is not None and at is not None:
                lines.append((at, first))
                at = first
        else:
            return None
    if any(min(abs(p.x - q.x), abs(p.y - q.y)) > 0.1 for p, q in lines):
        return None
    return [pymupdf.Rect(min(p.x, q.x), min(p.y, q.y), max(p.x, q.x), max(p.y, q.y)) * to_mupdf(page)
            for p, q in lines if abs(p.x - q.x) + abs(p.y - q.y) > 0.01]


def _outline(d, page) -> np.ndarray:
    """Points along a path of curves, close to each other, MuPDF page space."""
    out, first, at = [], None, None
    for op, pts in d.steps:
        if op == b"re" or not pts and op != b"h":
            continue
        if op == b"m":
            first = at = pts[0]
            continue
        if at is None:
            continue
        if op == b"h":
            ends = [first]
        else:
            ends = [at, *pts] if op == b"v" else [*pts, pts[-1]] if op == b"y" else list(pts)
        t = np.linspace(0, 1, 25)[:, None]
        q = [np.array((p.x, p.y)) for p in (at, *ends)]
        out.append((1 - t) ** 3 * q[0] + 3 * (1 - t) ** 2 * t * q[1] + 3 * (1 - t) * t ** 2 * q[2] + t ** 3 * q[3]
                   if len(q) == 4 else (1 - t) * q[0] + t * q[-1])
        at = ends[-1]
    if not out:
        return np.zeros((0, 2))
    m = to_mupdf(page)
    return np.concatenate(out) @ np.array([[m.a, m.b], [m.c, m.d]]) + (m.e, m.f)


def _rgb(setting: tuple) -> tuple[float, float, float] | None:
    """The colour an operator sets (``zorder.GState.fill``), RGB 0..1; None when it is not a plain one."""
    words = b" ".join(setting).split()
    if not words:
        return 0.0, 0.0, 0.0
    vals = []
    for v in reversed(words[:-1]):
        try:
            vals.insert(0, float(v))
        except ValueError:
            break
    if len(vals) == 1:
        return vals[0], vals[0], vals[0]
    if len(vals) == 3:
        return vals[0], vals[1], vals[2]
    if len(vals) == 4:
        c, m, y, k = vals
        return (1 - c) * (1 - k), (1 - m) * (1 - k), (1 - y) * (1 - k)
    return None


def _is_mark(rgb, pale: bool = True) -> bool:
    """A coloured ink, or (``pale``) a pale grey one: a stamp's or a watermark's, not print's."""
    if rgb is None:
        return False
    return max(rgb) - min(rgb) > 0.15 or pale and 0.45 < min(rgb) < 0.99


def hide_lines(doc: pymupdf.Document, pno: int, mu, keep_stream=None, write: bool = True, only=None) -> int:
    """Make the lines and shapes drawn in the page's own content wholly inside ``mu``
    (MuPDF page space) draw nothing: each one's painting operator becomes ``n`` (the
    path ends unpainted, a clip it sets stays), so no operator is added or taken away
    and the text edits' anchors stay valid. ``keep_stream`` remembers each content
    stream before it is changed. ``only``: just those with these boxes. How many there are
    (with ``write`` False, only counted)."""
    from ..document.pdf import zorder

    page = doc[pno]
    area = pymupdf.Rect(mu)
    w = zorder._Walker(doc, page)
    data = bytearray(w.streams[zorder.PAGE])
    hits = [d for d, box, whole in _path_boxes(page, w) if area.contains(whole)
            and (only is None or any(max(abs(a - b) for a, b in zip(r, o)) < 0.05 for r in (box, whole) for o in only))]
    if write and hits:
        for d in hits:
            end = d.own[1]
            op = d.name.encode()
            if bytes(data[end - len(op):end]) != op:
                continue
            data[end - len(op):end] = b"n".ljust(len(op))
        xrefs = w.page_xrefs
        for x in xrefs:
            if keep_stream is not None:
                keep_stream(x)
        doc.update_stream(xrefs[0], bytes(data))
        for x in xrefs[1:]:
            doc.update_stream(x, b"")
    return len(hits)


def drop_objects(doc: pymupdf.Document, pno: int, annots, forms, keep_key, cache: dict) -> int:
    """Take annotations (object numbers) off the page and make its forms (names) draw
    nothing; ``keep_key`` remembers each key before it is changed. How many were found."""
    import re

    found = 0
    page = doc.page_xref(pno)
    gone = {int(x) for x in annots}
    if gone:
        kind, value = doc.xref_get_key(page, "Annots")
        arr = doc.xref_object(int(value.split()[0])) if kind == "xref" else value if kind == "array" else ""
        refs = [int(x) for x in re.findall(r"(\d+)\s+0\s+R", arr)]
        left = [x for x in refs if x not in gone]
        if len(left) < len(refs):
            keep_key(page, "Annots")
            doc.xref_set_key(page, "Annots", "[" + " ".join(f"{x} 0 R" for x in left) + "]")
            found += len(refs) - len(left)
    for name in forms:
        at = name_at(doc, pno, name)
        if at is None:
            continue
        keep_key(*at)
        doc.xref_set_key(*at, f"{empty_form(doc, cache)} 0 R")
        found += 1
    return found


def _rgb_of(color) -> tuple[float, float, float] | None:
    """A character's colour as ``page_model`` has it, RGB 0..1."""
    return _rgb((" ".join(str(float(v)) for v in color).encode() + b" sc",)) if color else (0.0, 0.0, 0.0)


def _between(m, op: int, a: int, b: int) -> str:
    return "".join(g.char for g in m.by_op.get(op, ()) if a <= g.index < b)


def _mid(b) -> pymupdf.Point:
    return pymupdf.Point((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)


def _bgr(pix: pymupdf.Pixmap) -> np.ndarray:
    import cv2

    a = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, pix.n)
    if pix.n == 1:
        return cv2.cvtColor(a, cv2.COLOR_GRAY2BGR)
    return cv2.cvtColor(a[:, :, :3], cv2.COLOR_RGB2BGR)


CUT = "the frame cuts what lies over the text: frame all of it"
MAX_RULES = 6  # a date stamp has a frame and two lines; more, joined, are a form's grid


LARGER = 1.6  # a watermark's letters against the text it is written over, when both are of one ink


def _size(g) -> float:
    """How tall a character's box is, along its own line."""
    return g.bbox[3] - g.bbox[1] if abs(g.dir[0]) >= abs(g.dir[1]) else g.bbox[2] - g.bbox[0]


def _ink_box(g) -> tuple[float, float, float, float]:
    """A character's box without the room under its line that it does not use (a word in
    capitals above a form's label does not touch it)."""
    x0, y0, x1, y1 = g.bbox
    if g.wmode or not g.char.isascii() or not g.char.isalnum() or g.char in "gjpqyQJ":
        return x0, y0, x1, y1
    ox, oy = g.origin
    dx, dy = round(g.dir[0]), round(g.dir[1])
    if (dx, dy) == (1, 0):
        y1 = min(y1, oy)
    elif (dx, dy) == (-1, 0):
        y0 = max(y0, oy)
    elif (dx, dy) == (0, 1):
        x0 = max(x0, ox)
    elif (dx, dy) == (0, -1):
        x1 = min(x1, ox)
    return (x0, y0, x1, y1) if x1 > x0 and y1 > y0 else g.bbox


@dataclass(frozen=True)
class _Shape:
    """A coloured shape the page draws, MuPDF page space."""

    box: pymupdf.Rect  # of its points
    whole: pymupdf.Rect  # ... with half its line's width
    where: list  # the boxes it is drawn in: its lines, or all of it
    ink: tuple
    rules: bool  # only lines across and down
    turn: int = -1  # ``_turns``
    grid: bool = False  # a line of a form's grid
    n: int = -1  # which of the page's
    unit: tuple | None = None  # ``_units``: (shapes, text operators) drawn with it, inside it
    covers: bool = False  # hides something under it
    curve: np.ndarray | None = None  # ``_outline`` of what is not only lines across and down

    @property
    def lines(self) -> int:
        return len(self.where) if self.rules else 0


def _grids(shapes: list) -> set[int]:
    """Which of the page's coloured shapes are a form's grid: more than ``MAX_RULES`` lines of
    one ink that touch each other."""
    parts = [(k, b) for k, d in enumerate(shapes) if d.rules for b in d.where]
    if len(parts) <= MAX_RULES:
        return set()
    boxes = np.array([tuple(b) for _, b in parts], np.float64) + (-0.3, -0.3, 0.3, 0.3)
    inks = np.array([shapes[k].ink for k, _ in parts], np.float64)
    left, out = np.ones(len(parts), bool), set()
    for n in range(len(parts)):
        if not left[n]:
            continue
        left[n], one, todo = False, [n], [n]
        while todo:
            m = todo.pop()
            near = np.nonzero(left & _Over._meet(boxes, boxes[m]) & _Over._alike(inks, inks[m]))[0]
            left[near] = False
            one += near.tolist()
            todo += near.tolist()
        if len(one) > MAX_RULES:
            out |= {parts[m][0] for m in one}
    return out


def _turns(items: list) -> dict:
    """``items``: (when it is drawn, its ink, its name, whether it stands by itself). A number
    for each name, the same for what is drawn one after the other in one ink: a seal's ring and
    its words, but not the form's title that the page drew before its text."""
    out, turn, last = {}, 0, None
    for _, ink, name, alone in sorted(items, key=lambda it: it[0]):
        if alone or ink is None or last is None or max(abs(a - b) for a, b in zip(ink, last)) >= 0.12:
            turn += 1
        out[name] = turn
        last = None if alone else ink
    return out


def _units(shapes: list[_Shape], items: list, lines: dict) -> dict:
    """What the page draws one after the other in one ink inside a ring or a frame, and that
    ring or frame: a stamp. ``items``: as for ``_turns``, sorted; ``lines``: the character boxes
    of each text operator. Which shape: (shapes, text operators) with it."""
    out: dict = {}
    for at, (_, ink, name, _) in enumerate(items):
        if name[0] != "shape" or min(shapes[name[1]].box.width, shapes[name[1]].box.height) < 6:
            continue
        one = shapes[name[1]]
        if one.rules and len(one.where) < 4:
            continue
        room = one.whole + (-0.5, -0.5, 0.5, 0.5)

        def run(step: int) -> list:
            found, k = [], at + step
            while 0 <= k < len(items):
                _, other, (kind, i), _ = items[k]
                if other is None or max(abs(a - b) for a, b in zip(ink, other)) >= 0.12:
                    break
                # (a word written right after the ring may stick out of it)
                inside = room.contains(shapes[i].whole) if kind == "shape" else kind == "text" and i in lines \
                    and sum(room.contains(_mid(b)) for b in lines[i]) >= (0.6 if step > 0 else 1) * len(lines[i])
                if not inside:
                    break
                found.append((kind, i))
                k += step
            return found

        with_it = run(1)
        if not any(kind == "text" for kind, _ in with_it):
            before = run(-1)  # its words may be drawn first, unless they are those of a ring in it
            words = [it for n, it in enumerate(before) if all(kind == "text" for kind, _ in before[:n + 1])]
            if len(words) == len(before):
                with_it += words
        out[name[1]] = (frozenset({name[1]} | {i for kind, i in with_it if kind == "shape"}),
                        frozenset(i for kind, i in with_it if kind == "text"))
    return out


class _Over:
    """What lies over what in a part of a page: ``chars`` are (index in drawing order, glyph,
    colour) of the characters shown there, ``turn`` the ``_turns`` of the text operators,
    ``lines`` the boxes of all the characters each of them draws on the page."""

    def __init__(self, chars: list, turn: dict | None = None, lines: dict | None = None):
        self.chars, self.turn, self.lines = chars, turn or {}, lines or {}
        self.box = np.array([g.bbox for _, g, _ in chars], np.float64).reshape(-1, 4)
        self.ink = np.array([rgb or (-9, -9, -9) for _, _, rgb in chars], np.float64).reshape(-1, 3)
        self.mark = np.array([_is_mark(rgb) for _, _, rgb in chars], bool)
        self.op = np.array([g.op for _, g, _ in chars])
        self.order = np.array([i for i, _, _ in chars])
        self.size = np.array([_size(g) for _, g, _ in chars], np.float64)
        self.area = np.maximum((self.box[:, 2:] - self.box[:, :2]).clip(0).prod(1), 1e-6)

    @staticmethod
    def _alike(inks: np.ndarray, ink) -> np.ndarray:
        """One ink: a seal's frame and its words, a form's rules and its labels."""
        if ink is None:
            return np.zeros(len(inks), bool)
        return np.abs(inks - np.asarray(ink)).max(1) < 0.12

    @staticmethod
    def _meet(boxes: np.ndarray, b) -> np.ndarray:
        return (boxes[:, 0] < b[2]) & (boxes[:, 2] > b[0]) & (boxes[:, 1] < b[3]) & (boxes[:, 3] > b[1])

    def written(self, k: int) -> bool:
        """Whether character ``k`` is written over text of another ink (black over black: also)."""
        b, mark = self.box[k], self.mark[k]
        shared = (np.minimum(self.box[:, 2:], b[2:]) - np.maximum(self.box[:, :2], b[:2])).clip(0).prod(1)
        on = (shared > 0.4 * np.minimum(self.area, self.area[k])) & (self.op != self.op[k])
        if not mark:
            return bool((on & (self.order < self.order[k]) & ~self.mark).any())
        # (a label's colon is as wide as a letter and reaches into the number after it)
        alike = self._alike(self.ink, self.chars[k][2])
        return self.chars[k][1].char.isalnum() and bool(
            (on & ~alike & ((self.order < self.order[k]) | ~self.mark)).any()
            or (on & alike & (self.order < self.order[k]) & (self.size[k] > LARGER * self.size)).any())

    def over(self, shape: _Shape, own: set) -> bool:
        """Whether a shape lies over text that is not its ``own`` words (operators)."""
        if shape.covers or any(self.crossed(b, shape.ink) for b in shape.where):
            return True
        other = ~np.isin(self.op, list(own))
        if shape.curve is not None:  # its line runs through a character of its own ink
            x0, y0, x1, y1 = self.box[other & self._meet(self.box, shape.whole)].T[:, :, None]
            w, h = (x1 - x0) * 0.15, (y1 - y0) * 0.2
            x, y = shape.curve.T
            return bool(((x > x0 + w) & (x < x1 - w) & (y > y0 + h) & (y < y1 - h)).any())
        if any(self.crossed(b, None, other) for b in shape.where):
            return True
        # a frame that ends in the middle of a line of text
        for op in {int(o) for o in self.op[other & self._meet(self.box, shape.whole)]}:
            line = self.lines.get(op, ())
            for a, b in zip(line, line[1:]):
                gap = max(a[0], b[0]) - min(a[2], b[2]), max(a[1], b[1]) - min(a[3], b[3])
                if shape.whole.contains(_mid(a)) != shape.whole.contains(_mid(b)) \
                        and max(gap) < 0.15 * min(max(a[2] - a[0], a[3] - a[1]), max(b[2] - b[0], b[3] - b[1])):
                    return True
        return False

    def crossed(self, at: pymupdf.Rect, ink, other: np.ndarray | None = None) -> bool:
        """Whether something drawn in ``at`` crosses text of another ink (or ``other`` text)."""
        other = ~self._alike(self.ink, ink) if other is None else other
        x0, y0, x1, y1 = self.box.T
        if min(at.width, at.height) > 2:
            return bool((other & self._meet(self.box, at)).any())
        # a rule under or beside a word is not over it
        x, y = (at.x0 + at.x1) / 2, (at.y0 + at.y1) / 2
        if at.width > at.height:
            on = (x0 < at.x1) & (x1 > at.x0) & (y0 + 0.2 * (y1 - y0) < y) & (y < y1 - 0.3 * (y1 - y0))
        else:
            on = (y0 < at.y1) & (y1 > at.y0) & (x0 + 0.2 * (x1 - x0) < x) & (x < x1 - 0.2 * (x1 - x0))
        return bool((other & on).any())

    def stamps(self, drawn: list[_Shape], marks: dict, loose: bool = False) -> list[set]:
        """Of the coloured shapes ``drawn`` and the characters ``marks``, those that lie over
        something, each with what is of one ink with it and joined to it (a seal's ring crosses the
        print, its star may not): ("shape", which) and ("text", which) of one mark in one set.
        ``loose``: those around a shape that lies over nothing instead (a stamp on bare paper)."""
        at = {i: k for k, (i, _, _) in enumerate(self.chars)}
        parts = []  # (box, colour, which shape or character)
        for k, d in enumerate(drawn):
            parts += [(tuple(b), d.ink, ("shape", k)) for b in d.where if not d.grid]
        for i, (g, ink) in marks.items():
            size = max(g.bbox[3] - g.bbox[1], g.bbox[2] - g.bbox[0]) / 3  # as far as the next letter of the word
            b = _ink_box(g)
            parts.append(((b[0] - size, b[1], b[2] + size, b[3]), ink, ("text", i)))
        first = [("shape", k) for k, d in enumerate(drawn)
                 if not d.grid and (loose or any(self.crossed(b, d.ink) for b in d.where))]
        if not loose:
            first += [("text", i) for i in marks if self.written(at[i])]
        boxes = np.array([b for b, _, _ in parts], np.float64).reshape(-1, 4)
        thin = np.maximum(0, 0.2 - (boxes[:, 2:] - boxes[:, :2]) / 2)  # (a line has a width)
        boxes += np.hstack([-thin, thin])
        inks = np.array([ink or (-9, -9, -9) for _, ink, _ in parts], np.float64).reshape(-1, 3)
        of: dict = {}
        for n, (_, _, name) in enumerate(parts):
            of.setdefault(name, []).append(n)
        out, seen = [], set()

        def joined(name, without: set) -> set:
            one, todo = {name}, list(of[name])
            while todo:  # the rest of the same mark
                n = todo.pop()
                for m in np.nonzero(self._meet(boxes, boxes[n]) & self._alike(inks, parts[n][1]))[0]:
                    other = parts[m][2]
                    if other not in one and other not in seen and other not in without:
                        one.add(other)
                        todo += of[other]
            return one

        of_page, own = {d.n: k for k, d in enumerate(drawn)}, {}
        by_op: dict = {}
        for i, (g, _) in marks.items():
            by_op.setdefault(g.op, []).append(i)
        # (the largest first: the ring, then what is in it)
        for k in sorted((k for k, d in enumerate(drawn) if d.unit), key=lambda k: -drawn[k].whole.get_area()):
            shapes, ops = drawn[k].unit
            there = [of_page[n] for n in shapes if n in of_page]
            if ("shape", k) in seen or sum(drawn[j].lines for j in there) > MAX_RULES:
                continue
            ops = ops or self._words_in(drawn[k], by_op)  # (drawn later, with the page's text)
            for n in shapes:
                own.setdefault(n, set()).update(ops)
            if not (loose or any(self.over(drawn[j], own[drawn[j].n]) for j in there)
                    or any(self.written(at[i]) for op in ops for i in by_op.get(op, ()))):
                continue
            one = {("shape", j) for j in there} | {("text", i) for op in ops for i in by_op.get(op, ())}
            seen |= one
            out.append(one)
        for name in first:
            if name in seen:
                continue
            one = joined(name, set())
            foreign = self._foreign(name, one, drawn, marks)
            if foreign:
                one = joined(name, foreign)
            seen |= one
            out.append(one)
        return out

    def _words_in(self, ring: _Shape, by_op: dict) -> list:
        """The text operators of a ring's ink with all their characters in it; of several runs of
        them the last one drawn (the form's own labels came before)."""
        runs, last = [], 0.0
        for op in sorted(by_op):
            line = self.lines.get(op, ())
            if ring.ink is None or not self._alike(self.ink[self.op == op][:1], ring.ink).any() \
                    or not all(ring.whole.contains(_mid(b)) for b in line):
                continue
            size = max((float(v) for v in self.size[self.op == op]), default=0.0)
            if runs and runs[-1][-1] == op - 1 and abs(size - last) < 0.03 * size:
                runs[-1].append(op)
            else:
                runs.append([op])
            last = size
        return runs[-1] if runs else []

    def _foreign(self, name, one: set, drawn: list[_Shape], marks: dict) -> set:
        """What of a mark is only the form's own print of the same ink that it touches: the title
        under a red seal, a rule. ``name``: what lies over the text for certain."""
        shapes = [k for kind, k in one if kind == "shape"]
        ops: dict = {}
        for kind, i in one:
            if kind == "text":
                ops.setdefault(marks[i][0].op, []).append(i)
        mine = self.turn.get(marks[name[1]][0].op, -1) if name[0] == "text" else drawn[name[1]].turn
        out = {("shape", k) for k in shapes if drawn[k].rules and drawn[k].turn != mine and name != ("shape", k)}
        turns = {drawn[k].turn for k in shapes if ("shape", k) not in out}
        if not turns:
            size = _size(marks[name[1]][0])
            gone = [op for op, there in ops.items() if self.turn.get(op, -1) != mine
                    or not size / LARGER < _size(marks[there[0]][0]) < size * LARGER]
        else:
            area = pymupdf.Rect()
            for k in shapes:
                if ("shape", k) not in out:
                    area |= drawn[k].whole
            held = {}
            for op, there in ops.items():
                line = self.lines.get(op) or [marks[i][0].bbox for i in there]
                held[op] = sum(area.contains(_mid(b)) for b in line) / len(line)
            # drawn together with the ring, or (all shapes of a page drawn before all its text) in it
            together = {op for op in ops if self.turn.get(op, -1) in turns and held[op] >= 0.6}
            gone = [op for op in ops if op not in together and (together or held[op] < 0.9)]
        return out | {("text", i) for op in gone for i in ops[op]} - {name}

    def only(self, drawn: list[_Shape], marks: dict, more: bool, meant=()) -> tuple[list, dict, bool]:
        """Of the coloured shapes and characters of the part, those of ``stamps``. The others are
        the page's own coloured print, a form's title, labels and rules, and stay. When nothing at
        all lies over anything (nor is there ``more`` there), all of them: the part was framed for
        them (then the third is True), but for a stamp on bare paper there (``meant``: its shapes,
        by ``_Shape.n``, and characters): then only that one."""
        kept = set().union(*self.stamps(drawn, marks))
        if not (kept or more) and meant:
            kept = {("shape", k) for k, d in enumerate(drawn) if ("shape", d.n) in meant}
            kept |= {it for it in meant if it[0] == "text"}
        if not (kept or more):
            return drawn, marks, True
        return ([d for k, d in enumerate(drawn) if ("shape", k) in kept],
                {i: m for i, m in marks.items() if ("text", i) in kept}, False)


class Clipboard:
    """Copy, cut and erase on ``session`` (an ``EditSession``) where ``clip`` edits cannot."""

    def __init__(self, session):
        self.s = session
        self._look = False  # what was just taken off stood over fine print: to be compared

    # ------------------------------------------------------------ the pages

    def scanned(self, pno: int) -> bool:
        """Whether the page is a scan (or an image document): its pixels are edited."""
        from .edit_session import SessionError

        try:
            self.s.page_image(pno)
            return True
        except SessionError:
            return False

    def _mu(self, pno: int, user) -> pymupdf.Rect:
        """A box in user space -> MuPDF page space, unrotated (where text, pictures and
        annotations are), within the page."""
        if not 0 <= pno < len(self.s.doc):
            raise ClipError("invalid_params", f"page {pno} out of range")
        page = self.s.doc[pno]
        r = pymupdf.Rect(self.s._user_box_to_mu(pno, user))
        r.normalize()
        r &= pymupdf.Rect(page.rect * page.derotation_matrix).normalize()
        if r.is_empty or r.width < 1 or r.height < 1:
            raise ValueError("the part to copy is empty")
        return r

    def _shown(self, pno: int, mu: pymupdf.Rect) -> pymupdf.Rect:
        """A box of the page as it is shown (turned with the page): where it is rendered."""
        return pymupdf.Rect(mu * self.s.doc[pno].rotation_matrix).normalize()

    def _px_box(self, pno: int, mu: pymupdf.Rect) -> tuple[int, int, int, int]:
        """A box of the page in the pixels of its image."""
        im = self.s.page_image(pno)
        pts = [p * im.to_pixel for p in (mu.tl, mu.tr, mu.bl, mu.br)]
        h, w = im.pixels.shape[:2]
        x0, y0 = max(0, round(min(p.x for p in pts))), max(0, round(min(p.y for p in pts)))
        x1, y1 = min(w, round(max(p.x for p in pts))), min(h, round(max(p.y for p in pts)))
        return x0, y0, x1, y1

    def _render(self, pno: int, mu: pymupdf.Rect, width: int, height: int) -> np.ndarray:
        """The part of the page as it is shown now (turned with the page), ``width`` x
        ``height`` pixels."""
        import cv2

        shown = self._shown(pno, mu)
        pix = self.s.doc[pno].get_pixmap(matrix=pymupdf.Matrix(width / shown.width, height / shown.height),
                                         clip=shown, alpha=False)
        out = _bgr(pix)
        if out.shape[:2] != (height, width):
            out = cv2.resize(out, (width, height), interpolation=cv2.INTER_AREA)
        return out

    def _px_per_pt(self, pno: int) -> float:
        m = self.s.page_image(pno).to_page
        return 1 / max(1e-9, abs(m.a * m.d - m.b * m.c)) ** 0.5

    def _shown_to_pixels(self, pno: int, mu: pymupdf.Rect, scale: float) -> pymupdf.Matrix:
        """Pixels of a picture of the box as shown, ``scale`` pixels a point -> pixels of
        the page's image (which a turned page shows turned)."""
        shown = self._shown(pno, mu)
        page = self.s.doc[pno]
        return (pymupdf.Matrix(1 / scale, 0, 0, 1 / scale, shown.x0, shown.y0) * page.derotation_matrix
                * self.s.page_image(pno).to_pixel)

    @staticmethod
    def _warp(pixels: np.ndarray, out_to_in: pymupdf.Matrix, width: int, height: int) -> np.ndarray:
        """``width`` x ``height`` pixels taken from ``pixels`` (out pixel -> ``pixels`` pixel)."""
        import cv2

        m = np.array([[out_to_in.a, out_to_in.c, out_to_in.e], [out_to_in.b, out_to_in.d, out_to_in.f]], np.float64)
        return cv2.warpAffine(pixels, m, (width, height), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                              borderMode=cv2.BORDER_CONSTANT, borderValue=(255, 255, 255))

    def _view(self, pno: int, pixels: np.ndarray, mu: pymupdf.Rect) -> np.ndarray:
        """The box of the page's image ``pixels`` as it is shown, at the image's resolution."""
        k = self._px_per_pt(pno)
        shown = self._shown(pno, mu)
        w, h = max(2, round(shown.width * k)), max(2, round(shown.height * k))
        return self._warp(pixels, self._shown_to_pixels(pno, mu, k), w, h)

    # ------------------------------------------------------------ the edits

    def _piece(self, src_page: int, src: pymupdf.Rect, dst_page: int, dst: pymupdf.Rect, scan_dst: bool,
               scan_only: bool = False):
        """(raster record or paste record, the part's pixels as shown, where it lands in the
        image's pixels) for a paste. The part is taken as it is shown on its page and put on
        the other as it is shown there, whichever way each page is turned. ``scan_only``:
        the record keeps only the source scan's own pixels (what is drawn over the scan goes
        as ``over``); the pixels returned are still the part as shown, for the preview."""
        shown = self._shown(dst_page, dst)

        def pictures(w: int, h: int) -> tuple[np.ndarray, np.ndarray]:
            seen = self._render(src_page, src, w, h)
            if not scan_only:
                return seen, seen
            k = w / max(1e-9, self._shown(src_page, src).width)
            return self._warp(self.s.page_image(src_page).pixels, self._shown_to_pixels(src_page, src, k), w, h), seen

        if scan_dst:
            x0, y0, x1, y1 = self._px_box(dst_page, dst)
            if x1 - x0 < 2 or y1 - y0 < 2:
                raise ValueError("the place to paste is outside the picture")
            k = self._px_per_pt(dst_page)
            kept, seen = pictures(max(2, round(shown.width * k)), max(2, round(shown.height * k)))
            # out pixel (in the box) -> the image's pixel -> the picture as shown
            to_seen = pymupdf.Matrix(1, 0, 0, 1, x0, y0) * ~self._shown_to_pixels(dst_page, dst, k)
            piece = self._warp(kept, to_seen, x1 - x0, y1 - y0)
            view = piece if kept is seen else self._warp(seen, to_seen, x1 - x0, y1 - y0)
            return {"piece": {"png": _png(piece), "at": [x0, y0]}}, view, (x0, y0, x1, y1)
        k = min(PDF_DPI / 72, MAX_SIDE / max(shown.width, shown.height))
        kept, seen = pictures(max(2, round(shown.width * k)), max(2, round(shown.height * k)))
        return {"png": _png(kept), "rect": [round(v, 3) for v in dst]}, seen, None

    def _shared(self, pno: int, holder: int) -> bool:
        """Whether another page names its XObjects in the same object."""
        doc = self.s.doc
        if holder == doc.page_xref(pno):
            return False
        for n in range(len(doc)):
            if n == pno:
                continue
            kind, value = doc.xref_get_key(doc.page_xref(n), "Resources")
            if kind == "xref" and int(value.split()[0]) == holder:
                return True
            own = doc.page_xref(n) if kind == "dict" else int(value.split()[0]) if kind == "xref" else None
            if own is not None:
                k, v = doc.xref_get_key(own, ("Resources/" if kind == "dict" else "") + "XObject")
                if k == "xref" and int(v.split()[0]) == holder:
                    return True
        return False

    def _form_extent(self, pno: int, at: tuple[int, str], strokes=()) -> tuple[pymupdf.Rect, bool] | None:
        """(where a form the page draws stands (page space), whether text is drawn there before
        it): what the page draws without it. ``strokes``: the boxes of the lines forms draw."""
        from collections import Counter

        doc = self.s.doc
        key = lambda log: Counter((t, tuple(round(v, 1) for v in r)) for t, r in log)  # noqa: E731
        full = doc[pno].get_bboxlog()
        before = key(full)
        old = doc.xref_get_key(*at)
        doc.xref_set_key(*at, f"{empty_form(doc, self.s.__dict__.setdefault('_empty_forms', {}))} 0 R")
        try:
            rest = doc[pno].get_bboxlog()
        finally:
            doc.xref_set_key(*at, old[1])
        lost = before - key(rest)
        if not lost:
            return None
        out = pymupdf.Rect()
        for kind, r in lost:
            r = pymupdf.Rect(r)
            if kind == "stroke-path":  # logged with room for sharp corners, ten times the line's width
                r = max((b for b in strokes if r.contains(b) and abs(_mid(r) - _mid(b)) < 1
                         and abs(r.width - b.width - r.height + b.height) < 2),
                        key=lambda b: b.get_area(), default=r)
            out |= r
        first = next((i for i, (a, b) in enumerate(zip(full, rest)) if a != b), len(rest))
        return out, any("text" in t and t != "ignore-text" and out.intersects(pymupdf.Rect(r)) for t, r in full[:first])

    def _objects_of(self, pno: int):
        """(annotations (number, box), popups with their comment, forms (name, box, whether over
        text, whether another page draws it too)) of the page, their boxes in MuPDF page space."""
        from ..document.pdf import zorder

        doc = self.s.doc
        page = doc[pno]
        tm = to_mupdf(page)
        annots, popups = [], {}
        for x, kind, _ in page.annot_xrefs():
            k, v = doc.xref_get_key(x, "Rect")
            if k != "array":
                continue
            try:
                r = pymupdf.Rect(pymupdf.Rect([float(n) for n in v.strip("[]").split()]) * tm).normalize()
            except (ValueError, IndexError):
                continue
            if kind == pymupdf.PDF_ANNOT_POPUP:
                pk, pv = doc.xref_get_key(x, "Parent")
                popups[x] = int(pv.split()[0]) if pk == "xref" else None
                continue
            if not r.is_empty:
                annots.append((x, r))
        forms, strokes = [], None
        for xref, name, invoker, _ in page.get_xobjects():
            if invoker != 0 or doc.xref_get_key(xref, "Subtype") != ("name", "/Form"):
                continue
            at = name_at(doc, pno, name)
            if at is None:
                continue
            if strokes is None:
                strokes = [b for _, _, b in _path_boxes(page, zorder._Walker(doc, page), forms=True)]
            extent, over = self._form_extent(pno, at, strokes) or (pymupdf.Rect(), False)
            if not extent.is_empty:
                forms.append((name, extent, over, self._shared(pno, at[0])))
        return annots, popups, forms

    def _objects_inside(self, pno: int, mu: pymupdf.Rect, objects=None):
        """(annotations, form names, their boxes) wholly in the part: comments, form fields,
        stamps, and objects drawn from forms (a seal, a logo) that the part holds.
        ``objects``: what ``_objects_of`` gave."""
        there, popups, drawn = objects or self._objects_of(pno)
        annots = [x for x, r in there if mu.contains(r)]
        annots += [x for x, parent in popups.items() if parent in annots]  # a comment's popup goes with it
        forms = [(name, r) for name, r, _, shared in drawn if not shared and mu.contains(r)]
        return annots, [name for name, _ in forms], [r for _, r in there if mu.contains(r)] + [r for _, r in forms]

    def _onto(self, src_page: int, src: pymupdf.Rect, dst_page: int, dst: pymupdf.Rect) -> pymupdf.Matrix:
        """The source page's content space -> the other page's, so that the part stands at
        ``dst`` as it is shown on its own page."""
        a, b = self.s.doc[src_page], self.s.doc[dst_page]
        s_shown, d_shown = self._shown(src_page, src), self._shown(dst_page, dst)
        return (to_mupdf(a) * a.rotation_matrix
                * pymupdf.Matrix(1, 0, 0, 1, d_shown.x0 - s_shown.x0, d_shown.y0 - s_shown.y0)
                * b.derotation_matrix * ~to_mupdf(b))

    def _texts(self, src_page: int, src: pymupdf.Rect, dst_page: int, move: pymupdf.Matrix):
        """(added-text edits for the other page, boxes of the characters they take over):
        the lines of PDF text in the part, where they can be written again with the same
        font (installed) at the same size, so that they stay text that can be edited."""
        from ..document.pdf.added_text import AddedText, draw
        from .edit_session import EditRecord, _now

        s = self.s
        if s.doc[src_page].rotation or s.doc[dst_page].rotation or s.editor.fallback is None:
            return [], []
        m = s.editor.page_model(src_page)
        if m.problem:
            return [], []
        look = {id(g): v for g, v in zip(m.glyphs, m.span_of)}
        inv = ~to_mupdf(s.doc[src_page])
        recs, taken = [], []
        for run in s.editor.runs(src_page):
            segments, cur = [], []
            for g in run.glyphs:
                c = pymupdf.Point((g.bbox[0] + g.bbox[2]) / 2, (g.bbox[1] + g.bbox[3]) / 2)
                flat = not g.wmode and abs(g.dir[0] - 1) < 1e-3 and abs(g.dir[1]) < 1e-3
                if src.contains(c) and flat and g.painted:
                    cur.append(g)
                elif cur:
                    segments.append(cur)
                    cur = []
            if cur:
                segments.append(cur)
            for seg in segments:
                inked = [g for g in seg if not g.char.isspace()]
                if not inked:
                    continue
                _si, font, size, color = look[id(inked[0])]
                if any(look[id(g)][1:3] != (font, size) for g in inked):
                    continue  # more than one look: kept as it is drawn
                start = seg.index(inked[0])
                text = s._added_text("".join(g.char for g in seg[start:]))
                at = pymupdf.Point(inked[0].origin) * inv * move
                colour = [color[0]] * 3 if len(color) == 1 else list(color) if len(color) == 3 else [0.0] * 3
                name = self._installed_as(font)
                if not name:
                    continue  # not installed: another would stand in, so it is kept as drawn
                try:
                    box = AddedText.of({"x": at.x, "y": at.y, "size": size, "font": name,
                                        "color": [min(1.0, max(0.0, float(v))) for v in colour]})
                    d = draw(s.doc[dst_page], s.editor.fallback, box, text)
                except Exception:  # noqa: BLE001 - this line is kept as it is drawn
                    continue
                if d.status != "ok" or d.font.lower() != name.lower():
                    continue  # the font is not installed: another would stand in, so it is kept as drawn
                recs.append(EditRecord(uuid.uuid4().hex[:12], _now(), dst_page, -1, 0, 0, "", text, "align_left",
                                       engine="insert", box=box.plain()))
                taken += [g.bbox for g in inked]
        return recs, taken

    def _installed_as(self, font: str) -> str:
        """The PostScript name of the installed face a PDF's font name is (a subset tag, a
        producer's "*Family-Style-1234" taken off), or "" when it is not installed."""
        import re

        from ..fonts.report import _installed, _key, strip_subset_tag

        index = getattr(self.s.editor.fallback, "index", None)
        if index is None:
            return ""
        name = re.sub(r"-Identity-[HV]$", "", strip_subset_tag(font).lstrip("*"))
        face = index.by_postscript_name(name)
        if face is None:
            name = re.sub(r"-\d+$", "", name)
            face = index.by_postscript_name(name)
        if face is None:
            names = self.__dict__.get("_names")
            if names is None:
                names = self.__dict__["_names"] = _installed(index)
            face = names.get(_key(name))
        return face.postscript_name if face is not None else ""

    def _drawing(self, src_page: int, src: pymupdf.Rect, taken) -> bytes:
        """The source page as a PDF of its own, without the characters ``taken`` (they become
        added text) and without the pictures that lie wholly outside the part."""
        s = self.s
        mini = pymupdf.open()
        try:
            mini.insert_pdf(s.doc, from_page=src_page, to_page=src_page, annots=False, widgets=False, links=False)
            page = mini[0]
            for b in taken:
                cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
                page.add_redact_annot(pymupdf.Rect(cx - 0.1, cy - 0.1, cx + 0.1, cy + 0.1), fill=False)
            inside = [pymupdf.Rect(i["bbox"]) for i in page.get_image_info() if pymupdf.Rect(i["bbox"]).intersects(src)]
            for i in page.get_image_info():
                r = pymupdf.Rect(i["bbox"])
                if not r.intersects(src) and not any(r.intersects(k) for k in inside):
                    page.add_redact_annot(r, fill=False)
            page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_REMOVE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
                                  text=pymupdf.PDF_REDACT_TEXT_REMOVE)
            return mini.tobytes(garbage=3, deflate=True)
        finally:
            mini.close()

    def _vector(self, src_page: int, src: pymupdf.Rect, dst_page: int, dst: pymupdf.Rect):
        """(the paste edit's data, added-text edits): PDF to PDF, the part's own text, lines
        and pictures, not a picture of them."""
        import base64

        move = self._onto(src_page, src, dst_page, dst)
        texts, taken = self._texts(src_page, src, dst_page, move)
        data = self._drawing(src_page, src, taken)
        inv = ~to_mupdf(self.s.doc[src_page])
        clip = pymupdf.Rect(src * inv).normalize()  # the part in the source's content space
        return {"pdf": base64.b64encode(data).decode("ascii"), "clip": [round(v, 3) for v in clip],
                "matrix": [round(v, 6) for v in move], "rect": [round(v, 3) for v in dst]}, texts

    # ------------------------------------------------------------ the hidden text

    def _hidden_glyphs(self, pno: int, mu: pymupdf.Rect, painted: bool = False):
        """(the page's model or None, its invisible characters that can be edited whose
        middle is in the part): a searchable scan's OCR text, which the page does not show.
        ``painted``: the characters drawn over the scan too."""
        s = self.s
        if s.is_image:
            return None, []
        m = s.editor.page_model(pno)
        if m.problem:
            return None, []
        return m, [g for g in m.glyphs if (painted or not g.painted) and mu.contains(_mid(g.bbox))]

    def drawn_over(self, pno: int, mu: pymupdf.Rect) -> bool:
        """Whether something is drawn over the scan in the part (text that shows, lines,
        another picture): then the part is more than the scan's pixels."""
        s = self.s
        if s.is_image:
            return False
        page = s.doc[pno]
        if any(painted and ch.strip() and mu.contains(_mid(b)) for ch, painted, b in self._all_chars(pno)):
            return True
        base = s.page_image(pno).xref
        if any(i.get("xref") != base and pymupdf.Rect(i["bbox"]).intersects(mu)
               for i in page.get_image_info(xrefs=True)):
            return True
        for d in page.get_drawings():
            r = pymupdf.Rect(d["rect"])
            w = (d.get("width") or 1) / 2 + 0.5  # a line has no area: its stroke has
            if pymupdf.Rect(r.x0 - w, r.y0 - w, r.x1 + w, r.y1 + w).intersects(mu):
                return True
        return False

    def _all_chars(self, pno: int) -> list[tuple[str, bool, tuple]]:
        """Every character drawn on the page, in forms too (a part pasted before): (char,
        painted, box in MuPDF page space)."""
        if self.s.is_image:
            return []
        out = []
        for span in self.s.doc[pno].get_texttrace():
            painted = span.get("type") != 3 and span.get("opacity", 1) > 0
            out += [(chr(c[0]) if c[0] >= 0 else "", painted, tuple(c[3])) for c in span.get("chars", ())]
        return out

    def hidden(self, src_page: int, src: pymupdf.Rect, dst_page: int, dst: pymupdf.Rect) -> dict | None:
        """The invisible text of the part, to be drawn (still invisible) where its picture
        lands: a one-page PDF of the source page with nothing left on it but those
        characters, drawn as a form; None when the part has none."""
        import base64

        every = self._all_chars(src_page)
        inside = [b for ch, painted, b in every if not painted and ch.strip() and src.contains(_mid(b))]
        if not inside:
            return None
        # the characters near the part but outside it are taken off one by one (a box of
        # them can stand out of the part), those further away by whole bands
        reach = 2 * max(max(b[2] - b[0], b[3] - b[1]) for b in inside) + 2
        near = pymupdf.Rect(src.x0 - reach, src.y0 - reach, src.x1 + reach, src.y1 + reach)
        mini = pymupdf.open()
        try:
            mini.insert_pdf(self.s.doc, from_page=src_page, to_page=src_page, annots=False, widgets=False,
                            links=False)
            page = mini[0]
            whole = pymupdf.Rect(page.rect * page.derotation_matrix).normalize() | page.mediabox
            whole = pymupdf.Rect(whole.x0 - whole.width, whole.y0 - whole.height, whole.x1 + whole.width,
                                 whole.y1 + whole.height) | near
            for _ch, painted, b in every:
                c = _mid(b)
                # a painted character in the part is in its picture already
                if near.contains(c) and (painted or not src.contains(c)):
                    page.add_redact_annot(pymupdf.Rect(c.x - 0.1, c.y - 0.1, c.x + 0.1, c.y + 0.1), fill=False)
            for band in (pymupdf.Rect(whole.x0, whole.y0, whole.x1, near.y0),
                         pymupdf.Rect(whole.x0, near.y1, whole.x1, whole.y1),
                         pymupdf.Rect(whole.x0, near.y0, near.x0, near.y1),
                         pymupdf.Rect(near.x1, near.y0, whole.x1, near.y1)):
                if not band.is_empty:
                    page.add_redact_annot(band, fill=False)
            page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
                                  text=pymupdf.PDF_REDACT_TEXT_REMOVE)
            # its pictures and lines are pasted as pixels: only the text stays
            page.add_redact_annot(whole, fill=False)
            page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_REMOVE,
                                  graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_TOUCHED,
                                  text=pymupdf.PDF_REDACT_TEXT_NONE)
            if not page.get_text("text").strip():
                return None
            data = mini.tobytes(garbage=3, deflate=True)
        finally:
            mini.close()
        inv = ~to_mupdf(self.s.doc[src_page])
        clip = pymupdf.Rect(src * inv).normalize()  # the part in the source's content space
        return {"pdf": base64.b64encode(data).decode("ascii"), "clip": [round(v, 3) for v in clip],
                "matrix": [round(v, 6) for v in self._fit(src_page, src, dst_page, dst)],
                "rect": [round(v, 3) for v in dst]}

    def over(self, src_page: int, src: pymupdf.Rect, dst_page: int, dst: pymupdf.Rect, taken=()) -> dict | None:
        """What is drawn over the scan in the part of a scanned page (text, lines, other
        pictures, invisible text), to be drawn over where its pixels land: a one-page PDF
        of the source page without the scan, without the characters ``taken`` (they become
        added text) and without what lies outside the part, drawn as a form clipped to the
        part; None when nothing is drawn over the scan there."""
        import base64

        s = self.s
        if s.is_image:
            return None
        every = self._all_chars(src_page)
        inside = [b for ch, _painted, b in every if ch.strip() and src.contains(_mid(b))]
        reach = 2 * max([max(b[2] - b[0], b[3] - b[1]) for b in inside] or [0]) + 2
        near = pymupdf.Rect(src.x0 - reach, src.y0 - reach, src.x1 + reach, src.y1 + reach)
        gone = [_mid(b) for b in taken]
        base = s.page_image(src_page).xref
        infos = s.doc[src_page].get_image_info(xrefs=True)
        mini = pymupdf.open()
        try:
            mini.insert_pdf(s.doc, from_page=src_page, to_page=src_page, annots=False, widgets=False, links=False)
            page = mini[0]
            whole = pymupdf.Rect(page.rect * page.derotation_matrix).normalize() | page.mediabox
            whole = pymupdf.Rect(whole.x0 - whole.width, whole.y0 - whole.height, whole.x1 + whole.width,
                                 whole.y1 + whole.height) | near
            # the characters near the part but outside it are taken off one by one (a box of
            # them can stand out of the part), those further away by whole bands
            for _ch, _painted, b in every:
                c = _mid(b)
                if near.contains(c) and not src.contains(c):
                    page.add_redact_annot(pymupdf.Rect(c.x - 0.1, c.y - 0.1, c.x + 0.1, c.y + 0.1), fill=False)
            for c in gone:
                page.add_redact_annot(pymupdf.Rect(c.x - 0.1, c.y - 0.1, c.x + 0.1, c.y + 0.1), fill=False)
            for band in (pymupdf.Rect(whole.x0, whole.y0, whole.x1, near.y0),
                         pymupdf.Rect(whole.x0, near.y1, whole.x1, whole.y1),
                         pymupdf.Rect(whole.x0, near.y0, near.x0, near.y1),
                         pymupdf.Rect(near.x1, near.y0, whole.x1, near.y1)):
                if not band.is_empty:
                    page.add_redact_annot(band, fill=False)
            if page.first_annot is not None:
                page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE,
                                      graphics=pymupdf.PDF_REDACT_LINE_ART_NONE, text=pymupdf.PDF_REDACT_TEXT_REMOVE)
            # the scan is pasted as pixels; pictures outside the part are not drawn
            kept = 0
            for mine, theirs in zip(page.get_image_info(xrefs=True), infos):
                if theirs.get("xref") == base or not pymupdf.Rect(theirs["bbox"]).intersects(src):
                    if mine.get("xref"):
                        page.delete_image(mine["xref"])
                else:
                    kept += 1
            lines = any(pymupdf.Rect(d["rect"]).intersects(near) for d in page.get_drawings())
            if not page.get_text("text", clip=near).strip() and not kept and not lines:
                return None
            data = mini.tobytes(garbage=3, deflate=True)
        finally:
            mini.close()
        inv = ~to_mupdf(s.doc[src_page])
        clip = pymupdf.Rect(src * inv).normalize()  # the part in the source's content space
        return {"pdf": base64.b64encode(data).decode("ascii"), "clip": [round(v, 3) for v in clip],
                "matrix": [round(v, 6) for v in self._fit(src_page, src, dst_page, dst)],
                "rect": [round(v, 3) for v in dst]}

    def _fit(self, src_page: int, src: pymupdf.Rect, dst_page: int, dst: pymupdf.Rect) -> pymupdf.Matrix:
        """As ``_onto``, the part also scaled to the size of ``dst`` as it is shown."""
        a, b = self.s.doc[src_page], self.s.doc[dst_page]
        s_shown, d_shown = self._shown(src_page, src), self._shown(dst_page, dst)
        sx, sy = d_shown.width / max(1e-9, s_shown.width), d_shown.height / max(1e-9, s_shown.height)
        return (to_mupdf(a) * a.rotation_matrix * pymupdf.Matrix(1, 0, 0, 1, -s_shown.x0, -s_shown.y0)
                * pymupdf.Matrix(sx, 0, 0, sy, d_shown.x0, d_shown.y0)
                * b.derotation_matrix * ~to_mupdf(b))

    def hidden_drop(self, pno: int, mu: pymupdf.Rect, painted: bool = False) -> list[dict]:
        """The invisible characters of the part (``painted``: and those drawn over the scan)
        as runs to delete, the last first (a deletion never moves what comes before it in
        its operator)."""
        m, inside = self._hidden_glyphs(pno, mu, painted)
        if not any(not g.char.isspace() for g in inside):
            return []
        runs: dict[int, list[int]] = {}
        for g in inside:
            runs.setdefault(g.op, []).append(g.index)
        out = []
        for op, idx in runs.items():
            chars = {g.index: g.char for g in m.by_op.get(op, [])}
            idx.sort()
            a = prev = idx[0]
            for i in idx[1:] + [None]:
                if i is not None and i == prev + 1:
                    prev = i
                    continue
                out.append({"op": op, "start": a, "end": prev + 1,
                            "old": "".join(chars.get(j, "") for j in range(a, prev + 1))})
                if i is not None:
                    a = prev = i
        return sorted(out, key=lambda d: (d["op"], d["start"]), reverse=True)

    def _erase_pdf(self, pno: int, mu: pymupdf.Rect, lines: bool = False):
        """(edits, characters left, pictures left) that take the part of a page of PDF text off
        it; with ``lines`` also the lines and shapes wholly in it."""
        from .edit_session import EditRecord, _now

        m = self.s.editor.page_model(pno)
        if m.problem:
            raise ClipError("unsupported", m.problem)
        inside = lambda b: mu.contains(pymupdf.Point((b[0] + b[2]) / 2, (b[1] + b[3]) / 2))  # noqa: E731
        runs: dict[int, list[int]] = {}
        for g in m.glyphs:
            if inside(g.bbox):
                runs.setdefault(g.op, []).append(g.index)
        spans = []
        for op, idx in runs.items():
            chars = {g.index: g.char for g in m.by_op.get(op, [])}
            idx.sort()
            a = prev = idx[0]
            for i in idx[1:] + [None]:
                if i is not None and i == prev + 1:
                    prev = i
                    continue
                spans.append((op, a, prev + 1, "".join(chars.get(j, "") for j in range(a, prev + 1))))
                if i is not None:
                    a = prev = i
        recs = []
        # the last first: a deletion never moves what comes before it in its operator
        for op, a, b, text in sorted(spans, key=lambda t: (t[0], t[1]), reverse=True):
            recs.append(EditRecord(uuid.uuid4().hex[:12], _now(), pno, op, a, b, text, "", "align_left", True))
        annots, forms, dropped = self._objects_inside(pno, mu)
        if annots or forms:
            union = pymupdf.Rect()
            for b in dropped:
                union |= b
            recs.append(EditRecord(uuid.uuid4().hex[:12], _now(), pno, -1, 0, 0, "", "", "align_left", True, True,
                                   "text", "drop", {"annots": annots, "forms": forms,
                                                    "rect": [round(v, 3) for v in union]}))
        recs += self._drop_lines(pno, mu, lines)
        gone = lambda b: any(d.contains(pymupdf.Point((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)) for d in dropped)  # noqa: E731
        locked = sum(1 for g, *_ in m.locked if inside(g.bbox) and g.painted and not g.char.isspace() and not gone(g.bbox))
        more, pictures = self._erase_pictures(pno, mu, dropped=dropped)
        return recs + more, locked, pictures

    def _upper(self, pno: int, user, force: bool = False) -> list:
        """The edits that take what lies over the text in the part ``user`` off the page: the
        objects drawn there (comments, stamps, pictures, coloured or covering shapes, marks
        written as text); where there are none, the coloured ink in the scan's or a picture's
        own pixels."""
        from .edit_session import EditRecord, _now, _plain

        s, mu = self.s, self._mu(pno, user)

        one = uuid.uuid4().hex[:12]  # what comes off in one step goes back in one (``EditSession._lift_of``)

        def rec(engine: str, raster: dict, op: int = -1, a: int = 0, b: int = 0, old: str = "") -> EditRecord:
            return EditRecord(uuid.uuid4().hex[:12], _now(), pno, op, a, b, old, "", "align_left", True, True,
                              "text", engine, _plain({**raster, "lift": one}))

        recs, cut = ([], False) if s.is_image else self._upper_objects(pno, mu, rec)
        if recs:
            return recs
        from ..render.lift import PICTURE, looks_like_seal, over_picture, print_in_doubt
        from ..render.raster_edit import RasterOutcome

        refused = None
        for xref in [0] if self.scanned(pno) else [i["xref"] for i in s.doc[pno].get_image_info(xrefs=True)
                                                   if i.get("xref") and pymupdf.Rect(i["bbox"]).intersects(mu)]:
            box = self._picture_part(pno, mu, xref)
            if box is None:
                continue
            im = s.page_image(pno, xref=xref)
            raster = {"clip": {"src": box, "dst": box[:2], "cut": True, "erase": True, "upper": True}, "ground": 1,
                      **({"force": 1} if force else {}), **({"xref": xref} if xref else {})}
            o, out = s._raster_apply(im, raster, "", "", "align_left", True)
            if o.status == "ok" and not force and over_picture(im.pixels, out, box):
                o = RasterOutcome("complex_background", PICTURE)
            if o.status == "ok":
                recs.append(rec("raster", {**raster, "seal": looks_like_seal(im.pixels, box)}))
                self._look = self._look or print_in_doubt(im.pixels, out, box)
            else:
                refused = o
        if recs:
            return recs
        if cut and (refused is None or refused.status == "no_colour"):
            raise ClipError("no_colour", CUT)
        if refused is None:
            raise ClipError("no_colour", "there is nothing in the part that lies over the text")
        raise ClipError(refused.status, refused.detail)

    @staticmethod
    def _reach(mu: pymupdf.Rect, things: list, limit: float) -> tuple[pymupdf.Rect, bool, list]:
        """A frame drawn by hand often cuts the edge of the stamp it is meant for. (the part, made
        larger to hold what is at least half in it; whether it cuts something else; which of
        ``things`` smaller than ``limit`` it cuts). ``things``: boxes of what lies over the text.
        What is larger than ``limit`` (a watermark across the page, all of the page in one object)
        counts only when it is wholly in the part."""
        out, cut, small = pymupdf.Rect(mu), False, []
        for n, box in enumerate(things):
            box = pymupdf.Rect(box.x0 - 0.1, box.y0 - 0.1, box.x1 + 0.1, box.y1 + 0.1)  # (a line has a width)
            both = box & mu
            if both.is_empty or min(both.width, both.height) < min(1, box.width / 2, box.height / 2) or mu.contains(box):
                continue
            fits = box.get_area() < limit
            if fits and both.get_area() >= 0.5 * box.get_area():
                out |= box
            else:
                cut = True
                small += [n] if fits else []
        return out, cut, [n for n in small if not out.contains(things[n])]

    @staticmethod
    def _inked(page, m, paths: list, chars: list, lines: dict, ground) -> tuple[list[_Shape], dict]:
        """The page's coloured shapes, and the ``_turns`` of its text operators. ``ground(kinds,
        box)``: whether what is drawn there is the ground of text."""
        from ..document.pdf import zorder

        out, when, others = [], [], []
        for n, (d, box, whole) in paths:
            op, ink = d.name.encode(), None
            if op in zorder.STROKES and _is_mark(ink := _rgb(d.draw_st.stroke)):
                rules = _rules(d, page)
                out.append(_Shape(box, whole, rules or [whole], ink, bool(rules), curve=None if rules else _outline(d, page)))
            elif op in zorder.FILLS and _is_mark(ink := _rgb(d.draw_st.fill)) and not ground("path", box):
                out.append(_Shape(box, whole, [whole], ink, False))
            else:
                others.append(((n + 1, 0, 0), ink, ("other", n), False))
                continue
            when.append((n + 1, 0, 0))
        grid = _grids(out)
        inks = {g.op: rgb for _, g, rgb in chars}
        texts = [((o.painted, 1, o.ordinal), inks[o.ordinal], ("text", o.ordinal), False)
                 for o in m.ops if o.ordinal in inks]
        items = others + texts + [(at, d.ink, ("shape", k), k in grid) for k, (at, d) in enumerate(zip(when, out))]
        turn = _turns(items)
        units = _units(out, sorted(items, key=lambda it: it[0]), lines)
        return ([replace(d, turn=turn["shape", k], grid=k in grid, n=k, unit=units.get(k)) for k, d in enumerate(out)],
                {op: turn["text", op] for op in inks if ("text", op) in turn})

    @staticmethod
    def _whole_words(marks: dict, coloured: dict, frame: pymupdf.Rect) -> tuple[dict, list]:
        """The words at least half in the frame, of the page's coloured text; and those with less
        in it, which stay. A Chinese character is a word."""
        words, last = [], None
        for i, (g, _) in sorted(coloured.items()):
            if last is None or g.op != last.op or g.index != last.index + 1 or not (g.char + last.char).isascii():
                words.append([])
            words[-1].append(i)
            last = g
        out, part = {}, []
        for word in words:
            there = [i for i in word if i in marks]
            if 2 * len(there) >= len(word):
                out |= {i: coloured[i] for i in word}
            else:
                part += there
        return out | {i: m for i, m in marks.items() if i not in coloured}, part

    def _upper_objects(self, pno: int, mu: pymupdf.Rect, rec) -> tuple[list, bool]:
        """``_upper``: the edits for what is drawn over the text in the part as objects, and
        whether the frame cuts something there."""
        from ..document.pdf import zorder
        from ..render.lift import looks_like_seal

        s = self.s
        page = s.doc[pno]
        m = s.editor.page_model(pno)
        log = [(k, pymupdf.Rect(r)) for k, r in page.get_bboxlog()]
        # when each character is drawn: what stands under or over something
        everywhere = [] if m.problem else [(i, g, _rgb_of(m.span_of[i][3])) for i, g in enumerate(m.glyphs)
                                           if g.painted and not g.char.isspace()]
        texts = [(i, r) for i, (k, r) in enumerate(log) if "text" in k and k != "ignore-text"]

        def before_text(kinds: str, box: pymupdf.Rect) -> bool:
            """Drawn under the text there, with none under it: its ground."""
            at = [i for i, (k, r) in enumerate(log) if kinds in k and max(abs(a - b) for a, b in zip(r, box)) < 1.5]
            over = [i for i, r in texts if r.intersects(box)]
            return bool(at and over) and max(at) < min(over)

        links = {x for x, kind, _ in page.annot_xrefs() if kind in (pymupdf.PDF_ANNOT_LINK, pymupdf.PDF_ANNOT_WIDGET)}
        objects = self._objects_of(pno)
        images = [(pymupdf.Rect(i["bbox"]), i.get("xref")) for i in page.get_image_info(xrefs=True)]
        walker = zorder._Walker(s.doc, page)
        nth = {id(d): n for n, d in enumerate(d for d in walker.draws if d.stream == zorder.PAGE)}
        paths = [(nth[id(p[0])], p) for p in _path_boxes(page, walker)]  # (in the page's drawing order)
        hiding = [c for c in zorder.find_covers(s.doc, pno) if c.kind in ("shape", "line")]
        scan = s.page_image(pno).xref if self.scanned(pno) else 0
        names = {it[0]: it[7] for it in page.get_images(full=True) if it[9] == 0}

        # what lies over the text and is cut by the frame: more than half in it, it is meant too
        on_text = lambda box: any(r.intersects(box) for _, r in texts)  # noqa: E731
        if scan and any(it[0] == scan and it[1] for it in page.get_images(full=True)) \
                and any(x == scan and on_text(r) and not before_text("image", r) for r, x in images):
            scan = 0  # a large picture one sees through, over text: a watermark, not the page's scan
        things = [r for x, r in objects[0] if x not in links and on_text(r)]
        things += [r for _, r, over, _ in objects[2] if over]
        things += [r for r, x in images if x in names and x != scan and on_text(r) and not before_text("image", r)]
        coloured = {i: (g, rgb) for i, g, rgb in everywhere if _is_mark(rgb)}
        things += [pymupdf.Rect(c.area) for c in hiding]
        lines: dict = {}
        for _, g, _ in everywhere:
            lines.setdefault(g.op, []).append(g.bbox)
        inked, turn = self._inked(page, m, paths, everywhere, lines, before_text)
        inked = [replace(d, covers=any(max(abs(a - b) for a, b in zip(d.whole, c.area)) < 0.5 for c in hiding))
                 for d in inked]
        whole_page = _Over(everywhere, turn, lines)
        limit, marked = page.rect.get_area() / 4, {}

        def add_marks(loose: bool) -> None:
            for one in whole_page.stamps(inked, coloured, loose):
                area = pymupdf.Rect()
                for kind, k in one:
                    area |= inked[k].whole if kind == "shape" else pymupdf.Rect(_ink_box(coloured[k][0]))
                n = sum(inked[k].lines for kind, k in one if kind == "shape")
                # (a form's own grid that touches a letter is no stamp, nor is a frame around the
                # page, nor on bare paper a rule beside a word)
                if n <= MAX_RULES and area.get_area() < limit and not (
                        loose and n < 3 and all(kind == "text" or inked[k].rules for kind, k in one)):
                    marked[len(things)] = one
                    things.append(area)

        add_marks(False)
        frame, loose_from = mu, None  # (which of ``things`` lie on bare paper)
        if not any((r & mu).get_area() > 0 for r in things):
            # nothing lies over the text there: a stamp on bare paper, which the frame may cut too
            things += [r for x, r in objects[0] if x not in links]
            things += [r for _, r, _, shared in objects[2] if not shared]
            clear = {it[0] for it in page.get_images(full=True) if it[1]}  # one sees through it: no photograph
            things += [r for r, x in images if x in names and x != scan and x in clear]
            loose_from = len(things)
            add_marks(True)
            # (what is only just touched is beside what was framed)
            far = pymupdf.Rect(-9, -9, -8, -8)  # (kept in the list: ``marked`` counts on the places)
            things = [r if (r & mu).get_area() >= 0.2 * min(mu.get_area(), r.get_area()) else far for r in things]
        mu, cut, small = self._reach(mu, things, limit)
        held = set().union(*(marked.get(n, ()) for n in small))  # the letters and shapes of what is cut
        bare = set().union(*(one for n, one in marked.items() if loose_from is not None and n >= loose_from
                             and mu.contains(things[n])))
        # a stamp several pages draw from one object cannot be taken off this one alone
        shared = any(over and shared and mu.contains(r) for _, r, over, shared in objects[2])

        chars = [c for c in everywhere if mu.intersects(pymupdf.Rect(c[1].bbox))]
        annots, forms, _ = self._objects_inside(pno, mu, objects)
        annots = [x for x in annots if x not in links]
        stamps = any(kind == pymupdf.PDF_ANNOT_STAMP for x, kind, _ in page.annot_xrefs() if x in annots)

        pictures, grounds = [], []
        for box, x in images:
            at = name_at(s.doc, pno, names[x]) if x in names and x != scan else None
            if at is None or not mu.contains(box):
                continue
            ground = before_text("image", box)
            if self._shared(pno, at[0]):
                shared = shared or not ground and on_text(box)
                continue
            (grounds if ground else pictures).append(names[x])

        # (of what is cut nothing goes, not a letter of it either)
        whole_grid = all(mu.contains(d.whole) for d in inked if d.grid)  # (a stamp of many lines)
        drawn = [replace(d, grid=d.grid and not whole_grid) for k, d in enumerate(inked)
                 if mu.contains(d.whole) and ("shape", k) not in held]
        covers = [pymupdf.Rect(c.area) for c in hiding if mu.contains(c.area)]

        # marks written as text: coloured or pale ones, and what is written over other text
        over = _Over(chars, turn, lines)
        marks = {i: (g, rgb) for k, (i, g, rgb) in enumerate(chars)
                 if mu.contains(_mid(g.bbox)) and ("text", i) not in held and (_is_mark(rgb) or over.written(k))}
        # (what is cut or shared stays, and then the page's own coloured print is not what was meant)
        drawn, marks, plain = over.only(drawn, marks, bool(annots or forms or pictures or covers or cut or shared),
                                         bare)
        if plain and mu == frame:  # the page's own coloured print: whole words, not a letter of one beside it
            marks, part = self._whole_words(marks, coloured, frame)
            small = small or part
        shapes = [d.box for d in drawn] + covers
        if not (annots or forms or pictures or shapes or marks):
            if shared:
                raise ClipError("no_colour", "what lies over the text there is used by other pages too, "
                                             "and cannot be taken off this one")
            if small and not scan:
                raise ClipError("no_colour", CUT)
            pictures = [] if cut else grounds  # nothing over the text: a watermark behind it
        if not (annots or forms or pictures or shapes or marks):
            return [], cut

        shown = self._shown(pno, mu)
        seen = self._render(pno, mu, max(2, round(shown.width * 2)), max(2, round(shown.height * 2)))
        seal = stamps or looks_like_seal(seen, (0, 0, seen.shape[1], seen.shape[0]))
        out = []
        if annots or forms or pictures or shapes:
            box = [round(v, 3) for v in mu]
            out.append(rec("drop", {"annots": annots, "forms": forms + pictures, "rect": box, "upper": True, "seal": seal,
                                    **({"lines": box, "shapes": [[round(v, 3) for v in b] for b in shapes]}
                                       if shapes else {})}))
        runs = []
        for i in sorted(marks):
            g = marks[i][0]
            if runs and runs[-1][0] == g.op and all(c.isspace() for c in _between(m, g.op, runs[-1][2], g.index)):
                runs[-1][2] = g.index + 1
            else:
                runs.append([g.op, g.index, g.index + 1])
        for op, a, b in sorted(runs, reverse=True):  # the last first: a deletion never moves what comes before it
            old = "".join(g.char for g in sorted(m.by_op[op], key=lambda g: g.index) if a <= g.index < b)
            out.append(rec("pdf_text", {"upper": True, "seal": seal}, op, a, b, old))
        return out, cut

    def _picture_part(self, pno: int, mu: pymupdf.Rect, xref: int) -> list[int] | None:
        """The part in the pixels of a picture of the page (0: the scan's), None outside it."""
        from .edit_session import SessionError

        try:
            im = self.s.page_image(pno, xref=xref)
        except SessionError:
            return None
        pts = [p * im.to_pixel for p in (mu.tl, mu.tr, mu.bl, mu.br)]
        h, w = im.pixels.shape[:2]
        box = [max(0, round(min(p.x for p in pts))), max(0, round(min(p.y for p in pts))),
               min(w, round(max(p.x for p in pts))), min(h, round(max(p.y for p in pts)))]
        return box if box[2] - box[0] >= 2 and box[3] - box[1] >= 2 else None

    def _seen_with(self, pno: int, mu: pymupdf.Rect, recs) -> np.ndarray:
        """The part as the page shows it with ``recs`` made too; the page is left as it was."""
        s = self.s
        shown = self._shown(pno, mu)
        before = list(s.records)
        try:
            s.records.extend(recs)
            s._apply_records(s.editor, {pno})
            return self._render(pno, mu, max(2, round(shown.width * PREVIEW_SCALE)),
                                max(2, round(shown.height * PREVIEW_SCALE)))
        finally:
            s.records[:] = before
            s._apply_records(s.editor, {pno})

    def _drop_lines(self, pno: int, mu: pymupdf.Rect, lines: bool) -> list:
        """The edit that takes the lines and shapes wholly in the part off the page, when
        ``lines`` is asked for and there are some (by default they stay: a table's rules)."""
        from .edit_session import EditRecord, _now

        if not lines or not hide_lines(self.s.doc, pno, mu, write=False):
            return []
        return [EditRecord(uuid.uuid4().hex[:12], _now(), pno, -1, 0, 0, "", "", "align_left", True, True, "text",
                           "drop", {"annots": [], "forms": [], "lines": [round(v, 3) for v in mu],
                                    "rect": [round(v, 3) for v in mu]})]

    def _erase_pictures(self, pno: int, mu: pymupdf.Rect, skip: int = 0, dropped=()):
        """(edits, pictures left): the part of each picture in it filled like the paper
        around it (not picture ``skip``, nor those wholly in ``dropped``)."""
        from .edit_session import EditRecord, SessionError, _now, _plain

        recs, pictures = [], 0
        for info in self.s.doc[pno].get_image_info(xrefs=True):
            part = pymupdf.Rect(info["bbox"]) & mu
            if not info.get("xref") or info["xref"] == skip or part.is_empty \
                    or any(d.contains(pymupdf.Rect(info["bbox"])) for d in dropped):
                continue
            try:
                im = self.s.page_image(pno, xref=info["xref"])
            except SessionError:
                pictures += 1  # (an inline image, a picture used twice)
                continue
            pts = [p * im.to_pixel for p in (part.tl, part.tr, part.bl, part.br)]
            h, w = im.pixels.shape[:2]
            box = [max(0, round(min(p.x for p in pts))), max(0, round(min(p.y for p in pts))),
                   min(w, round(max(p.x for p in pts))), min(h, round(max(p.y for p in pts)))]
            if box[2] - box[0] < 2 or box[3] - box[1] < 2:
                continue
            raster = _plain({"clip": {"src": box, "dst": box[:2], "cut": True, "erase": True}, "xref": info["xref"]})
            recs.append(EditRecord(uuid.uuid4().hex[:12], _now(), pno, -1, 0, 0, "", "", "align_left", True, True,
                                   "text", "raster", raster))
        return recs, pictures

    def _erase(self, pno: int, user, lines: bool = False):
        """The edits that erase the part ``user`` of the page, and what is left (characters,
        pictures); with ``lines`` also the lines and shapes wholly in it."""
        from .edit_session import EditRecord, _now

        if self.scanned(pno):
            x0, y0, x1, y1 = self._px_box(pno, self._mu(pno, user))
            if x1 - x0 < 2 or y1 - y0 < 2:
                raise ValueError("the part to erase is empty")
            raster = {"clip": {"src": [x0, y0, x1, y1], "dst": [x0, y0], "cut": True, "erase": True}}
            mu = self._mu(pno, user)
            drop = self.hidden_drop(pno, mu, painted=True)  # the text over the scan goes with it
            if drop:
                raster["hidden_drop"] = drop
            recs = [EditRecord(uuid.uuid4().hex[:12], _now(), pno, -1, 0, 0, "", "", "align_left", True, True,
                               "text", "raster", raster)]
            more, pictures = self._erase_pictures(pno, mu, skip=self.s.page_image(pno).xref)
            return recs + more + self._drop_lines(pno, mu, lines), 0, pictures
        return self._erase_pdf(pno, self._mu(pno, user), lines)

    def _plan(self, page: int, src_page: int, src_user, dst_user, cut: bool, erase: bool, lines: bool = False,
              upper: bool = False, force: bool = False):
        """(edits, what to show: (page, mu rect, pixels or None), notes)."""
        from .edit_session import EditRecord, _now

        if upper:
            return self._upper(page, src_user, force), None, (0, 0)
        if erase:
            recs, locked, pictures = self._erase(page, src_user, lines)
            if not recs:
                raise ClipError("unsupported", "there is nothing in the part that can be erased"
                                if not locked else "the text there cannot be edited")
            return recs, None, (locked, pictures)
        src = self._mu(src_page, src_user)
        dst = self._mu(page, dst_user)
        scan_dst, scan_src = self.scanned(page), self.scanned(src_page)
        rec, piece, px = self._piece(src_page, src, page, dst, scan_dst, scan_only=scan_src)
        texts = []
        if not scan_dst and not scan_src:
            rec, texts = self._vector(src_page, src, page, dst)  # its invisible text is in the form
        elif scan_src:  # the scan's pixels, and what is drawn over it as it is: text stays text
            taken = []
            if self.drawn_over(src_page, src):
                texts, taken = self._texts(src_page, src, page, self._onto(src_page, src, page, dst))
            over = self.over(src_page, src, page, dst, taken)
            if over:
                rec["over"] = over
        else:
            hidden = self.hidden(src_page, src, page, dst)
            if hidden:
                rec["hidden"] = hidden
        if scan_dst:
            paste = EditRecord(uuid.uuid4().hex[:12], _now(), page, -1, 0, 0, "", "", "align_left", True, True,
                               "text", "raster", rec)
        else:
            paste = EditRecord(uuid.uuid4().hex[:12], _now(), page, -1, 0, 0, "", "", "align_left", True, True,
                               "text", "paste", rec)
        recs, left = [paste, *texts], (0, 0)
        if cut:  # its own place, as the page was before the paste
            gone, locked, pictures = self._erase(src_page, src_user, lines)
            recs = gone + recs if src_page == page else recs + gone
            left = (locked, pictures)
        return recs, (page, dst, piece, px), left

    # ------------------------------------------------------------ preview and commit

    def preview(self, page: int, src_page: int, src_user, dst_user, cut: bool, erase: bool, out_dir: Path,
                lines: bool = False, upper: bool = False, force: bool = False) -> dict:
        import cv2

        from ..render.objects import Block, cut as cut_out, paper_colour

        s = self.s
        with s._open():
            recs, shown, _ = self._plan(page, src_page, src_user, dst_user, cut, erase, lines, upper, force)
            res = {"status": "ok", "detail": "", "overflow_px": 0.0, "banked": 0, "layout": "align_left"}
            if erase or upper:
                mu = self._mu(page, src_user)
                for r in recs:
                    if upper and r.engine == "drop":
                        mu |= pymupdf.Rect(r.raster["rect"])  # (what the frame cut goes too)
                img = (self._seen_with if upper else self._erased_view)(page, mu, recs)
                rect = mu
            else:
                pno, rect, piece, px = shown
                if px is not None:  # on a scan: darker wins, as the edit will do
                    x0, y0, x1, y1 = px
                    pixels = s.page_image(pno).pixels.copy()
                    pixels[y0:y1, x0:x1] = np.minimum(pixels[y0:y1, x0:x1], piece)
                    img = self._view(pno, pixels, rect)
                else:
                    seen = self._shown(pno, rect)
                    w, h = max(2, round(seen.width * PREVIEW_SCALE)), max(2, round(seen.height * PREVIEW_SCALE))
                    under = self._render(pno, rect, w, h).astype(np.float32)
                    rgb, alpha = cut_out(piece, Block((0, 0, piece.shape[1], piece.shape[0])), paper_colour(piece))
                    over = cv2.resize(cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR), (w, h), interpolation=cv2.INTER_AREA)
                    a = cv2.resize(alpha, (w, h), interpolation=cv2.INTER_AREA).astype(np.float32)[..., None] / 255
                    img = (under * (1 - a) + over.astype(np.float32) * a).clip(0, 255).astype(np.uint8)
            out_dir.mkdir(parents=True, exist_ok=True)
            f = out_dir / f"preview_{uuid.uuid4().hex[:12]}.png"
            imwrite(f, img)
            res.update(file=str(f), rect=s._rect_to_user(page, tuple(rect)), w=int(img.shape[1]), h=int(img.shape[0]))
            return res

    def _erased_view(self, pno: int, mu: pymupdf.Rect, recs) -> np.ndarray:
        """The part as erasing it will leave it: on a scan the erasing itself, on PDF text
        the page with those characters and the pictures' part redacted (the pictures'
        fill is the paper's colour only once applied)."""
        s = self.s
        if self.scanned(pno):
            o, pix = s._raster_apply(s.page_image(pno), recs[0].raster, "", "", "align_left", True)
            if o.status != "ok" or pix is None:
                raise ClipError("complex_background", o.detail or "the paper around it is too varied to fill")
            return self._view(pno, pix, mu)
        tmp = pymupdf.open()
        try:
            tmp.insert_pdf(s.doc, from_page=pno, to_page=pno)
            page = tmp[0]
            m = s.editor.page_model(pno)
            for r in recs:
                if r.engine == "pdf_text":
                    for g in m.by_op.get(r.op, []):
                        if r.start <= g.index < r.end:
                            cx, cy = (g.bbox[0] + g.bbox[2]) / 2, (g.bbox[1] + g.bbox[3]) / 2
                            page.add_redact_annot(pymupdf.Rect(cx - 0.1, cy - 0.1, cx + 0.1, cy + 0.1), fill=False)
            for info in page.get_image_info(xrefs=True):
                part = pymupdf.Rect(info["bbox"]) & mu
                if not part.is_empty:
                    page.add_redact_annot(part, fill=False)
            for r in recs:
                if r.engine == "drop":  # (the copy has its own object numbers: found again by place and name)
                    for a in list(page.annots()) + list(page.widgets()):
                        if mu.contains(pymupdf.Rect(a.rect * page.derotation_matrix).normalize()
                                       if page.rotation else a.rect):
                            (page.delete_widget if isinstance(a, pymupdf.Widget) else page.delete_annot)(a)
                    drop_objects(tmp, 0, (), r.raster.get("forms", ()), lambda *a: None, {})
                    if r.raster.get("lines"):
                        hide_lines(tmp, 0, pymupdf.Rect(r.raster["lines"]))
            page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_PIXELS, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)
            pix = page.get_pixmap(matrix=pymupdf.Matrix(PREVIEW_SCALE, PREVIEW_SCALE), clip=self._shown(pno, mu),
                                  alpha=False)
            return _bgr(pix)
        finally:
            tmp.close()

    def commit(self, page: int, src_page: int, src_user, dst_user, cut: bool, erase: bool, lines: bool = False,
               upper: bool = False, force: bool = False):
        """Add the edits as one step. (result dict, ApplyReport)."""
        from ..render.lift import LOOK
        from .edit_session import _Cmd

        s = self.s
        with s._open():
            self._look = False
            recs, _, (locked, pictures) = self._plan(page, src_page, src_user, dst_user, cut, erase, lines, upper, force)
            cmd = _Cmd("batch", None, None, recs)
            s._do(cmd)
            s._undo.append(cmd)
            s._redo.clear()
            report = s._replay({r.page for r in recs})
            bad = [r for r in recs if report.statuses.get(r.id, "ok") != "ok"]
            if bad:
                note = f"{len(bad)} of the {len(recs)} changes could not be made"
            elif locked or pictures:
                note = f"{locked} characters and {pictures} pictures there cannot be edited and stay"
            else:
                note = LOOK if self._look else ""
            return {"status": "ok", "detail": note, "edit_id": recs[0].id, "overflow_px": 0.0}, report
