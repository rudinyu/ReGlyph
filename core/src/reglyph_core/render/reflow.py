"""Push the text of a paragraph in a picture on to its next lines (ADR 0022, step 3).

1. The line is edited by its own editor on a copy of the picture where it has all
   the room it needs: paper is put after its end (``_canvas``). Only the characters
   that are new are taken from there; the line's others are its own pixels.
2. What no longer fits is cut off where a line may be broken and goes to the start of
   the next line, whose own text moves along, and so on down to a line with room.
   Pieces are moved as they are, by whole pixels: nothing is drawn anew. Going the
   other way (``pull``), room left at the end of a line is filled from the next.
3. A line more than there was is started only on clear paper.

Columns of vertical text are turned by 90 degrees first, so that the first column is
the first line and one piece of code does both. A page that is a little tilted is
followed: places are worked out level, and lead back to the pixels of the page.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace

import cv2
import numpy as np

from ..text.wrap import can_break
from . import interrupt
from .column_edit import Column, NotCells, _wave, fills_cell, measure, plan
from .raster_edit import LineGeometry, RasterOutcome, _ink, _ink_params, erase_line, params_from_dict

BAND = 0.72  # of the print's height: rows on either side of the middle that belong to a line
FIT = 0.15  # of a character: a line may run over its edge by this much
CLEAR = 0.0015  # of an area: more ink than this is not dust
OPENS = "（「『【《〈〔［｛“‘(["  # marks that stand in the right half of their room
MAX_NEW_LINES = 3
IN_THE_WAY = "something else is printed among the lines of this paragraph"
NO_ROOM = "there is no clear paper below the paragraph for {n} characters"
NO_CUT = "the characters of these lines touch, and cannot be told apart"
NO_PARAGRAPH = "the lines around this one do not make a paragraph"


class Stop(Exception):
    def __init__(self, status: str, detail: str, px: float = 0.0):
        super().__init__(detail)
        self.outcome = RasterOutcome(status, detail, px)


# ------------------------------------------------------------------ the frame

@dataclass(frozen=True)
class Frame:
    """The picture as lines from top to bottom (``turned``: it was columns), and the
    tilt of its lines."""

    vertical: bool
    width: int  # of the picture
    angle: float = 0.0  # radians, downwards along the line

    def turn(self, img: np.ndarray) -> np.ndarray:
        return np.ascontiguousarray(np.rot90(img)) if self.vertical else img

    def back(self, img: np.ndarray) -> np.ndarray:
        return np.ascontiguousarray(np.rot90(img, -1)) if self.vertical else img

    def quad(self, q) -> list[tuple[float, float]]:
        if not self.vertical:
            return [tuple(p) for p in q]
        t = [(y, self.width - x) for x, y in q]
        return [t[1], t[2], t[3], t[0]]

    def box(self, b) -> tuple[float, float, float, float]:
        return (b[1], self.width - b[2], b[3], self.width - b[0]) if self.vertical else tuple(b)

    def level(self, x: float, y: float) -> tuple[float, float]:
        c, s = math.cos(self.angle), math.sin(self.angle)
        return x * c + y * s, y * c - x * s

    def step(self, along: float, down: float) -> tuple[int, int]:
        """A move worked out level, in whole pixels of the turned picture."""
        c, s = math.cos(self.angle), math.sin(self.angle)
        return int(round(along * c - down * s)), int(round(along * s + down * c))


def frame_of(quads, vertical: bool, width: int) -> Frame:
    f = Frame(vertical, width)
    tilt = []
    for q in quads:
        (ax, ay), (bx, by), (cx, cy), (dx, dy) = f.quad(q)
        long = (bx + cx - ax - dx) / 2
        if long > 4 * abs(dy - ay):
            tilt.append((math.atan2((by + cy - ay - dy) / 2, long), long))
    if not tilt:
        return f
    tilt.sort()
    half, at = sum(w for _, w in tilt) / 2, 0.0
    for a, w in tilt:  # the median, by length: short lines tell little
        at += w
        if at >= half:
            return Frame(vertical, width, a)
    return f


def row_of(f: Frame, img: np.ndarray, quad, text: str):
    """A line of the page for ``text.paragraph``: from its first ink to its last (the
    boxes OCR gives have room around them, now more, now less)."""
    from ..text.paragraph import OPENING, Row

    q, mid, size = f.quad(quad), _middle(f.quad(quad)), _height(f.quad(quad))
    x0, x1 = float((q[0][0] + q[3][0]) / 2), float((q[1][0] + q[2][0]) / 2)
    band, _r, cols = _take(img, f, mid, max(2, int(0.35 * size)), int(x0), int(math.ceil(x1)))
    if band.size:
        on = np.nonzero(_level_ink(band).sum(axis=0) > 0)[0]
        if len(on):
            x0, x1 = float(cols[0][on[0]]), float(cols[0][on[-1]] + 1)
    if text[:1] in OPENING:
        x0 -= 0.5 * size
    left, down = f.level(x0, mid[1] + math.tan(f.angle) * (x0 - mid[0]))
    return Row(text, left, f.level(x1, mid[1] + math.tan(f.angle) * (x1 - mid[0]))[0], down, size)


# ------------------------------------------------------------------ the characters of a line

@dataclass
class Cells:
    """A line's characters, in the turned picture: where each starts and ends with the
    room it takes, and the pixel column it can be cut off before."""

    text: str
    start: list[float]
    end: list[float]
    tail: list[float]  # where it ends when it is the last of a line: a mark's ink, not its cell
    cut: list[int | None]  # one more than characters; None where they cannot be told apart
    mid: tuple[float, float]  # the middle of the line: a point, the tilt gives the rest
    size: float
    image: np.ndarray = field(repr=False)


def _middle(q) -> tuple[float, float]:
    a = np.array(q, np.float64)
    return float(a[:, 0].mean()), float(a[:, 1].mean())


def _height(q) -> float:
    a = np.array(q, np.float64)
    return float((np.linalg.norm(a[0] - a[3]) + np.linalg.norm(a[1] - a[2])) / 2)


def _band_rows(f: Frame, mid, cols: np.ndarray) -> np.ndarray:
    return np.round(mid[1] + math.tan(f.angle) * (cols - mid[0])).astype(int)


def _take(img: np.ndarray, f: Frame, mid, half: int, a: int, z: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The band of a line between columns a and z: pixels, and the row and column of
    each; rows follow the tilt."""
    cols = np.arange(max(0, a), min(img.shape[1], z))
    rows = _band_rows(f, mid, cols)[None, :] + np.arange(-half, half + 1)[:, None]
    grid = np.broadcast_to(cols, rows.shape)
    return img[np.clip(rows, 0, img.shape[0] - 1), grid], rows, grid


