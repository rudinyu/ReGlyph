"""The cells of the tables in a scan or another picture (ADR 0023): its thin straight strokes are
found by morphology and go through the same geometry as the rules of a PDF page (``cells``).

Dotted rules are too like rows of text to be sure of, and the grid of a chart is no table: their
cells are never *sure*.
"""

from __future__ import annotations

import math

import cv2
import numpy as np

from .cells import LONG, NEAR, STROKE, Cell, Rules, cells_of

MADE_OF_TEXT = 0.5  # of a long stroke: it is a row of characters, not a rule
DOTTED = 0.8  # of the rules of a table: less of them is dark, they are dotted or badly broken
FAINT, FAINT_AT = (4.0, 0.5), 3  # gray levels, of the sides of the cell: a line in it; how much of it may be missing (%)
DPI = 200  # pictures are looked at in this resolution


def _characters(ink: np.ndarray, unit: float) -> np.ndarray:
    """What is about as large as a character both ways, as a mask."""
    _n, labels, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    w, h = stats[:, 2], stats[:, 3]
    text = (np.minimum(w, h) > 3.4 * unit) & (np.maximum(w, h) < 40 * unit) & (h < 26 * unit)
    text[0] = False
    return text[labels].astype(np.uint8)


def _not_of_text(strokes: np.ndarray, text: np.ndarray) -> np.ndarray:
    """Long strokes without those made of a row of characters: the middle bars of 91,618.00."""
    n, labels, stats, _ = cv2.connectedComponentsWithStats(strokes, connectivity=8)
    keep = np.ones(n, np.uint8)
    keep[0] = 0
    for k, (x, y, w, h, _a) in enumerate(stats[:n]):
        if k and text[y:y + h, x:x + w].any(axis=0).mean() > MADE_OF_TEXT:
            keep[k] = 0
    return keep[labels]


def _without_text(gray: np.ndarray, ink: np.ndarray, rules: np.ndarray, unit: float) -> tuple[np.ndarray, np.ndarray]:
    """The picture without what is as large as a character both ways: the strokes of a row of
    text add up to something like a rule, dotted ones least of all to be told from them.
    ``rules``: long ones, which stay (where two dashes cross is as large as a letter). Also where
    the characters were."""
    where = cv2.dilate(_characters(ink, unit), np.ones((5, 5), np.uint8)) > rules
    paper = cv2.resize(cv2.morphologyEx(cv2.resize(gray, None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA),
                                        cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8)), gray.shape[::-1])
    return np.where(where, paper, gray), where.astype(np.uint8)


def _strokes(gray: np.ndarray, unit: float, contrast: float, least: float = 9) -> np.ndarray:
    """Thin dark horizontal strokes, also dotted, broken or faint ones, as a mask; ``least``: how
    long they are, in points."""
    thick = 2 * round(2 * unit) + 1
    dark = cv2.morphologyEx(gray, cv2.MORPH_BLACKHAT, np.ones((thick, 1), np.uint8))
    reach = 2 * round(2.7 * unit) + 1
    along = cv2.blur(dark, (reach, 3), borderType=cv2.BORDER_REPLICATE).astype(np.float32)
    # a rule stands out from the paper on both sides of it; a row of text does not
    d = max(4, round(1.8 * unit))
    up, down = np.roll(along, d, 0), np.roll(along, -d, 0)
    clear = along - 0.5 * (up + down)
    noise = 1.4826 * float(np.median(np.abs(clear[::7, ::7] - np.median(clear[::7, ::7]))))
    mask = (clear > max(5 * noise, 0.07 * contrast)).astype(np.uint8)
    return cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((1, round(least * unit)), np.uint8))


