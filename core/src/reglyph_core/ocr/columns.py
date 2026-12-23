"""Vertical Chinese in scans (ADR 0022): one column of text is a row of cells.

The detector's tall boxes are columns, pieces of columns, or something else
(a page lying on its side, a rule). Here pieces of one column are joined,
columns are put in reading order (right to left), and a column is read:

* turned by 90 degrees, as one line: the recogniser knows such columns, and
  this reading leads;
* cut into its character cells, laid side by side upright. This one says what
  the first missed (a leading 一, a 、) and whether the characters stand
  upright at all: a horizontal line lying on its side reads well when turned,
  and as nonsense cell by cell.

Han characters fill their cells at an even pitch, so the cells come from the
gaps in the ink (``find_grid``). Everything is in the pixels of the column's
own straightened crop; the caller maps it back.
"""

from __future__ import annotations

from dataclasses import dataclass
from difflib import SequenceMatcher

import cv2
import numpy as np

TALL = 1.5  # height / width from which a detected box is a column, not a line
JOIN_GAP = 1.6  # pieces of one column stand at most this many column widths apart (a blank cell between them)
JOIN_OVERLAP = 0.6  # ... and share this much of the narrower one's width
BLOCK_GAP = 2.5  # columns up to this many widths apart are read as one block
SAME_CHARS = 0.4  # the share of Han that must read the same in their cells for the column to be vertical writing
MIN_HAN = 2  # fewer Han characters do not tell vertical writing from other tall things
CELL_SURE = 0.6  # a character only the cells show is believed from this confidence
UNSURE = 0.79  # ... and stays below the app's low-confidence line, so it is marked
MIN_INK = 0.006  # of a cell: less is dust, not a mark
RULE_THICK = 0.2  # of the width: a line across the column is at most this thick, tilt included
CUT_INK = 0.06  # share of the width a cut may cross in ink on average, for the cells to be told apart

# marks as printed in vertical text -> as written; and what a turned 一 reads as
UPRIGHT = str.maketrans("∶︐︑︒︓︔︕︖︗︘︙︱︲︵︶︷︸︹︺︻︼︽︾︿﹀﹁﹂﹃﹄﹇﹈", "：，、。：；！？〖〗…—–（）｛｝〔〕【】《》〈〉「」『』［］")
MARKS = set("、。，；：！？（）「」『』《》〈〉【】〔〕…—")
PAIRS = dict(zip("「『（《〈【〔［｛〖", "」』）》〉】〕］｝〗"))
STROKES = set("|｜丨1lI!-—–－")


@dataclass(frozen=True)
class Grid:
    """A column's cells: cell k runs from ``start + k * pitch`` for ``pitch`` pixels."""

    start: float
    pitch: float
    count: int
    clear: bool  # the cuts run between the characters, not through them

    def cell(self, k: int) -> tuple[float, float]:
        return self.start + k * self.pitch, self.start + (k + 1) * self.pitch


def is_tall(q: np.ndarray) -> bool:
    q = np.asarray(q, np.float32)
    w = max(np.linalg.norm(q[0] - q[1]), np.linalg.norm(q[3] - q[2]))
    h = max(np.linalg.norm(q[0] - q[3]), np.linalg.norm(q[1] - q[2]))
    return bool(h >= TALL * max(w, 1.0))


def order_tall(pts: np.ndarray) -> np.ndarray:
    """The corners of a tall box as top-left, top-right, bottom-right, bottom-left.
    By height first: a long column a little tilted has its feet further to the
    side than it is wide."""
    pts = pts[np.argsort(pts[:, 1])]
    top, bottom = pts[:2], pts[2:]
    tl, tr = top[np.argsort(top[:, 0])]
    bl, br = bottom[np.argsort(bottom[:, 0])]
    return np.array([tl, tr, br, bl], np.float32)


def _x_at(q: np.ndarray, y: float) -> tuple[float, float]:
    """The left and right edges of a tall box carried on to height ``y``."""
    def edge(a, b):
        return float(a[0] + (b[0] - a[0]) * (y - a[1]) / max(float(b[1] - a[1]), 1.0))

    return edge(q[0], q[3]), edge(q[1], q[2])