def _level_ink(band: np.ndarray) -> np.ndarray:
    level, light = _ink_params(band)
    return _ink(band, None, level, light) > 0


def _cells_row(f: Frame, img: np.ndarray, quad, chars) -> Cells:
    """The characters of a horizontal line, from the boxes of its reading."""
    from ..fonts.match import CharBox, _binarize, _snap_to_gaps

    q, mid, size = f.quad(quad), _middle(f.quad(quad)), _height(f.quad(quad))
    half = int(BAND * size)
    boxes = [(c, f.box(b)) for c, b, *_ in chars]
    x0, x1 = int(min(b[0] for _, b in boxes) - size), int(max(b[2] for _, b in boxes) + size)
    x0 = max(0, x0)
    band, _r, _c = _take(img, f, mid, half, x0, x1)
    gray = cv2.cvtColor(band, cv2.COLOR_BGR2GRAY)
    near = _snap_to_gaps(_binarize(gray), [CharBox(c, (b[0] - x0, half - size / 2, b[2] - x0, half + size / 2))
                                           for c, b in boxes])
    on = _level_ink(band).sum(axis=0)
    text = "".join(c for c, _ in boxes)
    ink: list[tuple[float, float] | None] = []
    for (c, _b), n in zip(boxes, near):
        a, z = max(0, int(n[0])), min(len(on), int(math.ceil(n[2])))
        xs = np.nonzero(on[a:z])[0]
        ink.append(None if c.isspace() or not len(xs) else (float(a + xs[0]), float(a + xs[-1] + 1)))
    n = len(text)
    cut: list[int | None] = []
    for i in range(n + 1):
        before = next((ink[j][1] for j in range(i - 1, -1, -1) if ink[j]), None)
        after = next((ink[j][0] for j in range(i, n) if ink[j]), None)
        if before is None:
            cut.append(max(0, int((after or 0) - 0.3 * size)))
        elif after is None:
            cut.append(min(len(on), int(math.ceil(before + 0.3 * size))))
        else:
            lo, hi = int(min(before, after)) - 1, int(math.ceil(max(before, after))) + 1
            want = (before + after) / 2
            near_ = sorted(range(max(0, lo), min(len(on) - 1, hi) + 1), key=lambda x: (on[x], abs(x - want)))
            cut.append(near_[0] if near_ and on[near_[0]] <= 0.08 * size else None)
    # a box may reach into its neighbour: a word starts and ends at the ink next to the cut
    for i, at in enumerate(cut):
        if at is None:
            continue
        for j, side_ in ((i, 1), (i - 1, -1)):
            if not 0 <= j < n or not ink[j]:
                continue
            part = np.nonzero(on[at:int(ink[j][1])] if side_ > 0 else on[int(ink[j][0]):at])[0]
            if not len(part):
                continue
            a, z = ink[j]
            ink[j] = (float(at + part[0]), z) if side_ > 0 else (a, float(int(a) + part[-1] + 1))
    han = [i for i, c in enumerate(text) if fills_cell(c) and ink[i]]
    steps = [(sum(ink[j]) - sum(ink[i])) / 2 for i, j in zip(han, han[1:]) if j == i + 1]
    wide = float(np.median(steps)) if len(steps) >= 2 else size
    if not 0.6 * size < wide < 1.8 * size:
        wide = size
    side = 0.04 * size
    start, end = [0.0] * n, [0.0] * n
    for i, c in enumerate(text):
        if ink[i] is None:
            continue
        a, z = ink[i]
        if fills_cell(c):
            a, z = (a + z - wide) / 2, (a + z + wide) / 2
        else:
            a, z = a - side, z + side
        start[i], end[i] = a, z
    for i, c in enumerate(text):  # marks take the room up to their neighbours, a whole cell at most
        if ink[i] is None or fills_cell(c):
            continue
        free_l = end[i - 1] if i and ink[i - 1] else None
        free_r = start[i + 1] if i + 1 < n and ink[i + 1] else None
        if ord(c) < 0x2E80 and c not in "“”‘’…—·" and not (  # read as （ or as (, by the room it has
                c in "()[],.;:!?" and 0 < i < n - 1 and fills_cell(text[i - 1]) and fills_cell(text[i + 1])
                and free_l is not None and free_r is not None and 0.75 * wide < free_r - free_l < 1.3 * wide):
            continue
        if free_l is not None:
            start[i] = min(ink[i][0], free_l)
        if free_r is not None and (free_l is None or free_r - free_l < 1.3 * wide):
            end[i] = max(ink[i][1], free_r)
        else:
            end[i] = max(ink[i][1], start[i] + wide)
        if free_l is None:
            start[i] = min(ink[i][0], end[i] - wide)
    for i in range(n):  # blanks, between what they part
        if ink[i] is None:
            a = end[i - 1] if i else (start[1] if n > 1 else 0.0)
            z = next((start[j] for j in range(i + 1, n) if ink[j]), a + 0.3 * size)
            start[i], end[i] = a, max(a, z)
    tail = [x0 + (r[1] if r else z) for r, z in zip(ink, end)]
    return Cells(text, [v + x0 for v in start], [v + x0 for v in end], tail, [c if c is None else c + x0 for c in cut],
                 mid, size, img)