def _segments(mask: np.ndarray, across: np.ndarray, text: np.ndarray, unit: float) -> list[tuple[float, float, float]]:
    """The strokes of a mask, (y, x0, x1). Cut where those the other way cross them: the sides of
    boxes in two rows, almost one below the other, are not one slanting rule."""
    # (they were smoothed along, which made them longer)
    mask = cv2.erode(mask, np.ones((1, 2 * round(1.5 * unit) + 1), np.uint8)) & ~across
    n, _, stats, mid = cv2.connectedComponentsWithStats(cv2.dilate(mask, np.ones((3, 1), np.uint8)), connectivity=8)
    out, r = [], round(1.5 * unit)
    for k, (x, y, w, h, _a) in enumerate(stats[:n]):
        if k and h <= 4.5 * unit + 0.01 * w and w > 3 * unit:
            if w < 1.3 * STROKE * unit and text[round(mid[k][1]), x:x + w].mean() > 0.35:
                continue  # what is left of a character
            # up to the middle of the rule it was cut at
            a = x - unit if across[y:y + h, max(0, x - r):x].any() else x
            b = x + w + unit if across[y:y + h, x + w:x + w + r].any() else x + w
            out.append((float(mid[k][1]), float(a), float(b)))
    return out


def _edges(solid: np.ndarray, unit: float) -> list[tuple[float, float, float]]:
    """The upper and lower edges of solid areas (a dark heading): (y, x0, x1)."""
    out = []
    for by in (1, -1):
        edge = cv2.subtract(solid, np.roll(solid, by, 0))
        edge = cv2.dilate(edge, np.ones((3, 1), np.uint8))
        edge = cv2.morphologyEx(edge, cv2.MORPH_OPEN, np.ones((1, round(9 * unit)), np.uint8))
        n, _, stats, mid = cv2.connectedComponentsWithStats(edge, connectivity=8)
        out += [(float(mid[k][1]), float(x), float(x + w)) for k, (x, _y, w, _h, _a) in enumerate(stats[:n]) if k]
    return out


