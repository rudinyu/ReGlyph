"""Where each character of a read line stands, from its ink.

The recogniser says in which of its frames it saw a character: a narrow box, on
Latin text up to half a character beside it, more after a point or a blank it did
not read. Edits cut, erase and place characters by these boxes: a 5 lent to
another line came with half of the 6 beside it, and a comma was replaced instead
of the digit after it. ``snap`` cuts the line at its blank columns (or thinnest
ones, where characters touch) so that every character has a piece of ink as wide
as it can be, near where it was read. A line that cannot be cut so (print over a
screened ground, a misread) keeps the boxes it has.

All the ink goes to some character that way, also that of one the reading left out.
``snap_apart`` cuts the line once more with room for such ink; which of the two is right
shows only against the font, when the line is edited (``render.unread``).
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass

import cv2
import numpy as np

__all__ = ["is_wide", "snap", "snap_apart"]

_NARROW = set(".,:;'`|!·")
_SLIM = set("1iIjltfr()[]{}/\\\"-*°")
_BROAD = set("MWmw@%&—–…")
PALE = 0.4  # the paler reading of the ink: this far from Otsu's level to the paper
SHAPE = 3.0  # cost of a point whose ink is all high up, a letter that has none there
DIGIT = 0.55  # the least ink width of a digit but 1, in usual characters
OFF = 0.6  # how far (in characters) an ink may well lie from where it was read
THROUGH = 0.12  # ink on a cut that costs as much, in line heights
LEFT_OUT = 0.15  # ink outside the characters that costs as much, as a share of one's area
UNREAD = 0.2  # cost of a piece of ink between two characters that is neither's ...
UNREAD_WIDE = (0.1, 1.25)  # ... as wide as this, in usual characters
APART = 0.1  # of the line's height: as far as this a character stands elsewhere without that piece
WORST = 1.6  # a line whose characters fit no better on average is left alone


def is_wide(c: str) -> bool:
    return unicodedata.east_asian_width(c) in "WF"


def _widths(c: str) -> tuple[float, float]:
    """The least and greatest width of a character's ink, in usual characters of the line."""
    if c in _NARROW:
        return 0.06, 0.5
    if c in _SLIM:
        return 0.12, 1.1
    if c in _BROAD:
        return 0.6, 1.9
    if c.isdigit():  # all about as wide
        return DIGIT, 1.25
    return 0.42, 1.25