def _cells_column(f: Frame, img: np.ndarray, quad, text: str, col: Column, at, cuts) -> Cells:
    """The same for a column: its cells say it all. ``at``: the cell of each character,
    ``cuts(k)``: the row before cell k."""
    start, end, tail, cut = [], [], [], []
    for i, k in enumerate(at):
        same = [j for j, m in enumerate(at) if m == k]
        part = col.pitch / len(same)
        a = col.start + k * col.pitch + same.index(i) * part
        start.append(a)
        end.append(a + part)
        tail.append(a + part * (0.95 if fills_cell(text[i]) else 0.5))
        cut.append(cuts(k) if same[0] == i else None)
    cut.append(cuts(at[-1] + 1))
    return Cells(text, start, end, tail, cut, _middle(f.quad(quad)), col.pitch, img)


def _own_cells(f: Frame, native: np.ndarray, turned: np.ndarray, quad, chars) -> Cells:
    text = "".join(c for c, *_ in chars)
    if not f.vertical:
        return _cells_row(f, turned, quad, chars)
    col = measure(native, quad, chars)
    return _cells_column(f, turned, quad, text, col, col.cells, lambda k: col.cuts[min(k, col.count)])


def _edited_cells(f: Frame, turned: np.ndarray, rec: dict, old: str, new: str, was: Cells) -> Cells:
    """The characters of the line as it was edited (``was``: before), those that stayed or
    moved where they were or moved to, the new ones where the type puts them."""
    if f.vertical:
        col = Column.of(rec["column"])
        todo = plan(col, old, new)
        cuts = {}
        for k0, k1, s in todo.runs:
            for k in range(k0, k1 + 1):
                cuts.setdefault(k + s, col.cuts[k] + col.by(s))
        return _cells_column(f, turned, rec["quad"], new, col, todo.at, lambda k: cuts.get(k, col.top(k)))
    from .text_renderer import render

    p = params_from_dict(rec["params"])
    xs = render(new, p).char_x
    size = was.size
    a = 0
    while a < min(len(old), len(new)) and old[a] == new[a]:
        a += 1
    c = 0
    while c < min(len(old), len(new)) - a and old[-1 - c] == new[-1 - c]:
        c += 1
    middle = [(s + e) / 2 for s, e in zip(was.start, was.end)]
    # the end of the ink, before and now: what follows the change moved by the difference
    q = f.quad(rec["quad"])
    half = int(BAND * size)

    def ink_end(img) -> float:
        lo = int(min(x for x, _ in q))
        band, _r, _c = _take(img, f, was.mid, half, lo, img.shape[1])
        on = np.nonzero(_level_ink(band).sum(axis=0) > 1)[0]
        return float(lo + on[-1] + 1) if len(on) else 0.0

    shift = ink_end(turned) - _last_ink(was, f, half)
    wide = [(1.0 if ord(ch) > 0x2E7F else 0.5) * size for ch in new]
    boxes = []
    for j, ch in enumerate(new):
        if j < a:
            m = middle[j]
        elif c and j >= len(new) - c:
            m = middle[len(old) - (len(new) - j)] + shift
        else:
            nxt = xs[j + 1] if j + 1 < len(xs) else xs[j] + wide[j]
            base = (middle[a - 1] - (xs[a - 1] + xs[a]) / 2) if a else rec["origin"][0]
            m = base + (xs[j] + nxt) / 2
        boxes.append([ch, (m - wide[j] / 2, was.mid[1] - size / 2, m + wide[j] / 2, was.mid[1] + size / 2), 1.0])
    return _cells_row(f, turned, rec["quad"], boxes)


