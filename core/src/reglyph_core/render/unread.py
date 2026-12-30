"""Characters of a printed line that the reading left out (ADR 0002, ADR 0022).

A horizontal line in a picture is edited by its reading. Ink no character of the
reading accounts for used to be nobody's: when the text before it grew or shrank it
was erased, or stayed where a neighbour was then drawn over it. Here it is found
(``find``), and the line is taken as what it is: stretches of read text (``Item``)
with pieces of unread print between them. Each stretch that changes is edited by the
line editor as a line of its own, and all the others, the unread pieces among them,
are moved along as they are, pixels and all.

Typed in where it was left out, a character is not put in a second time (``settle``):
the ink there is compared with it. What cannot be placed for certain, a piece in the
middle of words that are replaced, say, is refused (``Unsure``) and not guessed.
"""

from __future__ import annotations

import math
import string
import unicodedata
import zlib
from dataclasses import dataclass, replace
from difflib import SequenceMatcher

import cv2
import numpy as np

from ..ocr.seals import seal_content
from . import in_cell, inpaint, interrupt
from .raster_edit import (
    LINE_DONOR_MIN_CONF,
    WEIGHT_MIN_LINE_PX,
    LineGeometry,
    RasterOutcome,
    _erase_with_context,
    _figure,
    _ink,
    _ink_gray,
    _ink_params,
    _kind,
    _line_ink_color,
    _margin,
    _paper,
    _shared,
    _solid,
    _under_stamp,
    apply,
    donor_glyphs,
)
from .text_renderer import RenderParams, composite, render

# Finding (all in parts of the font size)
ROOM = 0.42  # more than one cell from one wide character to the next by this: something stands between
# How much too far apart letters and digits stand when one is missing between them: the two beside it,
# those three further out (one box may be off), and the first two beyond half the width of the print there
GAP = (0.2, 0.15, 0.05)
INSIDE = 0.75  # of the height of a piece of ink lies in the line's rows, or it is another line's
SPECK = 0.0015  # area: less is dust
SMALLEST = (0.006, 0.12)  # area and length of the smallest mark (a point)
OTHER_INK = 60  # gray levels: more colourful (or less) than the line's print by this: a stamp, a pen
APART = 0.7  # farther than this from the first or last character: a sign beside the text, not of it
BRACKET = 0.4  # of a cell: its ink is no wider
NEARER, CLOSE = 0.85, 6  # characters set otherwise fit the font better by this much, so close to the piece
BESIDE = 0.3  # beyond the line's box: not its print
SKIP, NONE, SPLIT, JOINED = 1.5, 1.6, 0.35, 0.25  # costs of ``_align``
# Telling characters by their shape (``like``)
SAME, UNSURE = 0.82, 0.07  # against how alike the line's read characters are to their own drawings
KNOWN = 0.7  # they are less alike than this: the font is another one, and tells nothing for certain
STEP_BACK = 2  # letters a piece may be taken for its neighbour's by
TOUCH = 0.12  # more ink than this where a line is cut goes through a character

ROWS = (0.88, 0.25)  # print whose middle is farther above or below the baseline is another line's

UNPLACED = "a character here was not read; correct the reading first"
TOUCHING = "a character that was not read touches the one beside it; correct the reading first"
LETTERS = string.ascii_letters + string.digits
MARKS = "、，。．,.：；·"


class Unsure(ValueError):
    """Where the unread print belongs in the new text cannot be told."""


def wide(ch: str) -> bool:
    return unicodedata.east_asian_width(ch) in "WF"


@dataclass(frozen=True)
class Piece:
    """Print the reading left out: its first and last column, and the character of the
    reading (its index) it stands before."""

    x0: float
    x1: float
    at: int

    def plain(self) -> list[float]:
        return [round(float(self.x0), 2), round(float(self.x1), 2), int(self.at)]


def pieces(plain) -> list[Piece]:
    """Pieces as recorded with an edit (``Piece.plain``)."""
    return [u if isinstance(u, Piece) else Piece(float(u[0]), float(u[1]), int(u[2])) for u in plain]


# ------------------------------------------------------------------ finding it

def _runs(on: np.ndarray) -> list[tuple[int, int]]:
    edges = np.flatnonzero(np.diff(np.concatenate(([0], on.astype(np.int8), [0]))))
    return [(int(a), int(b)) for a, b in zip(edges[::2], edges[1::2])]


def _row_band(shape, start, slope: float, lh: float) -> np.ndarray:
    """The pixels in the rows of a line that begins at ``start``."""
    ys, xs = np.mgrid[:shape[0], :shape[1]]
    return np.abs(ys - (start[1] + slope * (xs - start[0]))) <= lh / 2


def _align(runs: list[tuple[int, int]], chars: list[tuple[float, float, float]], em: float) -> list[int]:
    """Which ``runs`` of ink are none of ``chars`` ((middle, width of the ink, advance), in
    order). A character may be in several pieces, and several may run together; the
    middles are those of the reading, a few pixels off either way, so the widths count too."""
    n, m = len(chars), len(runs)
    cost = np.full((n + 1, m + 1), np.inf)
    cost[0, 0] = 0
    back: dict[tuple[int, int], tuple[int, int, bool]] = {}

    def off(a: int, b: int, want: float) -> float:
        return max(0.0, abs((runs[a][0] + runs[b][1]) / 2 - want) / em - 0.08) / 0.22

    for i in range(n + 1):
        for j in range(m + 1):
            if not np.isfinite(cost[i, j]):
                continue

            def go(a: int, b: int, more: float, skipped: bool = False) -> None:
                if cost[i, j] + more < cost[a, b]:
                    cost[a, b] = cost[i, j] + more
                    back[a, b] = (i, j, skipped)

            if j < m:
                go(i, j + 1, SKIP, True)
            if i < n:
                go(i + 1, j, NONE)
            if i == n or j == m:
                continue
            for k in range(1, min(3, m - j) + 1):  # one character, in k pieces
                off_width = abs(runs[j + k - 1][1] - runs[j][0] - chars[i][1]) / em
                go(i + 1, j + k, off_width / (0.2 if k == 1 else 0.12) + off(j, j + k - 1, chars[i][0]) + SPLIT * (k - 1))
            for k in range(2, min(5, n - i) + 1):  # k characters run together
                some = chars[i:i + k]
                side = sum((c[2] - c[1]) / 2 for c in (some[0], some[-1]))
                off_width = abs(runs[j][1] - runs[j][0] - sum(c[2] for c in some) + side) / em
                go(i + k, j + 1, off_width / 0.25 + off(j, j, (some[0][0] + some[-1][0]) / 2) + JOINED * (k - 1))
    out, at = [], (n, m)
    while at != (0, 0):
        i, j, skipped = back[at]
        if skipped:
            out.append(j)
        at = (i, j)
    return out[::-1]