def _tilt(gray: np.ndarray, unit: float) -> float:
    """Degrees the page is turned by, told from its horizontal strokes (up to 3)."""
    dark = cv2.morphologyEx(gray, cv2.MORPH_BLACKHAT, np.ones((2 * round(2 * unit) + 1, 1), np.uint8))
    ink = (dark > max(20, 0.4 * float(np.percentile(dark, 99.5)))).astype(np.uint8)
    ink = cv2.morphologyEx(cv2.dilate(ink, np.ones((2, 1), np.uint8)), cv2.MORPH_OPEN, np.ones((1, round(3 * unit)), np.uint8))
    y, x = np.nonzero(ink)
    if len(x) < 100:
        return 0.0
    step = max(1, len(x) // 60000)
    x, y = x[::step] - gray.shape[1] / 2, y[::step] + 200.0

    def sharp(deg: float, bins: float) -> float:
        h = np.bincount(np.maximum(0, ((y - x * math.tan(math.radians(deg))) / bins)).astype(int))
        return float((h.astype(np.float64) ** 2).sum())

    best = max(np.arange(-3, 3.01, 0.1), key=lambda a: sharp(a, 3))
    return float(max(np.arange(best - 0.1, best + 0.101, 0.02), key=lambda a: sharp(a, 1)))


def true_unit(long_side_pt: float, unit: float) -> float:
    """Pixels in a point of a page whose long side is said to be ``long_side_pt``. An image file often
    does not tell its resolution, and a scan then seems a poster: it is taken for an A4 page."""
    return unit * long_side_pt / 842 if long_side_pt > 1300 else unit


def _bars(solid: np.ndarray, unit: float) -> list[tuple[float, float, float, float]]:
    """The bars of a chart: solid boxes that stand on one line, or hang or lie on it, and are not
    equally long. The dark heading of a table and the bands of its rows are."""
    n, _, stats, _ = cv2.connectedComponentsWithStats(solid, connectivity=8)
    boxes = [(float(x), float(y), float(x + w), float(y + h)) for x, y, w, h, a in stats[1:n] if a > 0.9 * w * h]
    out, near = [], NEAR * unit
    for foot, free, side in ((3, 1, 0), (1, 3, 0), (0, 2, 1), (2, 0, 1)):
        for first in boxes:
            row = sorted((b for b in boxes if abs(b[foot] - first[foot]) < near), key=lambda b: b[side])
            ends = sorted(b[free] for b in row)
            uneven = sum(q - p > near for p, q in zip(ends, ends[1:])) + 1
            if len(row) >= 3 and uneven > len(row) / 2 and all(b[side] - a[side + 2] > near for a, b in zip(row, row[1:])):
                out += row
    return out


def _dotted(dark: tuple[np.ndarray, np.ndarray], g: Rules, unit: float) -> bool:
    """Whether the rules of a table are dotted or dashed: how much of their length is dark.
    ``dark``: how dark the picture is, and the same turned over."""
    drawn = whole = 0.0
    r = max(1, round(0.8 * unit)) + 1
    for pic, rules in zip(dark, (g.across, g.down)):
        for at, a, b in rules:
            row, a, b = round(at), max(0, round(a)), round(b)
            if b - a < 20 * unit:
                continue
            line = pic[max(0, row - r):row + r + 1, a:b].max(axis=0)
            drawn += float((line > 0.5 * float(np.percentile(line, 90))).sum())
            whole += len(line)
    return whole > 0 and drawn < DOTTED * whole


def _hats(level: np.ndarray, unit: float) -> list[np.ndarray]:
    """What is thin and dark in a picture, upright and level, however faint."""
    n = 2 * round(2 * unit) + 1
    return [cv2.blur(cv2.morphologyEx(level, cv2.MORPH_BLACKHAT, np.ones(k, np.uint8)), (3, 3)) for k in ((1, n), (n, 1))]


def _divided(hats, box, unit: float) -> bool:
    """Whether a faint line goes all through a cell, one that was not found as a rule."""
    x0, y0, x1, y1 = (round(v) for v in box)
    pad, r = round(2.5 * unit), max(1, round(0.7 * unit))
    for pic, (a0, b0, a1, b1) in zip((hats[0], hats[1].T), ((x0, y0, x1, y1), (y0, x0, y1, x1))):
        if min(a1 - a0, b1 - b0) <= 3 * pad:
            continue
        columns = np.percentile(pic[b0 + pad:b1 - pad, a0 + pad:a1 - pad], FAINT_AT, axis=0)
        inner = columns.max() - float(np.median(columns))  # (the paper's own grain is in every one)
        sides = [np.percentile(pic[b0 + pad:b1 - pad, max(0, a - r):a + r + 1], FAINT_AT, axis=0).max() for a in (a0, a1)
                 if a - r < pic.shape[1]]
        if inner > max(FAINT[0], FAINT[1] * min(sides, default=255)):
            return True
    return False


def image_cells(img: np.ndarray, dpi: float) -> list[Cell]:
    """The cells of a picture, sure or not; their ``quad`` is in its pixels."""
    gray = img if img.ndim == 2 else cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    k = min(1.0, DPI / dpi)
    if k < 1:
        gray = cv2.resize(gray, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
    unit, (h, w) = k * dpi / 72, gray.shape
    turn = cv2.getRotationMatrix2D((w / 2, h / 2), _tilt(gray, unit), 1)
    level = cv2.warpAffine(gray, turn, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    low, paper = np.percentile(level[::4, ::4], (1, 60))
    contrast = max(30.0, float(paper - low))
    ink = (level < paper - 0.4 * contrast).astype(np.uint8)
    beside = max(2, round(1.5 * unit))
    chars = _characters(ink, unit)
    long = _not_of_text(_strokes(level, unit, contrast, LONG), chars) \
        | _not_of_text(_strokes(np.ascontiguousarray(level.T), unit, contrast, LONG), np.ascontiguousarray(chars.T)).T
    bare, text = _without_text(level, ink, cv2.dilate(long, np.ones((3, 3), np.uint8)), unit)
    around = cv2.dilate(text, np.ones((beside, beside), np.uint8))
    m0, m1 = _strokes(bare, unit, contrast), _strokes(np.ascontiguousarray(bare.T), unit, contrast)
    across = _segments(m0, np.ascontiguousarray(m1.T), around, unit)
    down = _segments(m1, np.ascontiguousarray(m0.T), np.ascontiguousarray(around.T), unit)
    solid = cv2.morphologyEx(cv2.morphologyEx(ink, cv2.MORPH_CLOSE, np.ones((2 * round(0.8 * unit) + 1,) * 2, np.uint8)),
                             cv2.MORPH_OPEN, np.ones((round(12 * unit),) * 2, np.uint8))
    if solid.any():  # (small print that runs together is no solid box)
        _, parts = cv2.connectedComponents(solid, connectivity=8)
        filled = np.bincount(parts.ravel(), weights=ink.ravel()) >= 0.8 * np.bincount(parts.ravel())
        solid = (filled & (np.arange(len(filled)) > 0))[parts].astype(np.uint8)
    if solid.any():
        across += _edges(solid, unit)
        down += _edges(np.ascontiguousarray(solid.T), unit)
    rest = ink & ~cv2.dilate(m0 | m1.T, np.ones((5, 5), np.uint8))

    def runs(box, along: int) -> list[tuple[float, float]]:
        x0, y0, x1, y1 = (round(v) for v in box)
        part = rest[y0:y1, x0:x1].sum(axis=along, dtype=np.int32) > 1
        at = np.flatnonzero(np.diff(np.concatenate([[0], part.astype(np.int8), [0]])))
        o = x0 if along == 0 else y0
        return [(float(a + o), float(b + o)) for a, b in zip(at[::2], at[1::2])]

    def crossed(box) -> bool:
        x0, y0, x1, y1 = (round(v) for v in box)
        pad = round(2 * unit)
        cols = [text[y0 + pad:y1 - pad, x - beside] & text[y0 + pad:y1 - pad, x + beside]
                for x in (x0, x1) if beside <= x < w - beside]
        rows = [text[y - beside, x0 + pad:x1 - pad] & text[y + beside, x0 + pad:x1 - pad]
                for y in (y0, y1) if beside <= y < h - beside]
        return any(v.size and v.sum() > 1.5 * unit and v.mean() > 0.08 for v in cols + rows)

    dark = cv2.subtract(np.full_like(level, int(paper)), level)
    turned = np.ascontiguousarray(dark.T)
    cells = cells_of(Rules(across, down, _bars(solid, unit)), unit, runs, crossed,
                     lambda g: _dotted((dark, turned), g, unit))
    hats = _hats(level, unit)
    for c in cells:
        if c.sure and _divided(hats, c.box, unit):
            c.sure, c.why = False, "broken"
    back = cv2.invertAffineTransform(turn)
    for c in cells:
        x0, y0, x1, y1 = c.box
        q = np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]]) @ back[:, :2].T + back[:, 2]
        c.quad = (q / k).tolist()
    return cells