def _last_ink(c: Cells, f: Frame, half: int) -> float:
    a, z = int(c.start[0]), int(math.ceil(c.end[-1] + 0.3 * c.size))
    band, _r, _c = _take(c.image, f, c.mid, half, a, z)
    on = np.nonzero(_level_ink(band).sum(axis=0) > 1)[0]
    return float(max(0, a) + on[-1] + 1) if len(on) else c.end[-1]


# ------------------------------------------------------------------ which piece goes where

BLANK, NEW = -1, -2


@dataclass(frozen=True)
class Item:
    line: int  # NEW: of the edited line as drawn; BLANK: put between two words
    k: int
    char: str
    width: float  # up to the next character
    last: float  # ... when it is the last of its line


def _items(n: int, c: Cells) -> list[Item]:
    out = []
    for k, ch in enumerate(c.text):
        nxt = c.start[k + 1] if k + 1 < len(c.text) else c.end[k]
        out.append(Item(n, k, ch, max(0.0, nxt - c.start[k]), max(0.0, c.tail[k] - c.start[k])))
    return out


def _first_line(old: Cells, new: Cells | None, keep: int, end: int, more: int) -> list[Item]:
    """The edited line: ``keep`` characters of the old one, new ones, and its last ``end``
    (``more`` of which come after the piece that was drawn)."""
    own = _items(0, old)
    drawn = _items(NEW, new)[keep:len(new.text) + more - end] if new else []
    if drawn and end:  # what follows is no longer what followed it there
        k = drawn[-1].k
        drawn[-1] = replace(drawn[-1], width=max(0.0, new.end[k] - new.start[k]))
    return [*own[:keep], *drawn, *(own[len(own) - end:] if end else [])]