def find(pixels: np.ndarray, quad, chars, p: RenderParams, corrected=(), sure: bool = True) -> list[Piece]:
    """The print of the line in ``quad`` that none of ``chars`` ((char, box, confidence))
    accounts for, left to right. ``pixels`` with dark ink; ``p`` reproduces the line.
    ``corrected``: the characters (indexes) whose reading the user typed. Nothing is missing
    among those, and where each one is was only guessed. Not ``sure``: also what may be a broken
    stroke, where the characters stand no further apart than they should."""
    q = np.array(quad, np.float32)
    lh = float(max(np.linalg.norm(q[0] - q[3]), np.linalg.norm(q[1] - q[2])))
    read = [(i, c, b) for i, (c, b, *_) in enumerate(chars) if not c.isspace()]
    em = float(np.clip(p.size_px, 0.5 * lh, 1.2 * lh))
    if not read or lh < 6:
        return []
    H, W = pixels.shape[:2]
    pad = int(0.6 * lh) + 2
    x0, x1 = int(max(0, q[:, 0].min() - pad)), int(min(W, q[:, 0].max() + pad))
    y0, y1 = int(max(0, q[:, 1].min() - pad)), int(min(H, q[:, 1].max() + pad))
    crop = pixels[y0:y1, x0:x1]
    if crop.shape[0] < 4 or crop.shape[1] < 4:
        return []
    ink = _ink(crop, slice(pad // 2, max(pad // 2 + 1, crop.shape[0] - pad // 2)))
    clean = cv2.bitwise_and(ink, cv2.bitwise_not(inpaint.rules(ink, lh)))
    left, right = (q[0] + q[3]) / 2 - (x0, y0), (q[1] + q[2]) / 2 - (x0, y0)
    slope = float((right[1] - left[1]) / max(1.0, right[0] - left[0]))
    n, labels, stats, mids = cv2.connectedComponentsWithStats(clean, connectivity=8)
    keep = np.zeros(n, bool)
    chroma = crop.max(axis=2).astype(np.int16) - crop.min(axis=2)
    own = np.zeros(clean.shape, bool)
    for _, _, b in read:
        own[:, max(0, int(b[0]) - x0):max(0, int(math.ceil(b[2])) - x0)] = True
    own &= (clean > 0) & _row_band(clean.shape, left, slope, lh)
    usual = float(np.median(chroma[own])) if own.any() else 0.0
    for k in range(1, n):
        _x, y, _w, h, area = stats[k]
        mid = left[1] + slope * (mids[k][0] - left[0])
        keep[k] = min(y + h, mid + lh / 2) - max(y, mid - lh / 2) >= INSIDE * h and h <= 1.15 * lh \
            and area >= SPECK * em * em \
            and abs(float(np.median(chroma[labels == k])) - usual) <= OTHER_INK  # a stamp's
    on = keep[labels]

    def printed(a: int, b: int) -> bool:
        part = on[:, a:b]
        rows = np.nonzero(part.any(axis=1))[0]
        return len(rows) > 0 and part.sum() >= SMALLEST[0] * em * em \
            and max(b - a, rows[-1] - rows[0] + 1) >= SMALLEST[1] * em \
            and left[0] - BESIDE * em <= (a + b) / 2 <= right[0] + BESIDE * em

    runs = [r for r in _runs(on.any(axis=0)) if printed(*r)]
    mid = [(b[0] + b[2]) / 2 - x0 for _, _, b in read]
    full = [wide(c) for _, c, _ in read]
    steps = sorted(b - a for a, b, f, g in zip(mid, mid[1:], full, full[1:]) if f and g)
    pitch = float(np.clip(steps[(len(steps) - 1) // 3] if steps else em, 0.9 * em, 2.0 * em))

    # a wide bracket's ink is all on one side of its cell, and its box is often on that ink: with
    # the cell around it, the digit beside it would be the bracket's
    for i, (_, c, _b) in enumerate(read):
        side = 1 if c in "（「『【〔《〈" else -1 if c in "）」』】〕》〉" else 0
        some = [r for r in runs if side and abs((r[0] + r[1]) / 2 - mid[i]) <= 0.5 * pitch
                and r[1] - r[0] <= BRACKET * pitch]
        if some:
            a, b = min(some, key=lambda r: abs((r[0] + r[1]) / 2 - mid[i]))
            mid[i] = (a + b) / 2 - side * 0.3 * pitch

    def owned(r: tuple[int, int]) -> bool:  # wide characters take the ink of their cells
        return any(2 * (min(r[1], c + pitch / 2) - max(r[0], c - pitch / 2)) >= r[1] - r[0]
                   for c, f in zip(mid, full) if f)

    free = [r for r in runs if not owned(r)]
    got: list[tuple[int, int]] = []
    k = 0
    while k <= len(read):  # what stands between one wide character and the next
        j = k
        while j < len(read) and not full[j]:
            j += 1
        a, b = mid[k - 1] if k else -math.inf, mid[j] if j < len(read) else math.inf
        some = [r for r in free if a < (r[0] + r[1]) / 2 < b]
        if j > k:
            cells = []
            for i in range(k, j) if some else ():
                r = render(read[i][1], p)
                cols = np.nonzero(_solid(r.coverage).any(axis=0))[0]
                across = float(cols[-1] - cols[0] + 1) if len(cols) else 0.1 * em
                cells.append((mid[i], across, max(across, r.advance)))
            got += [some[i] for i in _align(some, cells, em)] if some else []
        elif b - a >= (1 + ROOM) * pitch and all(  # nor is it one box that is off: so far from the next one too
                abs(mid[y] - mid[x]) >= (2 + ROOM) * pitch for x, y in ((k - 1, j + 1), (j, k - 2))
                if 0 <= x < len(read) and 0 <= y < len(read) and full[x] and full[y]):
            got += some
            hole = (int(a + 0.6 * pitch), int(b - 0.6 * pitch)) if math.isfinite(b - a) else (0, 0)
            if not some and hole[1] - hole[0] >= 0.3 * em and on[:, slice(*hole)].any(axis=0).mean() >= 0.5:
                # it runs into its neighbours: cut where they have the least ink
                mass = on.sum(axis=0)
                cut = [min(range(max(0, int(c - 0.2 * pitch)), int(c + 0.2 * pitch) + 1),
                           key=lambda x, c=c: (mass[min(x, len(mass) - 1)], abs(x - c))) for c in (a + pitch / 2, b - pitch / 2)]
                got.append((cut[0], cut[1]))
        k = j + 1
    joined: list[tuple[int, int]] = []
    for a, b in got:  # the parts of one character
        k = sum(m < (a + b) / 2 for m in mid)
        letters = 0 < k < len(read) and not full[k - 1] and not full[k]  # among letters: rather two of them
        if joined and a - joined[-1][1] < (0.05 if letters else 0.2) * em and b - joined[-1][0] <= 1.05 * em \
                and b - a + joined[-1][1] - joined[-1][0] > 0.4 * em:
            joined[-1] = (joined[-1][0], b)
        else:
            joined.append((a, b))
    # beyond the ends, only what stands as close as the line's characters do
    first, last = read[0][2][0] - x0, read[-1][2][2] - x0
    for r in [r for r in joined if (r[0] + r[1]) / 2 < mid[0]][::-1]:
        if first - r[1] > APART * em:
            joined = [q_ for q_ in joined if q_[0] > r[0]]
            break
        first = r[0]
    for r in [r for r in joined if (r[0] + r[1]) / 2 > mid[-1]]:
        if r[0] - last > APART * em:
            joined = [q_ for q_ in joined if q_[0] < r[0]]
            break
        last = r[1]
    known = set(corrected)

    def beyond(a: int, b: int) -> float:
        """How much further apart two characters stand than when set side by side with those between."""
        some = "".join(c for c, *_ in chars[read[a][0]:read[b][0] + 1])
        r, ends = render(some, p), [render(c, p).advance for c in (some[0], some[-1])]
        return (mid[b] - mid[a] - (r.char_x[len(some) - 1] + ends[1] / 2 - r.char_x[0] - ends[0] / 2)) / em

    def apart(k: int, width: float) -> bool:
        """Is there a gap for a character before place ``k``, where print ``width`` wide stands?"""
        if not sure or not 0 < k < len(read) or full[k - 1] and full[k]:  # (two wide ones have been measured)
            return True
        near = beyond(k - 1, k)
        return near >= GAP[0] and near - width / em / 2 >= GAP[2] \
            and beyond(max(0, k - 4), min(len(read) - 1, k + 3)) >= GAP[1]

    out = []
    for a, b in joined:
        k = sum(m < (a + b) / 2 for m in mid)
        at = read[k][0] if k < len(read) else len(chars)
        if 0 < k < len(read) and at - read[k - 1][0] > 1:  # a blank in the reading: on the wider side
            before, after = a - (read[k - 1][2][2] - x0), (read[k][2][0] - x0) - b
            at = at if before > after else read[k - 1][0] + 1
        if not (0 < k < len(read) and read[k - 1][0] in known and read[k][0] in known) and apart(k, b - a):
            out.append(Piece(a + x0, b + x0, at))
    return out


def _misfit(chars, pieces: list[Piece], where: list[Piece], p: RenderParams) -> float:
    """How far the ``chars`` close to ``where`` stand from where the font sets them, on average
    (parts of the size). Each stretch between ``pieces`` is moved as a whole, and so is one of
    Chinese beside one of letters: the blank between them is often not read."""
    r = render("".join(c for c, *_ in chars), p)
    ends = [*r.char_x[1:], r.advance]
    cuts = {0, len(chars), *(u.at for u in pieces),
            *(i for i in range(1, len(chars)) if wide(chars[i][0]) != wide(chars[i - 1][0]))}
    off: list[float] = []
    for a, b in zip(sorted(cuts), sorted(cuts)[1:]):
        some = [(chars[i][1][0] + chars[i][1][2] - r.char_x[i] - ends[i]) / 2 for i in range(a, b)
                if not chars[i][0].isspace() and any(-CLOSE <= i - u.at < CLOSE for u in where)]
        off += list(np.abs(np.array(some) - np.median(some))) if some else []
    return float(np.mean(off)) / p.size_px if off else 0.0


def better_apart(chars, pieces: list[Piece], moved, between: list[Piece], p: RenderParams) -> bool:
    """Whether the line's characters stand as ``moved``, with unread print ``between`` them, rather
    than as ``chars`` (with ``pieces``): when that is plainly nearer to how the font sets them."""
    return _misfit(moved, between, between, p) < NEARER * _misfit(chars, pieces, between, p)


def around(quad, pieces) -> list[list[float]]:
    """The line's corners with room for ``pieces`` at its ends."""
    tl, tr, br, bl = ([float(v) for v in c] for c in quad)

    def at(a, b, x: float) -> list[float]:
        return [x, a[1] + (x - a[0]) / ((b[0] - a[0]) or 1.0) * (b[1] - a[1])]

    if pieces and (x := min(u.x0 for u in pieces) - 1) < min(tl[0], bl[0]):
        tl, bl = at(tl, tr, x), at(bl, br, x)
    if pieces and (x := max(u.x1 for u in pieces) + 1) > max(tr[0], br[0]):
        tr, br = at(tl, tr, x), at(bl, br, x)
    return [tl, tr, br, bl]


def longest(chars, pieces) -> tuple[int, int]:
    """The longest stretch of the reading with nothing left out in it, to fit a font to."""
    ends = [0, *sorted(u.at for u in pieces), len(chars)]
    return max(zip(ends, ends[1:]), key=lambda r: sum(not c.isspace() for c, *_ in chars[r[0]:r[1]]))


# ------------------------------------------------------------------ is it what was typed?

def like(alpha: np.ndarray, ch: str, p: RenderParams) -> float:
    """How alike the ink ``alpha`` and ``ch`` in the fitted font are, 1 the same."""
    cov = render(ch, p.with_(blur_sigma=0.0, rotation_deg=0.0)).coverage
    ys, xs = np.nonzero(cov > 0.3)
    yy, xx = np.nonzero(alpha > 0.4)
    if not len(ys) or not len(yy):
        return 0.0
    g = cov[ys.min():ys.max() + 1, xs.min():xs.max() + 1].astype(np.float32)
    a = alpha[yy.min():yy.max() + 1, xx.min():xx.max() + 1].astype(np.float32)
    m = int(0.15 * p.size_px) + 1
    h, w = max(a.shape[0], g.shape[0]) + 2 * m, max(a.shape[1], g.shape[1]) + 2 * m
    y, x = (h - a.shape[0]) // 2, (w - a.shape[1]) // 2
    big = np.zeros((h, w), np.float32)
    big[y:y + a.shape[0], x:x + a.shape[1]] = a
    soft = max(0.6, 0.035 * p.size_px)
    # (on a ground of the same size: n is not to be found within m)
    dh, dw = h - 2 * m - g.shape[0], w - 2 * m - g.shape[1]
    s = m // 2
    g = cv2.copyMakeBorder(g, dh // 2 + s, dh - dh // 2 + s, dw // 2 + s, dw - dw // 2 + s, cv2.BORDER_CONSTANT)
    return float(cv2.matchTemplate(cv2.GaussianBlur(big, (0, 0), soft), cv2.GaussianBlur(g, (0, 0), soft),
                                   cv2.TM_CCOEFF_NORMED).max())


def _mark(ch: str) -> bool:
    return unicodedata.category(ch)[0] in "PS"


@dataclass
class Settled:
    """The reading with what the user typed in for unread print put into it."""

    text: str
    chars: list[tuple]
    pieces: list[tuple[Piece, int]]  # what is still unread (its ``at`` in ``text``), and where in the new text


class _Look:
    """The line's ink, to compare pieces of it with characters."""

    def __init__(self, pixels: np.ndarray, quad, chars, p: RenderParams):
        self.chars, self.usual, self.best = chars, {}, {}
        q = np.array(quad, np.float32)
        self.p, self.h = p, float(max(np.linalg.norm(q[0] - q[3]), np.linalg.norm(q[1] - q[2])))
        H, W = pixels.shape[:2]
        self.x0 = int(max(0, q[:, 0].min() - self.h))
        y0, y1 = int(max(0, q[:, 1].min() - 2)), int(min(H, q[:, 1].max() + 3))
        gray = _ink_gray(pixels[y0:y1, self.x0:int(min(W, q[:, 0].max() + self.h))]).astype(np.float32)
        paper, dark = float(np.median(gray)), float(np.percentile(gray, 1))
        self.alpha = np.clip((paper - gray) / max(1.0, paper - dark), 0, 1)
        ink = (self.alpha > 0.4).astype(np.uint8) * 255
        self.alpha[inpaint.rules(ink, self.h) > 0] = 0

    def ink(self, x0: float, x1: float) -> np.ndarray:
        return self.alpha[:, max(0, int(x0) - self.x0):max(0, int(math.ceil(x1)) - self.x0)]

    def like(self, x0: float, x1: float, ch: str) -> float:
        """How alike the ink there and ``ch`` are, 1: as the line's read characters are to
        themselves. From ``SAME`` it is that character; a little less, it may be."""
        kind = _kind(ch)
        if kind not in self.usual:
            some = [like(self.ink(b[0], b[2]), c, self.p) for c, b, *_ in self.chars if _kind(c) == kind and c.isalnum()]
            self.usual[kind] = float(np.median(some[:12])) if len(some) > 2 else 0.9
        usual = max(self.usual[kind], 0.1)
        ink = self.ink(x0, x1)
        s = like(ink, ch, self.p) / usual
        if usual < KNOWN:
            return SAME - 0.01 if s > 0.6 else 0.0
        if s > 0.6 and ch in LETTERS:  # there are few of them: it is the one it is most like
            if (x0, x1) not in self.best:
                self.best[x0, x1] = max(like(ink, c, self.p) for c in LETTERS) / usual
            short = self.best[x0, x1] - s
            return s if short < 0.02 else min(s, SAME - 0.01) if short < 0.06 else 0.0
        return s

    def small(self, u: Piece) -> bool:
        """A mark by its size, not a character."""
        ys, xs = np.nonzero(self.ink(u.x0, u.x1) > 0.4)
        return len(ys) > 0 and max(np.ptp(ys), np.ptp(xs)) + 1 < 0.36 * self.p.size_px


def _matched(typed: str, pieces: list[Piece], look: _Look) -> dict[int, int]:
    """Which of ``pieces`` the user typed: piece -> character of ``typed``, in order. Raises
    Unsure where the ink may be that character or may not."""
    score = [[look.like(u.x0, u.x1, c) if not c.isspace() else 0.0 for c in typed] for u in pieces]
    for i, u in enumerate(pieces):
        if look.small(u):  # one small mark for another stands in its place
            score[i] = [max(s, SAME) if c in MARKS else min(s, SAME - UNSURE - 0.01) for s, c in zip(score[i], typed)]
    best: dict[tuple[int, int], tuple[float, dict[int, int]]] = {}
    for i in range(len(pieces), -1, -1):
        for j in range(len(typed), -1, -1):
            if i == len(pieces) or j == len(typed):
                best[i, j] = (0.0, {})
                continue
            ways = [best[i + 1, j], best[i, j + 1]]
            if score[i][j] >= SAME:
                rest = best[i + 1, j + 1]
                ways.append((rest[0] + score[i][j], {i: j, **rest[1]}))
            best[i, j] = max(ways, key=lambda w: w[0])
    out = best[0, 0][1]
    for i in range(len(pieces)):
        if i not in out and any(s >= SAME - UNSURE for j, s in enumerate(score[i]) if j not in out.values()):
            raise Unsure(UNPLACED)
    return out


def _slid(ops, old: str, new: str, at: list[int]):
    """``ops`` with what is put in among characters like it (a second 本 beside a 本) put in
    where print was left out: which of the two is the new one cannot be told from the text."""
    ops = [tuple(o) for o in ops]
    for n in range(len(ops)):
        tag, i, _, j1, j2 = ops[n]
        if tag != "insert" or i in at:
            continue
        before = ops[n - 1] if n and ops[n - 1][0] == "equal" else None
        after = ops[n + 1] if n + 1 < len(ops) and ops[n + 1][0] == "equal" else None
        ways = []
        k = 0
        while before and k < i - before[1] and new[j1 - k - 1] == new[j2 - k - 1]:
            k += 1
            ways.append(-k)
        k = 0
        while after and k < after[2] - i and new[j1 + k] == new[j2 + k]:
            k += 1
            ways.append(k)
        by = min((w for w in ways if i + w in at), key=abs, default=0)
        if by:
            ops[n] = (tag, i + by, i + by, j1 + by, j2 + by)
            for m, near in ((n - 1, before), (n + 1, after)):
                if near and m == n - 1:
                    ops[m] = ("equal", near[1], i + by, near[3], j1 + by)
                elif near:
                    ops[m] = ("equal", i + by, near[2], j2 + by, near[4])
            if not before and by > 0:
                ops.insert(n, ("equal", i, i + by, j1, j1 + by))
            if not after and by < 0:
                ops.insert(n + 1, ("equal", i + by, i, j2 + by, j2))
    return [o for o in ops if o[1] < o[2] or o[3] < o[4]]


def settle(old: str, new: str, chars, pieces: list[Piece], look: _Look) -> Settled:
    """Where the unread ``pieces`` are in ``new``; those typed in there join the reading.
    Raises Unsure."""
    ops = _slid(SequenceMatcher(None, old, new, autojunk=False).get_opcodes(), old, new, [u.at for u in pieces])
    if len(old) == len(new) and all(t in ("equal", "replace") for t, *_ in ops):
        return Settled(old, list(chars), [(u, u.at) for u in pieces])
    chars = list(chars)
    added: list[tuple[int, int, tuple]] = []  # before which character of the old text, a tie-break, the character
    where: dict[int, int] = {}
    taken: set[int] = set()

    def box(u: Piece) -> tuple[float, float, float, float]:
        near = chars[min(u.at, len(chars) - 1)][1]
        return (float(u.x0), near[1], float(u.x1), near[3])

    def adopt(k: int, ch: str) -> None:
        """Piece ``k`` is read as ``ch`` when it looks like it, else as something to be replaced."""
        u = pieces[k]
        if look.like(u.x0, u.x1, ch) < SAME:
            others = MARKS if _mark(ch) else "0123456789" if ch.isdigit() else "".join(dict.fromkeys(old))
            others = [c for c in others if c != ch and _kind(c) == _kind(ch) and not c.isspace()]
            ch = max(others, key=lambda c: look.like(u.x0, u.x1, c)) if others else ch
        added.append((u.at, k, (ch, box(u), 0.5)))
        taken.add(k)

    for tag, i1, i2, j1, j2 in ops:
        n, m = i2 - i1, j2 - j1
        near = [k for k, u in enumerate(pieces) if k not in taken and i1 <= u.at <= i2]
        if tag == "equal":
            where.update({k: j1 + pieces[k].at - i1 for k in near if i1 < pieces[k].at < i2})
            continue
        typed = new[j1:j2]
        if n == m:
            where.update({k: j1 + pieces[k].at - i1 for k in near})
            continue
        if near and m >= n + len(near) and all(map(_figure, typed + old[i1:i2])) and typed.strip(",."):
            # figures in a number: it reads as typed, so none is left over in it
            for k in near:
                adopt(k, typed[min(m - 1, pieces[k].at - i1 + near.index(k))])
            continue
        got = _matched(typed, [pieces[k] for k in near], look) if near and m else {}
        for k_, j in got.items():
            adopt(near[k_], typed[j])
        if tag == "insert" and m == 1 and not near and not _wide_text(typed):
            # among letters a piece may have been taken for the one beside it: the typed
            # character stands where it was typed, and those between are one further along
            for k, u in enumerate(pieces):
                lo, hi = min(u.at, i1), max(u.at, i1)
                if k in taken or not 0 < hi - lo <= STEP_BACK or _wide_text(old[lo:hi]) or " " in old[lo:hi]:
                    continue
                spots = sorted([box(u), *(chars[i][1] for i in range(lo, hi))])
                mine = spots[-1] if u.at < i1 else spots[0]
                if look.like(mine[0], mine[2], typed) < SAME:
                    continue
                spots.remove(mine)
                if any(look.like(b[0], b[2], chars[i][0]) < SAME - UNSURE for i, b in zip(range(lo, hi), spots)):
                    continue  # the others are not those further along: it is one more of the letter there
                for i, b in zip(range(lo, hi), spots):
                    chars[i] = (chars[i][0], b, chars[i][2])
                added.append((i1, k, (typed, mine, 0.9)))
                taken.add(k)
                break
        rest = [k for k in near if k not in taken]
        for k in rest:
            at = pieces[k].at
            if i1 < at < i2:
                if n + len(got) != m:  # in the middle of what is replaced or taken out
                    raise Unsure(UNPLACED)
                where[k] = j1 + at - i1 + sum(pieces[near[g]].at < at or near[g] < k for g in got)
            elif at == i1 and n:
                where[k] = j1
            elif at == i2 and n:
                where[k] = j2
            else:  # put in beside it: after the character before, as in a column (ADR 0022)
                later = [j for g, j in got.items() if near[g] > k]
                first = not i1 and not any(near[g] < k for g in got)
                where[k] = j1 + (min(later) if later else 0 if first else m)
    for k, u in enumerate(pieces):  # between two parts that changed, or at an end
        if k not in taken and k not in where:
            hit = next(((i1, i2, j1, j2) for _t, i1, i2, j1, j2 in ops if i1 <= u.at <= i2), None)
            where[k] = hit[2] + min(u.at - hit[0], hit[3] - hit[2]) if hit else len(new)
    text, out = "", []
    left = sorted(added, key=lambda a: a[:2])
    for i in range(len(old) + 1):
        for _at, _k, ch in [a for a in left if a[0] == i]:
            text += ch[0]
            out.append(ch)
        if i < len(old):
            text += old[i]
            out.append(chars[i])
    return Settled(text, out, [(replace(u, at=u.at + sum(a < u.at or (a == u.at and k_ < k) for a, k_, _c in added)),
                                where[k]) for k, u in enumerate(pieces) if k not in taken])


def _wide_text(t: str) -> bool:
    return any(map(wide, t))


# ------------------------------------------------------------------ the edit

@dataclass
class Item:
    """A stretch of the line: read text (``chars``), or unread print."""

    x0: float  # its ink, or its first and last character's boxes
    x1: float
    chars: list[tuple]
    old: str = ""
    new: str = ""
    at: int = 0  # of its first character in the new text
    shift: float = 0.0
    geo: LineGeometry | None = None
    origin: tuple[float, float] = (0.0, 0.0)

    @property
    def gone(self) -> bool:
        return bool(self.old.strip()) and not self.new.strip()

    @property
    def changed(self) -> bool:
        return self.old != self.new and not self.gone


def _items(s: Settled, new: str) -> list[Item]:
    out: list[Item] = []
    i = j = 0
    for u, to in [*s.pieces, (None, len(new))]:
        end = u.at if u else len(s.text)
        chars = s.chars[i:end]
        old, want = s.text[i:end], new[j:to]
        # blanks on both sides of the change alike are not part of it
        lead = 0
        while lead < min(len(old), len(want)) and old[lead] == want[lead] and old[lead].isspace():
            lead += 1
        tail = 0
        while tail < min(len(old), len(want)) - lead and old[-1 - tail] == want[-1 - tail] and old[-1 - tail].isspace():
            tail += 1
        solid = [b for c, b, *_ in chars if not c.isspace()]
        if solid:
            out.append(Item(min(b[0] for b in solid), max(b[2] for b in solid), chars[lead:len(chars) - tail],
                            old[lead:len(old) - tail], want[lead:len(want) - tail], j + lead))
        elif want.strip():  # typed between two pieces nothing was read beside: there is no text to go by
            raise Unsure(UNPLACED)
        if u:
            out.append(Item(u.x0, u.x1, []))
            i, j = u.at, to
    return out


def _cut_tail(it: Item, on: np.ndarray, em: float) -> Item | None:
    """What follows the change in a stretch, where it is Chinese and stands apart: it is moved
    as it is, too. ``it`` loses it."""
    a, c = _shared(it.old, it.new)
    n = len(it.old) - c
    middle = it.new[a:len(it.new) - c]
    if not c or not n or len(it.old) == len(it.new) or all(map(_figure, middle + it.old[a:n])):
        return None
    before, after = it.chars[n - 1], it.chars[n]
    if not (_kind(before[0]) == _kind(after[0]) == "han") or not any(_kind(ch) == "han" for ch in it.old[:n]):
        return None
    x, reach = int((before[1][2] + after[1][0]) / 2), int(0.2 * em)  # (their boxes are a few pixels off)
    blank = [k for k in range(max(0, x - reach), min(len(on), x + reach + 1)) if not on[k]]
    if not blank:
        return None
    x = min(blank, key=lambda k: abs(k - x))
    a_, z_ = x, x
    while a_ > 0 and not on[a_ - 1]:
        a_ -= 1
    while z_ < len(on) - 1 and not on[z_ + 1]:
        z_ += 1
    tail = Item(min(z_ + 1, after[1][2]), it.x1, it.chars[n:], it.old[n:], it.old[n:], it.at + len(it.new) - c)
    it.chars, it.old, it.new, it.x1 = it.chars[:n], it.old[:n], it.new[:len(it.new) - c], max(a_, before[1][0])
    return tail


def _by_boxes(text: str, chars, r, p: RenderParams, line: tuple[float, float]) -> tuple[float, float]:
    """Where the baseline of ``text`` (drawn: ``r``) starts by the boxes of its characters.
    ``line``: a point of the line's baseline."""
    ends = [*r.char_x[1:], r.advance]
    cos, tan = math.cos(math.radians(p.rotation_deg)), math.tan(math.radians(p.rotation_deg))
    x = float(np.median([(b[0] + b[2]) / 2 - (a + z) / 2 * cos
                         for (c, b, *_), a, z in zip(chars, r.char_x, ends) if not c.isspace()]))
    return x, line[1] - (x - line[0]) * tan


def reproduced(rec: dict, p: RenderParams, box, paper) -> np.ndarray:
    """The read stretches of a line as fitted, to be compared with the page there; what was
    left out stays blank."""
    x0, y0, x1, y1 = box
    out = np.full((y1 - y0, x1 - x0, 3), paper, np.uint8)
    ends = [0, *(u.at for u in pieces(rec["unread"])), len(rec["chars"])]
    for a, b in zip(ends, ends[1:]):
        chars = rec["chars"][a:b]
        text = "".join(c for c, *_ in chars)
        if text.strip():
            r = render(text, p)
            x, y = _by_boxes(text, chars, r, p, rec["origin"])
            out = composite(out, r, p, (x - x0, y - y0))
    return out


def _origin(clean: np.ndarray, off, it: Item, p: RenderParams, line: tuple[float, float]) -> tuple[float, float]:
    """Where the baseline of a stretch starts: its characters, drawn as fitted, laid on its ink.
    ``line``: a point of the line's baseline."""
    r = render(it.old, p)
    x, y = _by_boxes(it.old, it.chars, r, p, line)
    mask = _solid(r.coverage).astype(np.float32)
    rx, ry = int(math.ceil(0.35 * p.size_px)), max(2, int(0.06 * p.size_px))
    fx, fy = x - r.origin[0] - off[0], y - r.origin[1] - off[1]
    ix, iy = int(round(fx)) - rx, int(round(fy)) - ry
    big = np.zeros((mask.shape[0] + 2 * ry, mask.shape[1] + 2 * rx), np.float32)
    y0, x0, y1, x1 = max(0, iy), max(0, ix), min(clean.shape[0], iy + big.shape[0]), min(clean.shape[1], ix + big.shape[1])
    if y1 <= y0 or x1 <= x0 or not mask.any():
        return x, y
    c0, c1 = max(x0, int(it.x0 - off[0]) - 2), min(x1, int(math.ceil(it.x1 - off[0])) + 2)  # not its neighbours' ink
    if c1 <= c0:
        return x, y
    big[y0 - iy:y1 - iy, c0 - ix:c1 - ix] = clean[y0:y1, c0:c1] > 0
    if not big.any():
        return x, y
    res = cv2.matchTemplate(big, mask, cv2.TM_CCORR_NORMED)
    _, _, _, (bx, by) = cv2.minMaxLoc(res)
    sub = 0.0
    if 0 < bx < res.shape[1] - 1:
        l_, m, r_ = (float(res[by, bx + d]) for d in (-1, 0, 1))
        sub = 0.5 * (l_ - r_) / (l_ - 2 * m + r_) if l_ - 2 * m + r_ else 0.0
    return x + (ix + bx + sub - fx), y + (iy + by - fy)


def edit(pixels: np.ndarray, geo: LineGeometry, old_text: str, new_text: str, p: RenderParams,
         origin: tuple[float, float], mode: str, unread, allow_overflow: bool = False, dry_run: bool = False,
         donors: dict | None = None, ignore_stamp: bool = False, inverted: bool = False,
         **kw) -> tuple[RasterOutcome, np.ndarray | None]:
    """``raster_edit.apply`` for a line with ``unread`` pieces of print (``find``)."""
    q = np.array(geo.quad, np.float32)
    if seal_content(pixels, tuple(q.mean(axis=0)), q):  # judged on the colours as they are
        # LOCKED: a seal\'s own text, no way round it (also not ``force``); why: render/locked.py
        return RasterOutcome("seal_text", "this text is part of a seal; seals are not edited"), None
    work = 255 - pixels if inverted else pixels
    found = sorted((u for u in pieces(unread) if 0 <= u.at <= len(old_text)), key=lambda u: (u.at, u.x0))
    if len(geo.chars) != len(old_text):
        return RasterOutcome("unread", UNPLACED), None
    line_h = float(max(np.linalg.norm(q[0] - q[3]), np.linalg.norm(q[1] - q[2])))
    em = p.size_px
    try:
        items = _items(settle(old_text, new_text, geo.chars, found, _Look(work, geo.quad, geo.chars, p)), new_text)
    except Unsure as e:
        return RasterOutcome("unread", str(e)), None
    if not any(it.changed or it.gone for it in items):  # all that was typed is there
        return RasterOutcome("ok", bbox=None), (None if dry_run else pixels.copy())

    # the picture around the line
    H, W = work.shape[:2]
    more = sum(max(0.0, render(it.new, p).advance - render(it.old, p).advance) for it in items if it.changed)
    x0, x1 = (int(np.clip(v, 0, W)) for v in (q[:, 0].min() - more - 2 * line_h, q[:, 0].max() + more + 2 * line_h))
    y0, y1 = (int(np.clip(v, 0, H)) for v in (q[:, 1].min() - 2 * line_h, q[:, 1].max() + 2 * line_h))
    crop = work[y0:y1, x0:x1].copy()
    off = (x0, y0)
    inner = slice(int(max(0, q[:, 1].min() - line_h - y0)), int(min(y1, q[:, 1].max() + line_h) - y0))
    level, light = _ink_params(crop, inner)
    ink = _ink(crop, inner, level, light)
    rules = cv2.dilate(inpaint.rules(ink, line_h), np.ones((3, 3), np.uint8))
    marks = cv2.bitwise_and(ink, cv2.bitwise_not(rules))
    region = np.zeros(ink.shape, np.uint8)
    cv2.fillPoly(region, [np.round(q - off).astype(np.int32)], 255)
    # whole strokes, with the tail that hangs out of the line's box
    n, labels, _stats, mids = cv2.connectedComponentsWithStats(marks, connectivity=8)
    inside = np.bincount(labels[region > 0], minlength=n)
    whole = np.maximum(np.bincount(labels.ravel(), minlength=n), 1)
    mine, theirs = 2 * inside >= whole, 3 * inside < whole  # (theirs: a line close above or below reaches in)
    # (nor is a stroke of theirs that is all in the box of this one: it is off this one's rows)
    row = mids[:, 1] + y0 - (origin[1] - math.tan(math.radians(p.rotation_deg)) * (mids[:, 0] + x0 - origin[0]))
    theirs |= (row < -ROWS[0] * em) | (row > ROWS[1] * em)
    mine &= ~theirs
    mine[0] = False
    text = np.where(mine[labels] | ((marks > 0) & (region > 0) & ~theirs[labels]), 255, 0).astype(np.uint8)
    mass = (text > 0).sum(axis=0)

    # what follows a change stands apart from it
    for it in [i for i in items if i.changed] if mode != "fit_box" else ():
        on = np.zeros(W, bool)
        on[x0:x1] = mass > 0
        if (tail := _cut_tail(it, on, em)) is not None:
            items.insert(items.index(it) + 1, tail)

    # the columns between the stretches, where they have the least ink
    edges = [0]
    for a, b in zip(items, items[1:]):
        lo, hi = sorted((int(a.x1) - x0, int(b.x0) - x0))
        lo, hi = max(0, lo - max(1, int(0.04 * em))), min(len(mass) - 1, hi + max(1, int(0.04 * em)))
        edges.append(min(range(lo, max(lo, hi) + 1), key=lambda c: (mass[c], abs(c - (lo + hi) / 2))))
    edges.append(crop.shape[1])

    # each stretch that changes, as a line of its own: how far does it grow?
    tilt = -math.tan(math.radians(p.rotation_deg))
    cuts = [q[:, 0].min(), *((a.x1 + b.x0) / 2 for a, b in zip(items, items[1:])), q[:, 0].max()]
    dots = [k for k, it in enumerate(items) if "." in it.old]

    def way(k: int) -> str:
        if mode != "align_decimal" or k in dots[:1]:
            return mode
        return "align_left" if dots and dots[0] < k else "align_right"

    def corners(a: float, b: float) -> tuple:
        (tlx, tly), (trx, try_), (brx, bry), (blx, bly) = (map(float, c) for c in geo.quad)
        return tuple((x, y + (x - u) / ((v - u) or 1.0) * (z - y)) for x, u, y, v, z in (
            (a, tlx, tly, trx, try_), (b, tlx, tly, trx, try_), (b, blx, bly, brx, bry), (a, blx, bly, brx, bry)))

    lent: dict = {}
    if line_h >= WEIGHT_MIN_LINE_PX:  # the line's own characters, for a stretch of it that lacks them
        paper = _paper(crop, ink, region)
        for k, it in enumerate(items):  # each stretch by itself: a glyph is not cut with its neighbour
            want = {c for c in new_text if not c.isspace()} & {c for c, *_ in it.chars} - set(lent)
            if want:
                alone = np.full_like(crop, np.clip(np.round(paper), 0, 255).astype(np.uint8))
                alone[:, edges[k]:edges[k + 1]] = crop[:, edges[k]:edges[k + 1]]
                q_ = [(x - x0, y - y0) for x, y in corners(edges[k] + x0, edges[k + 1] + x0)]
                lent.update(donor_glyphs(alone, [(q_, _moved(it.chars, -x0, -y0))], want, LINE_DONOR_MIN_CONF))

    # a stretch is edited with the others out of the way: the editor looks a line's height
    # beyond it, and would count their ink in. Those that do not move are put back as they were
    seed = zlib.crc32(f"{geo.quad}|{old_text}|{new_text}".encode())

    def lift(which: list[bool]):
        interrupt.check()
        clear, veil = _lift(work, crop, off, ink, text, rules, which, edges, line_h, seed, level, light)
        bare = work.copy()
        bare[y0:y1, x0:x1] = clear
        return bare, clear, veil

    lifted, bare, clear, veil = [False] * len(items), work, crop, None
    beside = [not it.changed and any(o.changed and max(o.x0 - it.x1, it.x0 - o.x1) < line_h for o in items) for it in items]
    for which in ([not it.changed for it in items], beside):
        try:
            bare, clear, veil = lift(which)
            lifted = which
            break
        except inpaint.ComplexBackground:  # (it matters only if they have to move)
            continue
    kw = dict(kw, ignore_stamp=ignore_stamp, donors={**lent, **(donors or {})} or None, unread=())
    grown: list[tuple[float, float]] = [(0.0, 0.0)] * len(items)
    for k, it in enumerate(items):
        if it.gone:  # its room closes
            after = items[k + 1].x0 - it.x0 if k + 1 < len(items) else 0.0
            before = it.x1 - items[k - 1].x1 if k else 0.0
            grown[k] = {"align_left": (0.0, -after), "fit_box": (0.0, 0.0), "align_center": (before / 2, -after / 2)}.get(
                way(k), (before, 0.0))
        if not it.changed:
            continue
        side = 0.15 * em
        it.geo = LineGeometry(corners(max(cuts[k], it.x0 - side) if k else cuts[0],
                                      min(cuts[k + 1], it.x1 + side) if k + 1 < len(items) else cuts[-1]),
                              tuple(tuple(c) for c in it.chars))
        it.origin = _origin(text, off, it, p, origin)
        o, _ = apply(bare, it.geo, it.old, it.new, p, it.origin, way(k), True, dry_run=True, **kw)
        if o.status != "ok":
            return o, None
        grown[k] = o.ends or (0.0, 0.0)
    for k, it in enumerate(items):
        it.shift = sum(r for _, r in grown[:k]) + sum(l_ for l_, _ in grown[k + 1:])

    # is there room? the nearest ink beside the line, on its rows
    others = cv2.bitwise_and(marks, cv2.bitwise_not(cv2.dilate(cv2.bitwise_or(region, text), np.ones((5, 5), np.uint8))))
    rows = slice(int(max(0, q[:, 1].min() - y0)), int(min(crop.shape[0], q[:, 1].max() - y0)))
    cols = np.nonzero(others[rows].any(axis=0))[0] + x0
    lx, rx = float(q[:, 0].min()), float(q[:, 0].max())
    room_r = min((c - rx - 0.15 * line_h for c in cols if c > rx), default=float(W - rx))
    room_l = min((lx - c - 0.15 * line_h for c in cols if c < lx), default=float(lx))
    room_l, room_r = in_cell.room(room_l, room_r, (*q.min(axis=0), *q.max(axis=0)))
    over = max(items[-1].shift + grown[-1][1] - max(0.0, room_r), -(items[0].shift + grown[0][0]) - max(0.0, room_l))
    if over > 0.5 and not allow_overflow:
        return RasterOutcome("overflow", f"the new text needs {over:.0f} px more than the free space", float(over)), None

    # what is not where it belongs moves, and must be cut from what does not
    steps = [int(round(it.shift)) for it in items]
    for k, cut in enumerate(edges[1:-1]):
        a, b = items[k], items[k + 1]
        if mass[cut] > TOUCH * em and (steps[k] != steps[k + 1] or a.gone or b.gone or a.changed or b.changed):
            return RasterOutcome("unread", TOUCHING), None
    moves = [bool(dx or it.gone) for it, dx in zip(items, steps)]
    gone = _columns(text, moves, edges)
    if gone.any() and not ignore_stamp and _under_stamp(crop, gone, _line_ink_color(crop, ink, region),
                                                         _paper(crop, ink, region)):
        return RasterOutcome("stamp", "the text to change lies under a stamp or seal"), None
    if any(m and not up for m, up in zip(moves, lifted)):
        try:
            lifted = [m or up for m, up in zip(moves, lifted)]
            bare, clear, veil = lift(lifted)
        except inpaint.ComplexBackground as e:
            return RasterOutcome("complex_background", str(e)), None
    out = bare.copy()
    box = (x0, y0, x1, y1)
    if dry_run:
        return RasterOutcome("ok", overflow_px=max(0.0, float(over)), bbox=box), None

    def put(k: int) -> None:
        """Stretch ``k`` where it now belongs, as it is printed."""
        dx, dy = steps[k], int(round(tilt * steps[k]))
        if not moves[k] or items[k].gone:
            return
        h, w = text.shape
        c0, c1 = max(edges[k], 0, -dx), min(edges[k + 1], w, w - dx)
        r0, r1 = max(0, -dy), min(h, h - dy)
        if c1 > c0:
            at = (slice(y0 + r0 + dy, y0 + r1 + dy), slice(x0 + c0 + dx, x0 + c1 + dx))
            out[at] = np.clip(np.round(out[at] * veil[r0:r1, c0:c1]), 0, 255).astype(np.uint8)

    # what changes is edited before anything is put beside it: its old ink is erased
    # where a neighbour may now belong
    banked, parts = 0, []
    order = [k for k, it in enumerate(items) if it.changed]
    for k in order[::-1] if mode == "align_right" else order:
        it, dx, dy = items[k], steps[k], int(round(tilt * steps[k]))
        put(k)
        at = LineGeometry(tuple((x + dx, y + dy) for x, y in it.geo.quad), _moved(it.chars, dx, dy))
        o, res = apply(out, at, it.old, it.new, p, (it.origin[0] + dx, it.origin[1] + dy), way(k), True, **kw)
        if o.status != "ok" or res is None:
            return o, None
        out, banked = res, banked + o.banked
        if o.bbox:
            box = (min(box[0], o.bbox[0]), min(box[1], o.bbox[1]), max(box[2], o.bbox[2]), max(box[3], o.bbox[3]))
    for k, it in enumerate(items):
        if not it.changed:
            put(k)
        if it.chars and not it.gone:
            parts.append((it.at, it.old, it.new, _moved(it.chars, steps[k], int(round(tilt * steps[k]))),
                          (edges[k] + x0 + steps[k] + grown[k][0], edges[k + 1] + x0 + steps[k] + grown[k][1])))
    # what never moved: its very pixels, where the edit left them alone
    still = np.zeros(crop.shape[1], bool)
    for k, (up, m, a, b) in enumerate(zip(lifted, moves, edges, edges[1:])):
        if up and not m:  # with its soft edges, which reach over the cut
            still[max(0, a - 4 * (k > 0 and not moves[k - 1])):b + 4 * (k + 1 < len(items) and not moves[k + 1])] = True
    if still.any():
        here = out[y0:y1, x0:x1]
        laid = np.clip(np.round(here * veil), 0, 255).astype(np.uint8)
        laid = np.where((here == clear).all(axis=2, keepdims=True), crop, laid)
        here[:, still] = laid[:, still]
    return RasterOutcome("ok", overflow_px=max(0.0, float(over)), bbox=box, banked=banked, parts=parts), \
        (255 - out if inverted else out)


def _moved(chars, dx: float, dy: float) -> tuple:
    return tuple((c, (b[0] + dx, b[1] + dy, b[2] + dx, b[3] + dy), *rest) for c, b, *rest in chars)


def _columns(text: np.ndarray, which: list[bool], edges: list[int]) -> np.ndarray:
    out = np.zeros_like(text)
    for yes, a, b in zip(which, edges, edges[1:]):
        if yes:
            out[:, a:b] = text[:, a:b]
    return out


def _lift(pixels, crop, off, ink, text, rules, which: list[bool], edges, line_h: float, seed: int,
          level: float, light: bool) -> tuple[np.ndarray, np.ndarray]:
    """``crop`` without the stretches of ``which``, repaired where they were, and how much light each
    of its pixels let through: set down elsewhere, the print darkens the paper it finds there.
    Raises ComplexBackground."""
    tone = _ink_gray(crop).astype(np.float32)
    ground = tone[cv2.dilate(ink, np.ones((5, 5), np.uint8)) == 0]
    if len(ground):  # hairlines too pale for the ink mask
        paper = float(np.median(ground))
        grain = float(np.median(np.abs(ground - paper)))
        pale = (tone < paper - max(24.0, 6 * grain)) & (cv2.dilate(text, _margin(7)) > 0) & (rules == 0) & (ink == 0)
        text = np.where(pale, 255, text).astype(np.uint8)
    gone = _columns(text, which, edges)
    soft = _margin(5)
    keep = cv2.bitwise_and(ink, cv2.bitwise_not(gone))
    region = cv2.bitwise_and(cv2.dilate(gone, soft), cv2.bitwise_not(keep))
    clear = _erase_with_context(pixels, crop, region, cv2.bitwise_or(ink, gone), line_h, seed, keep, off, level, light)
    # against the paper around it, without the ink of what stays
    bare = (cv2.dilate(keep, soft) == 0).astype(np.float32)
    wide_ = max(2.0, 0.1 * line_h)
    weight = cv2.GaussianBlur(bare, (0, 0), wide_)[..., None]
    paper = cv2.GaussianBlur(clear.astype(np.float32) * bare[..., None], (0, 0), wide_) / np.maximum(weight, 1e-3)
    paper = np.where(weight > 0.05, paper, cv2.GaussianBlur(clear.astype(np.float32), (0, 0), wide_))
    body = cv2.bitwise_and(cv2.dilate(gone, soft), cv2.bitwise_not(cv2.bitwise_or(rules, keep))) > 0
    veil = np.ones((*text.shape, 3), np.float32)
    veil[body] = np.clip(crop[body].astype(np.float32) / np.maximum(paper[body], 1.0), 0, 1)
    return clear, veil