def _ink(crop: np.ndarray, pale: bool) -> np.ndarray:
    """The rows of the line's body, True where there is ink. Rules left out."""
    h = crop.shape[0]
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) if crop.ndim == 3 else crop
    t, _ = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    if pale:  # hairlines and the thin bar of a hyphen are paler than the strokes
        level = t + PALE * max(0.0, float(np.median(gray[gray > t])) - t) if (gray > t).any() else t
    else:  # the blur between strokes is not ink
        level = t - min(20.0, 0.3 * max(0.0, t - float(np.percentile(gray, 5))))
    _, b = cv2.threshold(gray, level, 255, cv2.THRESH_BINARY_INV)
    rules = cv2.morphologyEx(b, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (max(15, 2 * h), 1)))
    b = cv2.bitwise_and(b, cv2.bitwise_not(cv2.dilate(rules, np.ones((3, 3), np.uint8)))) > 0
    # the crop may hold the feet or heads of the lines beside it: the body is the
    # run of rows with the most ink
    rows = b.sum(axis=1)
    on = rows > 0.12 * np.percentile(rows, 90)
    runs, start = [], None
    for y in range(h + 1):
        if y < h and on[y]:
            start = y if start is None else start
        elif start is not None:
            runs.append((start, y))
            start = None
    if not runs:
        return b[:0]
    y0, y1 = max(runs, key=lambda r: int(rows[r[0]:r[1]].sum()))
    return b[max(0, y0 - 1):min(h, y1 + max(1, h // 12))]


def _cuts(mass: np.ndarray, pitch: float) -> list[int]:
    """Columns where one character may end and the next begin: the middle of every
    blank run, and the thinnest columns of the ink between them."""
    w = len(mass)
    out, x = [0], 0
    blank = mass == 0
    while x < w:
        z = x
        while z < w and blank[z] == blank[x]:
            z += 1
        if blank[x]:
            out.append((x + z) // 2)
        elif z - x > 0.8 * pitch:
            for c in range(x + 2, z - 2):
                if mass[c] == mass[max(x, c - 2):c + 3].min() and mass[c] <= 0.55 * mass[x:z].max() \
                        and c - out[-1] >= 2:
                    out.append(c)
        x = z
    return sorted({*out, w})


def snap(crop: np.ndarray, chars: list[tuple[str, float, float]]) -> list[tuple[float, float]] | None:
    """The columns of each character's ink in the rectified ``crop`` of a line, given
    ``chars`` (character, x0, x1 as read, pixels of the crop). A blank has the columns
    between its neighbours. None when the ink does not part into these characters."""
    return _cheapest(crop, chars, False)


def snap_apart(crop: np.ndarray, chars: list[tuple[str, float, float]],
               snapped: list[tuple[float, float]]) -> list[tuple[float, float]] | None:
    """As ``snap`` (which gave ``snapped``), with ink between two characters that is neither's:
    one the reading left out. None when there is none, or every character stays where it is."""
    out = _cheapest(crop, chars, True)
    if out is None or not any(max(abs(a - c), abs(b - d)) > APART * crop.shape[0]
                              for (ch, *_), (a, b), (c, d) in zip(chars, out, snapped)
                              if not ch.isspace() and not is_wide(ch)):
        return None
    return out


def _cheapest(crop: np.ndarray, chars: list[tuple[str, float, float]], unread: bool):
    found = [r for pale in (False, True) if (r := _snap(_ink(crop, pale), chars, unread)) is not None]
    return min(found, key=lambda r: r[0])[1] if found else None


def _snap(ink: np.ndarray, chars: list[tuple[str, float, float]], unread: bool = False):
    """``snap`` for one reading of the ink: (cost a character, columns). ``unread``: ink may
    be left out between two characters."""
    if ink.shape[0] < 6:
        return None
    solid = [k for k, (c, *_) in enumerate(chars) if not c.isspace()]
    text = [chars[k][0] for k in solid]
    n = len(text)
    if n < 2 or all(is_wide(c) for c in text):
        return None
    mids = np.array([(chars[k][1] + chars[k][2]) / 2 for k in solid])
    mass = ink.sum(axis=0).astype(np.float32)
    height, w = ink.shape
    parted = [k + 1 != m for k, m in zip(solid, solid[1:])] + [False]  # a blank was read after it
    pairs = [j for j in range(n - 1) if not parted[j]]
    steps = [mids[j + 1] - mids[j] for j in pairs
             if not any(c in _NARROW or c in _SLIM or is_wide(c) for c in text[j:j + 2])]
    if not steps:
        steps = [mids[j + 1] - mids[j] for j in pairs if not is_wide(text[j])]
    pitch = float(np.clip(np.median(steps) if steps else 0.6 * height, 0.35 * height, 1.1 * height))
    cuts = np.array(_cuts(mass, pitch))
    if len(cuts) < n + 1:
        return None
    # first and last inked column from (to) every column
    on = np.nonzero(mass)[0]
    if not len(on):
        return None
    at = np.searchsorted(on, np.arange(w + 1))
    after = np.append(on, w)[at]
    before = np.append(0, on + 1)[at]
    runs = lambda m: np.concatenate([[0.0], np.cumsum(m)])  # noqa: E731
    high, low = int(round(0.4 * height)), int(round(0.6 * height))
    line = _Line(mass, cuts, after, before, runs(mass), runs(ink[:high].sum(axis=0)), runs(ink[low:].sum(axis=0)),
                 pitch, height)
    shift = np.zeros(n)
    for _ in range(3):
        best = _best(text, parted, mids + shift, line, unread)
        if best is None:
            return None
        found = [(after[cuts[a]] + before[cuts[b]]) / 2 - m for (a, b), m in zip(best[1], mids)]
        new = np.array([np.median(found[max(0, j - 3):j + 4]) for j in range(n)])
        if np.abs(new - shift).max() < 0.05 * pitch:
            break
        shift = new
    if best[0] / n > WORST:
        return None
    out: list[tuple[float, float]] = [(0.0, 0.0)] * len(chars)
    for k, (a, b) in zip(solid, best[1]):
        out[k] = float(after[cuts[a]]), float(before[cuts[b]])
    for k in range(len(chars)):
        if chars[k][0].isspace():
            x0 = out[k - 1][1] if k else 0.0
            out[k] = x0, next((out[m][0] for m in range(k + 1, len(chars)) if not chars[m][0].isspace()), float(w))
    return best[0] / n, out


@dataclass
class _Line:
    mass: np.ndarray  # ink in each column
    cuts: np.ndarray  # columns where a character may end
    after: np.ndarray  # first inked column from each on
    before: np.ndarray  # end of the last inked column before each
    total: np.ndarray  # ink in the columns before each
    high: np.ndarray  # ... of it in the upper rows
    low: np.ndarray  # ... and in the lower
    pitch: float
    height: int


def _misshapen(c: str, high: np.ndarray, low: np.ndarray) -> np.ndarray | float:
    """How little ink of these shares above and below the middle can be ``c``, 0 to 1."""
    if c in ".,":
        return high
    if c in "'`\"":
        return low
    if c == "-":
        return np.minimum(1.0, 2 * (high + low))
    if c.isdigit() or ("A" <= c <= "Z") or c in "bdfhklt":  # reaches the top
        return np.clip(1 - high / 0.12, 0, 1)
    return 0.0


def _best(text, parted, mids, ln: _Line, unread: bool = False):
    """The cheapest way to part the line: (cost, the two cuts of each character)."""
    cuts, pitch, height = ln.cuts, ln.pitch, ln.height
    m, w = len(cuts), len(ln.mass)
    through = np.array([ln.mass[c] if 0 < c < w else 0.0 for c in cuts]) / (THROUGH * height)
    blank = np.array([ln.after[c] - ln.before[c] if 0 < c < w else pitch for c in cuts])
    # ink before the first character is somebody else's, or was left out
    cost = np.minimum(ln.total[cuts] / (LEFT_OUT * pitch * height), 6.0)
    came: list[np.ndarray] = []
    passed: list[np.ndarray] = []  # before each character, the cut from which ink was left out up to every one
    if unread:
        across = ln.before[cuts][None, :] - ln.after[cuts][:, None]  # of the ink from one cut to another
        piece = through[None, :] + np.where((across >= UNREAD_WIDE[0] * pitch) & (across <= UNREAD_WIDE[1] * pitch),
                                            UNREAD, np.inf)
    for j, c in enumerate(text):
        size = height if is_wide(c) else pitch
        near = np.nonzero(np.abs(cuts - mids[j]) <= 2.2 * size)[0]
        if len(near) < 2:
            return None
        without = np.full(m, -1)
        if unread and j:
            by = cost[:, None] + piece
            k = np.argmin(by, axis=0)
            least = by[k, np.arange(m)]
            without = np.where(least < cost, k, -1)
            cost = np.minimum(least, cost)
        passed.append(without)
        a, b = ln.after[cuts[near]][:, None], ln.before[cuts[near]][None, :]
        width = (b - a).astype(np.float32)
        lo, hi = _widths(c) if not is_wide(c) else (0.08, 1.15)
        misfit = np.clip(lo * size - width, 0, None) + np.clip(width - hi * size, 0, None)
        step = (misfit / (0.2 * size)) ** 2 + (((a + b) / 2 - mids[j]) / (OFF * size)) ** 2
        all_ = np.maximum(ln.total[cuts[near]][None, :] - ln.total[cuts[near]][:, None], 1.0)
        share = [(v[cuts[near]][None, :] - v[cuts[near]][:, None]) / all_ for v in (ln.high, ln.low)]
        step = step + SHAPE * _misshapen(c, *share)
        if not is_wide(c) and c not in _NARROW and c != '"':  # a blank inside: two characters
            for r in range(len(near)):
                for s in range(r + 1, len(near)):
                    step[r, s] += max(0.0, _gap(ln.mass, int(a[r, 0]), int(b[0, s])) / (0.12 * pitch) - 1)
        step = step + through[near][None, :]
        if parted[j]:
            step = step + np.clip(1 - blank[near] / (0.3 * pitch), 0, None)[None, :] * 2
        order = np.arange(len(near))
        step[(order[None, :] <= order[:, None]) | (width <= 0)] = np.inf
        whole = cost[near][:, None] + step
        k = np.argmin(whole, axis=0)
        cost, back = np.full(m, np.inf), np.full(m, -1)
        cost[near], back[near] = whole[k, order], near[k]
        came.append(back)
    cost = cost + np.minimum((ln.total[-1] - ln.total[cuts]) / (LEFT_OUT * pitch * height), 6.0)
    e = int(np.argmin(cost))
    if not np.isfinite(cost[e]):
        return None
    found, parts = float(cost[e]), []
    for back, without in zip(reversed(came), reversed(passed)):
        a = int(back[e])
        parts.append((a, e))
        e = int(without[a]) if without[a] >= 0 else a
    return found, parts[::-1]


def _gap(mass: np.ndarray, a: int, b: int) -> int:
    """The widest run of blank columns in ``mass[a:b]``."""
    if b - a < 3:
        return 0
    on = np.nonzero(mass[a:b] > 0)[0]
    return int(np.diff(on).max()) - 1 if len(on) > 1 else 0