def _shared(old: Cells, text: str, least: int, new: Cells | None = None) -> tuple[int, int]:
    """How many characters at the start and at the end of ``text`` are the old line's, up to
    where both that and the line as drawn (``new``) can be cut. The last ``least`` are not in
    the piece that was drawn."""
    a, n, m = 0, len(old.text), len(text)
    while a < min(n, m) and old.text[a] == text[a]:
        a += 1
    c = least
    while c < min(n, m) - a and old.text[-1 - c] == text[-1 - c]:
        c += 1
    while a and (old.cut[a] is None or new and new.cut[a] is None):
        a -= 1
    while c > least and (old.cut[n - c] is None or new and new.cut[m - c] is None):
        c -= 1
    return a, c


def _only_shorter(old: Cells, text: str, a: int, c: int) -> bool:
    """Whether nothing in ``text`` is new, only left out: then nothing has to be drawn."""
    return a + c == len(text) and (not c or old.cut[len(old.text) - c] is not None)


def _head(c: Cells, n: int) -> Cells:
    return replace(c, text=c.text[:n], start=c.start[:n], end=c.end[:n], tail=c.tail[:n], cut=c.cut[:n + 1])


def _blank(cells: list[Cells]) -> float:
    """The room between two words of these lines."""
    wide = [c.start[k + 1] - c.end[k - 1] for c in cells for k, ch in enumerate(c.text)
            if ch.isspace() and 0 < k < len(c.text) - 1]
    return float(np.median(wide)) if wide else 0.22 * cells[0].size


def _join(a: list[Item], b: list[Item], blank: float) -> list[Item]:
    """Two runs of text one after the other: words of the end of a line and the start of
    the next are parted by a blank."""
    if a and b and all(ord(x.char) < 0x2E80 and not x.char.isspace() for x in (a[-1], b[0])) \
            and a[-1].char != "-":
        return [*a, Item(BLANK, 0, " ", blank, 0.0), *b]
    return [*a, *b]


def _width(items: list[Item]) -> float:
    n = len(items)
    while n and items[n - 1].char.isspace():
        n -= 1
    return sum(i.width for i in items[:n - 1]) + items[n - 1].last if n else 0.0


def _break(items: list[Item], room: float, cells: dict[int, Cells]) -> int:
    """How many of ``items`` stay on a line of this width: broken where ``text.wrap`` allows
    it, and where the characters can be told apart, as pieces are cut out there."""
    text = "".join(i.char for i in items)

    def apart(n: int) -> bool:
        a, b = items[n - 1], items[n]
        return a.line != b.line or b.k != a.k + 1 or cells[b.line].cut[b.k] is not None

    n = len(items) - 1
    while n > 0 and not (_width(items[:n]) <= room and can_break(text, n) and apart(n)):
        n -= 1
    return n


def lay_out(first: list[Item], cells: list[Cells], drawn: Cells | None, lefts: list[float], left: float,
            right: float, pull: bool) -> dict[int, list[Item]]:
    """The items of each line that changes: the edited line (0), whose items are ``first``,
    and those after it; a number past the last line is a new one. Raises Stop."""
    by = {**dict(enumerate(cells)), **({NEW: drawn} if drawn else {})}
    size, blank = cells[0].size, _blank(cells)
    out: dict[int, list[Item]] = {}
    carry: list[Item] = []
    rest = {n: _items(n, c) if n else first for n, c in enumerate(cells)}
    for n in range(len(cells) + MAX_NEW_LINES):
        own = rest.get(n, [])
        if n and not carry and (not pull or n >= len(cells)):
            return out
        room = right - (lefts[n] if n < len(lefts) else left) + FIT * size
        items = _join(carry, own, blank)
        m = n + 1
        while pull and m < len(cells) and _width(items) < room:
            items = _join(items, rest[m], blank)
            rest[m] = []
            m += 1
        stay = len(items) if _width(items) <= room else _break(items, room, by)
        if items and not stay:
            raise Stop("paragraph", NO_CUT)
        out[n], carry = items[:stay], items[stay:]
        while carry and carry[0].char.isspace():
            carry = carry[1:]
        if n and n < len(cells) and [(i.line, i.k) for i in out[n]] == [(n, j) for j in range(len(cells[n].text))]:
            del out[n]  # as it was, and so is all that follows
            return out
    if carry:
        raise Stop("overflow", NO_ROOM.format(n=len(carry)), _width(carry))
    return out


