"""Measuring glyph outlines, to make a substitute font look like the original
(architecture plan section 4): how large its glyphs must be drawn, where its
baseline must sit, and whether the original has the contrasting strokes of a
serif (Ming) face or the even strokes of a sans (Hei) face.

Outlines are measured in 1/1000 em, so fonts of any units per em compare.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from statistics import median

from fontTools.pens.basePen import BasePen

Contour = list[tuple[float, float]]

CURVE_STEPS = 8
SCAN_LINES = 64
MAX_STROKE = 200.0  # a longer run is the length of a stroke, not its thickness
MIN_REF = 300.0  # flat glyphs (一, -) say nothing reliable about the size
SCALE_LIMITS = (0.75, 1.25)
SCALE_DEADBAND = 0.02
SHIFT_LIMIT = 150.0
SHIFT_DEADBAND = 15.0
MIN_RUNS = 100  # fewer say nothing reliable about the strokes
SERIF_CONTRAST = 1.6  # vertical strokes this much thicker than horizontal ones


class _FlattenPen(BasePen):
    def __init__(self, glyph_set, scale: float):
        super().__init__(glyph_set)
        self.scale = scale
        self.contours: list[Contour] = []

    def _add(self, p) -> None:
        self.contours[-1].append((p[0] * self.scale, p[1] * self.scale))

    def _moveTo(self, p):
        self.contours.append([])
        self._add(p)

    def _lineTo(self, p):
        self._add(p)

    def _curveToOne(self, p1, p2, p3):
        p0 = self._getCurrentPoint()
        for i in range(1, CURVE_STEPS + 1):
            t = i / CURVE_STEPS
            u = 1 - t
            self._add(tuple(u * u * u * a + 3 * u * u * t * b + 3 * u * t * t * c + t * t * t * d
                            for a, b, c, d in zip(p0, p1, p2, p3)))


def outline(glyph_set, name: str, scale: float) -> list[Contour]:
    pen = _FlattenPen(glyph_set, scale)
    glyph_set[name].draw(pen)
    return [c for c in pen.contours if len(c) > 2]


def bounds(contours: list[Contour]) -> tuple[float, float, float, float] | None:
    xs = [x for c in contours for x, _ in c]
    ys = [y for c in contours for _, y in c]
    return (min(xs), min(ys), max(xs), max(ys)) if xs else None


def is_ideograph(ch: str) -> bool:
    return unicodedata.name(ch, "").startswith("CJK ") and unicodedata.category(ch) == "Lo"


def is_full_width(ch: str) -> bool:
    return unicodedata.east_asian_width(ch) in "WF"


def reference_kind(text: str):
    """Which of the original's characters can size the new ``text``."""
    if any(is_ideograph(c) for c in text):
        return is_ideograph
    if any(c.isdigit() for c in text) and not any(c.isalpha() for c in text):
        return lambda c: c.isascii() and c.isdigit()
    return lambda c: c.isascii() and c.isalnum()


@dataclass(frozen=True)
class SizeMatch:
    scale: float = 1.0  # draw the substitute at this multiple of the original size
    shift: float = 0.0  # raise it by this much (1/1000 of the original size)


def match_size(pairs: Iterable[tuple[list[Contour], list[Contour]]]) -> SizeMatch:
    """``pairs``: the same character in the original and in the substitute."""
    boxes = []
    for orig, sub in pairs:
        a, b = bounds(orig), bounds(sub)
        if a is None or b is None:
            continue
        ha, hb = a[3] - a[1], b[3] - b[1]
        if min(ha, hb) < MIN_REF or max(ha, hb) > 2000:  # flat glyph, or units we misread
            continue
        boxes.append((a, b))
    if not boxes:
        return SizeMatch()
    scale = median((a[3] - a[1]) / (b[3] - b[1]) for a, b in boxes)
    scale = min(max(scale, SCALE_LIMITS[0]), SCALE_LIMITS[1])
    if abs(scale - 1) < SCALE_DEADBAND:
        scale = 1.0
    shift = median((a[1] + a[3]) / 2 - scale * (b[1] + b[3]) / 2 for a, b in boxes)
    shift = min(max(shift, -SHIFT_LIMIT), SHIFT_LIMIT)
    if abs(shift) < SHIFT_DEADBAND:
        shift = 0.0
    return SizeMatch(round(scale, 3), round(shift, 1))


def _runs(contours: list[Contour], axis: int) -> list[float]:
    """Lengths of the inked runs along scan lines parallel to ``axis`` (0: x)."""
    box = bounds(contours)
    if box is None:
        return []
    other = 1 - axis
    lo, hi = box[other], box[other + 2]
    out = []
    for i in range(SCAN_LINES):
        at = lo + (hi - lo) * (i + 0.5) / SCAN_LINES
        hits = []
        for c in contours:
            for p, q in zip(c, c[1:] + c[:1]):
                if (p[other] <= at) != (q[other] <= at):
                    t = (at - p[other]) / (q[other] - p[other])
                    hits.append((p[axis] + t * (q[axis] - p[axis]), 1 if q[other] > p[other] else -1))
        winding, start = 0, 0.0
        for pos, step in sorted(hits):  # non-zero winding: overlapping strokes count once
            if winding == 0:
                start = pos
            winding += step
            if winding == 0 and 0 < pos - start < MAX_STROKE:
                out.append(pos - start)
    return out


def stroke_contrast(glyphs: Iterable[list[Contour]]) -> float | None:
    """Thickness of vertical strokes over that of horizontal ones, or None when
    there is too little ink to say."""
    across, down = [], []
    for g in glyphs:
        across += _runs(g, 0)
        down += _runs(g, 1)
    if len(across) < MIN_RUNS or len(down) < MIN_RUNS:
        return None
    return median(across) / median(down)


def stem_runs(contours: list[Contour]) -> list[float]:
    """Thicknesses of a glyph's upright strokes, along lines across it."""
    return _runs(contours, 0)


def stem_width(runs: Iterable[list[float]]) -> float | None:
    """How thick the upright strokes of some glyphs (their ``stem_runs``) are, or
    None when there is too little ink to say."""
    every = [r for one in runs for r in one]
    return median(every) if len(every) >= MIN_RUNS else None


def class_from_strokes(glyphs: Iterable[tuple[str, list[Contour]]]) -> str | None:
    """"serif" or "sans" from the original's own characters. Digits are not
    used: even in serif faces their strokes are too even to tell."""
    glyphs = list(glyphs)
    chosen = [g for c, g in glyphs if is_ideograph(c)] or [g for c, g in glyphs if c.isascii() and c.isalpha()]
    c = stroke_contrast(chosen)
    return None if c is None else "serif" if c >= SERIF_CONTRAST else "sans"