def join_pieces(boxes: list[np.ndarray]) -> list[np.ndarray]:
    """Boxes that are pieces of one column (the detector cuts sharp, large print at
    every wide gap) as one box. Only around a tall one: a page of horizontal text
    has none, and stays as it is."""
    boxes = [np.asarray(b, np.float32) for b in boxes]
    tall = sorted((b for b in boxes if is_tall(b)), key=lambda b: -(b[:, 1].max() - b[:, 1].min()))
    if not tall:
        return boxes
    used: set[int] = set()
    joined = []
    for seed in tall:
        if id(seed) in used:
            continue
        used.add(id(seed))
        col, grew = seed, True
        while grew:
            grew = False
            top, bottom = float(col[:, 1].min()), float(col[:, 1].max())
            width = float(np.linalg.norm(col[0] - col[1]))
            for b in boxes:
                if id(b) in used:
                    continue
                bt, bb = float(b[:, 1].min()), float(b[:, 1].max())
                bl, br = float(b[:, 0].min()), float(b[:, 0].max())
                gap = max(bt - bottom, top - bb)
                if gap > JOIN_GAP * width or gap < -min(bb - bt, width):
                    continue
                x0, x1 = _x_at(col, (bt + bb) / 2)
                if br - bl > 1.35 * width or min(x1, br) - max(x0, bl) < JOIN_OVERLAP * min(br - bl, width):
                    continue
                if _between(boxes, used | {id(b)}, max(x0, bl), min(x1, br), min(bb, bottom), max(bt, top)):
                    continue
                used.add(id(b))
                col = order_tall(cv2.boxPoints(cv2.minAreaRect(np.vstack([col, b]))))
                grew = True
        joined.append(col)
    return [b for b in boxes if id(b) not in used] + joined


def _between(boxes, skip: set[int], x0: float, x1: float, y0: float, y1: float) -> bool:
    return any(id(b) not in skip and b[:, 0].min() < x1 and b[:, 0].max() > x0
               and y0 < b[:, 1].mean() < y1 for b in boxes)


def with_end_marks(img: np.ndarray, q: np.ndarray) -> np.ndarray:
    """The column carried on over a mark at either end (a closing 。 or 」, an
    opening 「): the detector often leaves those out. Only over a small piece of
    ink that stands alone within the column's width."""
    q = np.asarray(q, np.float32)
    w, h = float(np.linalg.norm(q[0] - q[1])), float(np.linalg.norm(q[0] - q[3]))
    if h < 1:
        return q
    down = (q[3] - q[0] + q[2] - q[1]) / (2 * h)  # one pixel down the column
    whole = np.array([q[0] - down * w, q[1] - down * w, q[2] + down * w, q[3] + down * w], np.float32)
    n, m = int(round(w)), int(round(h))
    to = np.array([[0, 0], [n, 0], [n, m + 2 * n], [0, m + 2 * n]], np.float32)
    crop = cv2.warpPerspective(img, cv2.getPerspectiveTransform(whole, to), (n, m + 2 * n),
                               borderMode=cv2.BORDER_REPLICATE)
    on = _ink(crop, across=True)
    rows, ruled = on.sum(1) >= 2, _rules_across(on).any(1)
    out = q.copy()
    for part, rule, side in ((rows[:n][::-1], ruled[:n][::-1], 0), (rows[m + n:], ruled[m + n:], 1)):
        # from the column outwards, up to the line of a table
        part = part & ~np.logical_or.accumulate(rule)
        runs, at = [], 0
        for on in [*part, False]:
            if on:
                at += 1
            elif at:
                runs.append(at)
                at = 0
        # (ink that starts at once is the last character's own, cut by the box)
        ends = np.nonzero(part)[0]
        if not len(ends) or ends[-1] >= n - 2 or max(runs) > 0.6 * w or len(runs) > 3:
            continue
        reach = down * (ends[-1] + 3)
        if side:
            out[2], out[3] = out[2] + reach, out[3] + reach
        else:
            out[0], out[1] = out[0] - reach, out[1] - reach
    return out


def blocks(cols: list[np.ndarray]) -> list[list[np.ndarray]]:
    """Columns standing beside each other, each block read right to left."""
    out: list[list[np.ndarray]] = []
    for c in sorted(cols, key=lambda c: -float(c[:, 0].mean())):
        w = float(np.linalg.norm(c[0] - c[1]))
        for b in out:
            last = b[-1]
            beside = min(last[:, 1].max(), c[:, 1].max()) - max(last[:, 1].min(), c[:, 1].min()) > 0
            if beside and last[:, 0].min() - c[:, 0].max() <= BLOCK_GAP * w:
                b.append(c)
                break
        else:
            out.append([c])
    return out