# ------------------------------------------------------------------ the edit

def _canvas(img: np.ndarray, clean: np.ndarray, f: Frame, c: Cells, last: int, extra: int) -> np.ndarray:
    """The picture with ``extra`` more columns, and paper after character ``last`` of the line. The
    paper is the line's own, with the text taken off."""
    H, W = img.shape[:2]
    out = np.empty((H, W + extra, 3), np.uint8)
    out[:, :W] = img
    out[:, W:] = img[:, W - 1:W]
    end = int(math.ceil(c.end[-1] + 0.3 * c.size)) if last == len(c.text) - 1 else \
        c.cut[last + 1] or int(c.end[last])
    half = max(2, int(0.45 * c.size))
    a = max(0, int(max(c.start[0], c.end[-1] - 8 * c.size)))
    tile, _r, _c = _take(clean, f, c.mid, half, a, min(W, int(c.end[-1])))
    cols = np.arange(end, W + extra)
    if not len(cols) or not tile.size:
        return out
    mids = _band_rows(f, c.mid, cols)
    reach = int(1.6 * c.size)
    rows = mids[None, :] + np.arange(-reach, reach + 1)[:, None]
    ok = (rows >= 0) & (rows < H)
    got = tile[_wave(rows.shape[0], tile.shape[0])][:, _wave(len(cols), tile.shape[1])]
    out[rows[ok], np.broadcast_to(cols, rows.shape)[ok]] = got[ok]
    return out


def _erase(work: np.ndarray, quad, seed: str, ignore_stamp: bool) -> np.ndarray:
    o, out = erase_line(work, LineGeometry(tuple(tuple(p) for p in quad), ()), seed, ignore_stamp)
    if o.status != "ok" or out is None:
        raise Stop(o.status, o.detail)
    return out


def edit(pixels: np.ndarray, rec: dict, old: str, new: str, draw, dry_run: bool = False) \
        -> tuple[RasterOutcome, np.ndarray | None]:
    """The page with ``new`` in the place of the line ``old``, and the paragraph's text
    moved on (or back). ``draw(pixels)`` edits the line by itself, with no limit to its
    room. ``rec["reflow"]``: ``lines`` ([quad, chars] each, the edited line and those after
    it), ``before`` and ``after`` (the edited line's text around ``old``, when that is a piece of it), ``mids`` (where each stands), ``left``, ``right``, ``pitch`` (level, in the
    turned picture), ``angle``, ``pull``.
    The outcome says what each line that changed reads now, and where they are."""
    try:
        o, out = _edit(pixels, rec, old, new, draw)
    except Stop as e:
        return e.outcome, None
    except NotCells as e:
        return RasterOutcome("vertical", str(e)), None
    return o, None if dry_run else out