def cut_lines(quads: list[np.ndarray], cells: list[Cell], unit: float) -> list[np.ndarray]:
    """The text lines found in a picture (corners from the top left), those that reach over a side
    of a sure cell cut there. The characters of a number that stand each in a box of its own
    stay together."""
    sure = [np.array(c.quad, np.float32) for c in cells if c.sure]
    if not sure:
        return quads
    out = []
    for q in quads:
        w, h = float(np.linalg.norm(q[1] - q[0])), float(np.linalg.norm(q[3] - q[0]))
        parts, start = [], 0.0
        if w > 1.5 * h:
            left, right = (q[0] + q[3]) / 2, (q[1] + q[2]) / 2

            def along(a, b) -> float:  # where the line's middle meets the side from a to b
                d, e = right - left, b - a
                cross = float(d[0] * e[1] - d[1] * e[0])
                return float((a[0] - left[0]) * e[1] - (a[1] - left[1]) * e[0]) / cross if cross else -1.0

            gap = 0.75 * unit / w  # (beside the rule, not on it)
            cuts: list[float] = []
            for c in sure:
                a, b = along(c[0], c[3]), along(c[1], c[2])
                mid = left + (right - left) * (max(a, 0.0) + min(b, 1.0)) / 2
                if min(b, 1.0) - max(a, 0.0) < 0.3 * h / w or float(np.linalg.norm(c[1] - c[0])) < 1.6 * h \
                        or cv2.pointPolygonTest(c, (float(mid[0]), float(mid[1])), False) <= 0:
                    continue  # the line is not in it, or it is a box for one character
                cuts += [t for t in (a, b) if 0.3 * h / w < t < 1 - 0.3 * h / w
                         and all(abs(t - o) * w > 3 * unit for o in cuts)]
            for t in sorted(cuts):
                parts.append((start, t - gap))
                start = t + gap
        if not parts:
            out.append(q)
            continue
        for a, b in (*parts, (start, 1.0)):
            out.append(np.array([q[0] + (q[1] - q[0]) * a, q[0] + (q[1] - q[0]) * b, q[3] + (q[2] - q[3]) * b,
                                 q[3] + (q[2] - q[3]) * a], q.dtype))
    return out