def _ink(crop: np.ndarray, across: bool = False) -> np.ndarray:
    """The column's strokes, without long rules beside it or (unless ``across``)
    lines of a table across it."""
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) if crop.ndim == 3 else crop
    _, b = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    if (b > 0).mean() > 0.5 and (b[:, [0, -1]] > 0).mean() > 0.5:  # light print on a dark ground
        b = cv2.bitwise_not(b)
    n = max(15, 3 * crop.shape[1])
    if crop.shape[0] > n:
        rules = cv2.morphologyEx(b, cv2.MORPH_OPEN, np.ones((n, 1), np.uint8))
        b = cv2.bitwise_and(b, cv2.bitwise_not(cv2.dilate(rules, np.ones((3, 3), np.uint8))))
    on = b > 0
    return on if across else on & ~_rules_across(on)


def _rules_across(on: np.ndarray) -> np.ndarray:
    """Thin lines from one side of a column's crop to the other: a character, even 一,
    ends before the sides."""
    n = on.shape[1]
    out = np.zeros(on.shape, bool)
    if n < 8 or not (on[:, :2].any() and on[:, -2:].any()):
        return out
    _, lab, stats, _ = cv2.connectedComponentsWithStats(on.astype(np.uint8), connectivity=8)
    for k in range(1, len(stats)):
        if stats[k][2] >= n - 2 and stats[k][3] <= max(3, RULE_THICK * n):
            out |= lab == k
    return out


def ink_box(crop: np.ndarray) -> tuple[float, float, float, float]:
    """Fractions (left, right, top, bottom) of a column's crop that hold its ink."""
    h, w = crop.shape[:2]
    on = _ink(crop)
    xs, ys = np.nonzero(on.sum(0) >= max(1, 0.002 * h))[0], np.nonzero(on.any(1))[0]
    if not len(xs) or not len(ys):
        return 0.0, 1.0, 0.0, 1.0
    return max(0, xs[0] - 1) / w, min(w, xs[-1] + 2) / w, max(0, ys[0] - 1) / h, min(h, ys[-1] + 2) / h


def find_grid(crop: np.ndarray) -> Grid | None:
    """The cells of a straightened column: the pitch and start whose cuts cross the
    least ink. Characters are about as wide as the column's ink, and set solid or
    a little apart."""
    on = _ink(crop)
    # (as wide as the characters: not as a dash or an underline wider than they are)
    xs, ys = np.nonzero(on.sum(0) >= max(2, 0.015 * len(on)))[0], np.nonzero(on.any(1))[0]
    if len(xs) < 4 or len(ys) < 4:
        return None
    w = float(xs[-1] - xs[0] + 1)
    rows = cv2.GaussianBlur((on.sum(1) / w).astype(np.float32).reshape(-1, 1), (1, 3), 0).ravel()
    top, bottom, n = float(ys[0]), float(ys[-1] + 1), len(rows)
    best = None
    for pitch in np.arange(0.92 * w, 1.6 * w, max(0.1, w / 400)):
        starts = np.arange(top - 0.75 * pitch, top + 0.25 * pitch, max(1.0, pitch / 40))
        k = np.arange(1, int((bottom - top) / pitch) + 2)
        cuts = starts[:, None] + k[None, :] * pitch
        inside = (cuts > top) & (cuts < bottom)
        ink = np.where(inside, rows[np.clip(cuts.astype(int), 0, n - 1)], 0.0)
        # (a wider pitch has fewer cuts to go wrong: set solid is the usual)
        score = ink.sum(1) / np.maximum(inside.sum(1), 1) + 0.02 * abs(pitch / w - 1.05)
        i = int(score.argmin())
        if best is None or score[i] < best[0] - 1e-6:
            best = (float(score[i]), float(starts[i]), float(pitch), float(ink[i].sum() / max(inside[i].sum(), 1)))
    _, start, pitch, crossed = best
    count = int(np.ceil((bottom - start) / pitch - 0.08))
    return Grid(start, pitch, max(count, 1), crossed <= CUT_INK)