def _edit(pixels, rec, old, new, draw):
    r = rec["reflow"]
    f = Frame(bool(rec.get("column")), pixels.shape[1], r["angle"])
    inverted, stamped = rec.get("inverted", False), bool(rec.get("ignore_stamp"))
    native = 255 - pixels if inverted else pixels
    page = f.turn(native)
    W = page.shape[1]
    cells = [_own_cells(f, native, page, q, c) for q, c in r["lines"]]
    for n, down in enumerate(r["mids"]):
        c = cells[n]
        cells[n] = replace(c, mid=(c.mid[0], c.mid[1] + (down - f.level(*c.mid)[1]) / math.cos(f.angle)))
    here, size = cells[0], cells[0].size
    # 1. the line by itself, with room enough. OCR may give a line in pieces: the edited
    # one, and what is before and after it
    clean = _erase(page, f.quad(r["lines"][0][0]), "reflow", stamped)
    interrupt.check()
    before, more = r.get("before", ""), r.get("after", "")
    was, now = before + old, before + new.strip("\n")
    whole, drawn, banked = bool(rec.get("colors")), None, 0
    keep, end = _shared(here, now + more, len(more))
    if whole and new.strip() or not _only_shorter(here, now + more, keep, end):
        if not new.strip():
            raise Stop("paragraph", NO_CUT)
        extra = int(max(0.0, (len(new) - len(old) + 2) * 1.3 * size + here.end[len(was) - 1] + 3 * size - W)) + 8
        sheet = f.back(_canvas(page, clean, f, here, len(was) - 1, extra))
        o, got = draw(255 - sheet if inverted else sheet)
        if o.status != "ok" or got is None:
            return o, None
        done, banked = f.turn(255 - got if inverted else got), o.banked
        head = _head(here, len(was))
        drawn = _edited_cells(f, done, rec, was, now, head) if old != new else replace(head, image=done)
        drawn = replace(drawn, mid=here.mid)
        keep, end = (0, len(more)) if whole else _shared(here, now + more, len(more), drawn)
    interrupt.check()
    # 2. what goes where
    lefts = [f.level(c.start[0], _row_at(f, c, c.start[0]))[0] for c in cells]
    plain = [v for v, c in zip(lefts[1:], cells[1:]) if c.text[:1] not in OPENS]
    left = float(np.median(plain)) if plain else r["left"] - 0.05 * size
    for n in range(1, len(cells)):  # （ read as (: its room starts where the lines do
        if cells[n].text[:1] in OPENS and 0.15 * size < lefts[n] - left < 0.8 * size:
            cells[n] = replace(cells[n], start=[cells[n].start[0] - (lefts[n] - left), *cells[n].start[1:]])
            lefts[n] = left
    laid = lay_out(_first_line(here, drawn, keep, end, len(more)) if (now + more).strip() else [], cells, drawn,
                   lefts, left, r["right"], bool(r.get("pull")))
    # 3. the lines that change, taken off the page and put back
    out = page.copy()
    half = int(min(BAND * size, 0.5 * r["pitch"]))
    for n in laid:
        if 0 < n < len(cells):
            out = _erase(out, f.quad(r["lines"][n][0]), f"reflow{n}", stamped)
            interrupt.check()
    gone = (clean != page).any(axis=2)
    stay = _kept(laid[0])
    while here.cut[stay] is None:
        stay -= 1
    if stay:  # the start of the edited line, as it was
        gone[:, :here.cut[stay]] = False
    out[gone] = clean[gone]
    mids = [f.level(*c.mid)[1] for c in cells]
    mids += [mids[-1] + (n - len(cells) + 1) * r["pitch"] for n in laid if n >= len(cells)]
    _check_clear(out, clean, f, cells, laid, mids, left, r["right"], half)
    by = {**dict(enumerate(cells)), NEW: drawn}
    for n, items in laid.items():
        at = lefts[n] if n < len(lefts) else left
        for run in _runs(items):
            k = run[0]
            if k.line == 0 and n == 0 and k.k == 0:  # it stayed
                at += sum(i.width for i in run)
                continue
            if k.line != BLANK:
                _put(out, f, by[k.line], run, at, mids[n], half, still=n == 0)
            at += sum(i.width for i in run)
    lines = {n: "".join(i.char for i in items).rstrip() for n, items in laid.items()}
    areas = [_area(f, left if n >= len(lefts) else min(lefts[n], left), r["right"] + 0.5 * size, mids[n], half)
             for n in laid]
    changed = (out != page).any(axis=2)
    if not changed.any():
        return RasterOutcome("ok", banked=banked, lines=lines, areas=areas), pixels.copy()
    result = f.back(out)
    ys, xs = np.nonzero(f.back(changed.astype(np.uint8)))
    box = (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)
    return RasterOutcome("ok", bbox=box, banked=banked, lines=lines, areas=areas), \
        255 - result if inverted else result


def _area(f: Frame, a: float, z: float, mid: float, half: int) -> list[float]:
    """A stretch of a line as a box of the page (x0, y0, x1, y1)."""
    c, s = math.cos(f.angle), math.sin(f.angle)
    pts = [(x * c - y * s, x * s + y * c) for x in (a, z) for y in (mid - half, mid + half)]
    if f.vertical:  # back from the turned picture
        pts = [(f.width - y, x) for x, y in pts]
    return [round(v, 1) for v in (min(x for x, _ in pts), min(y for _, y in pts), max(x for x, _ in pts),
                                  max(y for _, y in pts))]


