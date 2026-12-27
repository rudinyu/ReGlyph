"""Finding the places of a page meant to be filled in (ADR 0009).

Two kinds: the blank above a ruled line beside a label (``rule``), and the blank
between two pieces of text on a row (``gap``). Nothing is read: the caller gives
the boxes of the text. The result only says where to offer a text box and how to
line it up; text can be added anywhere else as well.
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

Box = tuple[float, float, float, float]  # x0, y0, x1, y1, y down

MIN_RULE = 1.4  # shortest line to write on, in text heights (＿月＿日)
MIN_STROKES = 1.2  # within a text, in heights of that text: a stroke is no longer than its character
MAX_THICK = 0.35  # a thicker bar is not a line to write on
LABEL_NEAR = 3.0  # the label stands no farther from the line's end than this
MIN_GAP = 2.5


@dataclass(frozen=True)
class Blank:
    kind: str  # "rule" | "gap"
    box: Box  # where text goes; its bottom is the line, or the bottom of the text beside it


def _overlap(a0: float, a1: float, b0: float, b1: float) -> float:
    return min(a1, b1) - max(a0, b0)


def find(gray: np.ndarray, texts: list[Box], scale: float = 1.0, avoid: list[Box] = (),
         pictures: list[Box] = ()) -> list[Blank]:
    """Blanks of a page image. ``texts`` (ink boxes), ``avoid`` (seals) and ``pictures`` (those
    placed on a native page) and the result are in the caller's unit, of which ``scale`` pixels make one."""
    texts = [tuple(float(v) for v in t) for t in texts if t[2] > t[0] and t[3] > t[1]]
    if not texts:
        return []
    high = float(np.median([min(t[3] - t[1], t[2] - t[0]) for t in texts]))
    if high * scale < 4:
        return []
    ink = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]

    def empty(x0: float, y0: float, x1: float, y1: float) -> bool:
        part = ink[max(0, int(y0 * scale)):max(0, int(y1 * scale)), max(0, int(x0 * scale)):max(0, int(x1 * scale))]
        return part.size > 0 and float((part > 0).mean()) < 0.02

    def allowed(b: Box) -> bool:
        return not any(_overlap(b[0], b[2], a[0], a[2]) > 0 and _overlap(b[1], b[3], a[1], a[3]) > 0 for a in avoid)

    # a photo: no text of the page stands on it, as it does on the picture of a form; nor is it a ruled line itself
    photos = [p for p in pictures if p[3] - p[1] > high and not any(
        p[0] < (t[0] + t[2]) / 2 < p[2] and p[1] < (t[1] + t[3]) / 2 < p[3] for t in texts)]

    def on_photo(b: Box) -> bool:  # the line is the photo's edge, or something seen in it
        return any(p[1] - 0.1 * high <= b[3] <= p[3] + 0.1 * high and _overlap(b[0], b[2], p[0], p[2]) > 0.5 * (b[2] - b[0])
                   for p in photos)

    out = [Blank("rule", b) for b in _rules(ink, texts, high, scale, empty) if allowed(b) and not on_photo(b)]
    for i, left in enumerate(texts):
        row = [t for j, t in enumerate(texts) if j != i and t[0] >= left[2] - 0.2 * high
               and _overlap(left[1], left[3], t[1], t[3]) > 0.6 * min(left[3] - left[1], t[3] - t[1])]
        if not row:
            continue
        right = min(row, key=lambda t: t[0])
        # rows of a tilted or tight page overlap: the blank is as high as both its neighbours
        b = (left[2], max(left[1], right[1]), right[0], min(left[3], right[3]))
        if (b[2] - b[0] >= MIN_GAP * high and allowed(b) and empty(b[0] + 0.2 * high, b[1], b[2] - 0.2 * high, b[3])
                and not any(_overlap(b[0], b[2], o.box[0], o.box[2]) > 0.3 * (b[2] - b[0])
                            and abs(o.box[3] - b[3]) < high for o in out if o.kind == "rule")):
            out.append(Blank("gap", b))
    return sorted(out, key=lambda o: (round(o.box[3] / high), o.box[0]))


def _rules(ink: np.ndarray, texts: list[Box], high: float, scale: float, empty) -> list[Box]:
    h = high * scale
    # thickened first: a line of a tilted scan climbs a pixel every now and then
    runs = cv2.morphologyEx(cv2.dilate(ink, np.ones((3, 1), np.uint8)), cv2.MORPH_OPEN,
                            np.ones((1, max(3, int(MIN_RULE * h))), np.uint8))
    n, _labels, stats, _ = cv2.connectedComponentsWithStats(runs, connectivity=8)
    out = []
    for x, y, w, thick, _area in stats[1:n]:
        if thick > MAX_THICK * h + 0.02 * w:
            continue
        x0, x1, top = x / scale, (x + w) / scale, (y + 1) / scale
        near = [t for t in texts if t[1] < top - 0.2 * high and t[3] > top - 0.7 * high
                and _overlap(t[0], t[2], x0, x1) > 0.3 * high]
        # 年＿月＿日 is found as one piece of text: its lines have their labels within it
        within = [t for t in near if t[0] < x0 - 0.5 * high and t[2] > x1 + 0.5 * high]
        if any(x1 - x0 < MIN_STROKES * min(t[3] - t[1], t[2] - t[0]) for t in within):
            continue  # a stroke of a character, in a title larger than the other text
        on = sorted((t[0], t[2]) for t in near if t not in within)
        if any(a > x0 + high and b < x1 - high for a, b in on):
            continue  # something is written in the middle of it: filled in already
        start, end = x0, x1
        for a, b in on:  # a label, or （簽章）, that stands on either end of the line
            if a <= x0 + high:
                start = max(start, b)
            else:
                end = min(end, a)
        box = (start, top - high, end, top)
        beside = bool(within) or any(_overlap(t[1], t[3], box[1], box[3]) > 0.3 * high
                     and (-high <= start - t[2] <= LABEL_NEAR * high or -high <= t[0] - end <= LABEL_NEAR * high)
                     for t in texts)
        pad = 0.15 * high
        if (end - start >= MIN_RULE * high * 0.8 and beside
                and empty(start + pad, box[1] + 0.1 * high, end - pad, top - 0.15 * high)):
            out.append(box)
    return out