def cells_image(crop: np.ndarray, grid: Grid) -> np.ndarray:
    """The cells side by side, upright: a horizontal line of the same characters.
    Whole pixels are moved, none is computed."""
    h, w = crop.shape[:2]
    tall = int(round(grid.pitch))
    out = np.empty((tall, w * grid.count, 3), np.uint8)
    out[:] = np.median(crop.reshape(-1, 3), axis=0)
    for k in range(grid.count):
        y = int(round(grid.cell(k)[0]))
        a, b = max(0, y), min(h, y + tall)
        if b > a:
            out[a - y:b - y, k * w:(k + 1) * w] = crop[a:b]
    return out


def _han(c: str) -> bool:
    return "\u3400" <= c <= "\u9fff" or c == "〇"


def close_brackets(out: list[tuple]) -> list[tuple]:
    """The other half of a bracket read alone, when just one cell on its side, up to
    the next bracket, has ink that nothing was read from (a character of ""). Such
    cells are left out otherwise."""
    chars = [c for c, *_ in out]
    opening = {b: a for a, b in PAIRS.items()}
    for i, c in enumerate(chars):
        if c not in PAIRS and c not in opening:
            continue
        side = range(i + 1, len(chars)) if c in PAIRS else range(i - 1, -1, -1)
        blank, other = [], None
        for j in side:
            if chars[j] in PAIRS or chars[j] in opening:
                other = chars[j]
                break
            if not chars[j]:
                blank.append(j)
        want = PAIRS.get(c) or opening[c]
        if other != want and len(blank) == 1:
            k = blank[0]
            chars[k], out[k] = want, (want, *out[k][1:3], UNSURE, True, ())
    return [x for x in out if x[0]]


def merge(turned: list[tuple], cells: list[tuple[str, float, float]], grid: Grid, on: np.ndarray,
          look=lambda k: None) -> list[tuple] | None:
    """One reading of a column from its two: (char, y0, y1, confidence, flagged,
    alternatives). ``turned``: (char, y0, y1, confidence, alternatives or None) down
    the column; ``cells``: (char, cell position, confidence). ``look(k)`` reads cell k
    once more, where there is ink that neither made anything of. None when the
    characters do not stand upright, or too few of them are Han to tell."""
    turned = [(c.translate(UPRIGHT), *rest) for c, *rest in turned if not c.isspace()]
    a, b = [c for c, *_ in turned if _han(c)], [c for c, *_ in cells if _han(c)]
    same = sum(m.size for m in SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks())
    if len(a) < MIN_HAN or 2 * len(a) < len(turned) or same < SAME_CHARS * len(a):
        return None
    if not grid.clear:
        return [(c, y0, y1, conf, alts is not None, alts or ()) for c, y0, y1, conf, alts in turned]
    slots: dict[int, list] = {}
    for c, y0, y1, conf, alts in turned:
        slots.setdefault(int(((y0 + y1) / 2 - grid.start) // grid.pitch), []).append((c, conf, alts))
    upright: dict[int, tuple[str, float]] = {}
    for c, at, conf in cells:
        if conf > upright.get(int(at), ("", 0.0))[1]:
            upright[int(at)] = (c, conf)
    out = []
    for k in range(min([0, *slots]), max([grid.count - 1, *slots]) + 1):
        y0, y1 = grid.cell(k)
        seen, (other, sure) = slots.get(k, []), upright.get(k, ("", 0.0))
        if not seen:
            if on[max(0, int(y0)):max(0, int(y1))].sum() < MIN_INK * grid.pitch ** 2:
                continue
            if not (_han(other) or other in "、。，" and other) or sure < CELL_SURE:
                other, sure = look(k) or ("", 0.0)
            out.append((other, y0, y1, min(sure, UNSURE), True, ()))
            continue
        if len(seen) > 1:  # a cell holds one mark: not one put back beside the one read there
            seen = [x for x in seen if x[2] != ()] or seen[:1]
        for i, (c, conf, alts) in enumerate(seen):
            part = (y1 - y0) / len(seen)
            flagged, alts = alts is not None, tuple(alts or ())
            if len(seen) == 1 and other and other != c:
                if other == "一" and c in STROKES and sure >= CELL_SURE:
                    c, conf, flagged, alts = other, min(sure, UNSURE), True, (c,)
                elif _han(c) and _han(other) and sure >= CELL_SURE:
                    alts = (*alts, other)  # two sure readings of one character: shown to the user
                    conf = min(conf, UNSURE) if conf < sure else conf
            out.append((c, y0 + i * part, y0 + (i + 1) * part, conf, flagged, alts))
    return close_brackets(out)