def past_edge(rec: dict, bbox, width: int) -> bool:
    """Whether an edit of the line alone (what it changed: ``bbox``) runs over the
    paragraph's edge."""
    r = rec["reflow"]
    f = Frame(bool(rec.get("column")), width, r["angle"])
    q = f.quad(r["lines"][0][0])
    b = f.box(bbox)
    return f.level(b[2], _middle(q)[1])[0] > r["right"] + 0.6 * _height(q)


def _row_at(f: Frame, c: Cells, x: float) -> float:
    return c.mid[1] + math.tan(f.angle) * (x - c.mid[0])


def _kept(items: list[Item]) -> int:
    """How many characters of the edited line still start it."""
    n = 0
    for i in items:
        if i.line or i.k != n:
            break
        n += 1
    return n


def _runs(items: list[Item]) -> list[list[Item]]:
    out: list[list[Item]] = []
    for i in items:
        if out and out[-1][-1].line == i.line and i.line != BLANK and out[-1][-1].k + 1 == i.k:
            out[-1].append(i)
        else:
            out.append([i])
    return out


def _put(out: np.ndarray, f: Frame, c: Cells, run: list[Item], at: float, mid: float, half: int, still: bool) -> None:
    """Move a piece of line ``c`` so that it starts at ``at``, on the line at ``mid``: its
    ink, with the soft edge around it. ``still``: on its own line, where a pixel or two is
    no move."""
    while run and run[-1].char.isspace():
        run = run[:-1]
    if not run:
        return
    a, z = c.cut[run[0].k], c.cut[run[-1].k + 1]
    if a is None or z is None:
        raise Stop("paragraph", NO_CUT)
    x0 = c.start[run[0].k]
    along, down = f.level(x0, _row_at(f, c, x0))
    dx, dy = f.step(at - along, mid - down)
    if still and max(abs(dx), abs(dy)) <= max(1, 0.05 * c.size):
        dx = dy = 0
    got, rows, cols = _take(c.image, f, c.mid, half, a, z)
    ink = cv2.dilate(_level_ink(got).astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    r, k = rows + dy, cols + dx
    ok = (r >= 0) & (r < out.shape[0]) & (k >= 0) & (k < out.shape[1])
    if (ink & ~ok).any():
        raise Stop("overflow", NO_ROOM.format(n=len(run)), float(len(run) * c.size))
    # paper a little lighter or darker there: the piece goes along with it
    ground = ok & ~ink
    lift = np.zeros(3)
    if ground.sum() > 50:
        lift = np.median(out[r[ground], k[ground]].astype(np.int16) - got[ground], axis=0)
    if np.abs(lift).max() >= 3:
        got = np.clip(got.astype(np.int16) + np.round(lift).astype(np.int16), 0, 255).astype(np.uint8)
    out[r[ink], k[ink]] = got[ink]


def _check_clear(out, clean, f: Frame, cells, laid, mids, left: float, right: float, half: int) -> None:
    """Nothing but this text may stand where it goes. Raises Stop."""
    size = cells[0].size
    level = _ink_params(_take(cells[0].image, f, cells[0].mid, half, int(cells[0].start[0]), int(cells[0].end[-1]))[0])
    pad = 0.3 * size
    for n, items in laid.items():
        page = out if n else clean
        if n < len(cells):
            c = cells[n]
            mid, reach = c.mid, half
            a, z = c.start[0] - pad, max(c.end[-1], c.end[-1] + right - f.level(c.end[-1], _row_at(f, c, c.end[-1]))[0])
            e = Stop("paragraph", IN_THE_WAY)
        else:
            # all of the line: the blank an indented paragraph starts with is not clear paper
            c, wide = cells[-1], max(_width(items), right - left)
            along, down = f.level(*c.mid)
            dx, dy = f.step(left - along, mids[n] - down)
            mid, reach = (c.mid[0] + dx, c.mid[1] + dy), max(half, int(0.6 * size))
            a, z = mid[0] - pad, mid[0] + wide + pad
            over = [i for m, more in laid.items() if m >= n for i in more]
            e = Stop("overflow", NO_ROOM.format(n=len(over)), sum(i.width for i in over))
            if mid[1] + 0.6 * size >= out.shape[0] or z - pad > out.shape[1]:
                raise e
        band, _rows, _cols = _take(page, f, mid, reach, int(a), int(math.ceil(z)))
        ink = _ink(band, None, *level) > 0
        if ink.mean() > CLEAR and ink.sum() > 6:
            raise e
