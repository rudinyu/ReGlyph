"""The parts of a scanned picture that are not text, as objects of their own (ADR 0015).

After a page is rebuilt as text (ADR 0012), what is left on the picture are table
lines, logos, photos, seals and signatures. ``find_objects`` finds them:

- long thin horizontal and vertical runs of ink are table lines, drawn again as
  vector lines (sharp at any zoom, a few bytes each);
- the rest of the ink is grouped into blocks (parts closer than a few millimetres
  belong together); each block becomes a picture of its own, cut from the scan with
  a soft mask, so the paper around it is transparent and what lies under shows;
- specks (scanner dust, what erasing a line left) are dropped.

The paper itself becomes plain white. Everything is in the picture's pixels (x right,
y down), upright as the text reads.
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

INK = (24, 96)  # a pixel is ink this far from the paper's colour (0-255, largest channel difference):
                # the page's own threshold (Otsu), within these bounds, so a faded fax is found too
SOFT = (16, 64)  # mask: transparent at or below the first difference, opaque at or above the second


@dataclass(frozen=True)
class Block:
    box: tuple[int, int, int, int]  # x0, y0, x1, y1 (pixels, x1 and y1 excluded)


@dataclass(frozen=True)
class Rule:
    start: tuple[float, float]
    end: tuple[float, float]
    width: float  # pixels
    color: tuple[float, float, float]  # RGB 0-1


def paper_colour(pixels: np.ndarray) -> np.ndarray:
    """The paper's colour (BGR): the middle of the lighter part of the picture."""
    gray = cv2.cvtColor(pixels, cv2.COLOR_BGR2GRAY)
    light = pixels[gray >= np.percentile(gray, 60)]
    return np.median(light, axis=0) if len(light) else np.array([255.0, 255.0, 255.0])


def ink_distance(pixels: np.ndarray, paper: np.ndarray) -> np.ndarray:
    """For each pixel, its largest channel difference from the paper (uint8)."""
    return np.abs(pixels.astype(np.int16) - paper.astype(np.int16)).max(axis=2).clip(0, 255).astype(np.uint8)


def _rules(ink: np.ndarray, pixels: np.ndarray, along: int) -> tuple[list[Rule], np.ndarray]:
    """Long thin runs of ink in one direction (0 = horizontal, 1 = vertical)."""
    h, w = ink.shape
    length = max(60, max(h, w) // 15)  # longer than a seal's or a letter's flat part (14 mm on A4)
    thick = max(3, min(h, w) // 150)
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (length, 1) if along == 0 else (1, length))
    runs = cv2.morphologyEx(ink, cv2.MORPH_OPEN, kernel)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(runs, connectivity=8)
    out, mask = [], np.zeros_like(ink)
    for k in range(1, n):
        x, y, bw, bh, area = stats[k]
        size, across = (bw, bh) if along == 0 else (bh, bw)
        if size < length or across > thick:
            continue
        sel = labels == k
        mask[sel] = 255
        b, g, r = pixels[sel].mean(axis=0) / 255
        width = max(1.0, area / size)
        if along == 0:
            mid = y + bh / 2
            out.append(Rule((float(x), mid), (float(x + bw), mid), width, (r, g, b)))
        else:
            mid = x + bw / 2
            out.append(Rule((mid, float(y)), (mid, float(y + bh)), width, (r, g, b)))
    return out, mask


def find_objects(pixels: np.ndarray, regions: list[tuple[int, int, int, int]] | None = None
                 ) -> tuple[list[Block], list[Rule]]:
    """The blocks and rules of ``pixels`` (BGR). ``regions`` (pixel boxes, from a layout
    model) keep together the ink of each region as one block."""
    h, w = pixels.shape[:2]
    paper = paper_colour(pixels)
    dist = ink_distance(pixels, paper)
    level, _ = cv2.threshold(dist, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    ink = np.where(dist > min(max(level, INK[0]), INK[1]), 255, 0).astype(np.uint8)
    rules: list[Rule] = []
    lines = np.zeros_like(ink)
    for along in (0, 1):
        found, mask = _rules(ink, pixels, along)
        rules += found
        lines |= mask
    rest = ink & ~cv2.dilate(lines, np.ones((3, 3), np.uint8))
    reach = max(5, min(h, w) // 100)  # parts closer than this belong together (2-3 mm at 300 dpi)
    grouped = cv2.dilate(rest, cv2.getStructuringElement(cv2.MORPH_RECT, (reach, reach)))
    for x0, y0, x1, y1 in regions or ():
        x0, y0, x1, y1 = max(0, x0), max(0, y0), min(w, x1), min(h, y1)
        if x1 > x0 and y1 > y0 and rest[y0:y1, x0:x1].any():
            grouped[y0:y1, x0:x1] = 255  # one region, one block
    n, labels, stats, _ = cv2.connectedComponentsWithStats(grouped, connectivity=8)
    speck = max(30, (min(h, w) // 300) ** 2 * 4)
    blocks = []
    for k in range(1, n):
        x, y, bw, bh, _area = stats[k]
        own = rest[y:y + bh, x:x + bw][labels[y:y + bh, x:x + bw] == k]
        if np.count_nonzero(own) < speck:
            continue
        pad = 2
        blocks.append(Block((max(0, x - pad), max(0, y - pad), min(w, x + bw + pad), min(h, y + bh + pad))))
    return _merge_inside(blocks), rules


def _merge_inside(blocks: list[Block]) -> list[Block]:
    """A block lying mostly inside another (the text in a seal's ring, the parts of a
    logo) joins it: their boxes overlap, so as two pictures they would cover each other."""
    boxes = [list(b.box) for b in blocks]
    merged = True
    while merged:
        merged = False
        for i in range(len(boxes)):
            for j in range(len(boxes)):
                if i == j or boxes[i] is None or boxes[j] is None:
                    continue
                a, b = boxes[i], boxes[j]
                ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
                iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
                if ix * iy > 0.5 * (b[2] - b[0]) * (b[3] - b[1]):
                    boxes[i] = [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])]
                    boxes[j] = None
                    merged = True
    return [Block(tuple(b)) for b in boxes if b is not None]


def cut(pixels: np.ndarray, block: Block, paper: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The block's colours (RGB) and its soft mask (the paper transparent)."""
    x0, y0, x1, y1 = block.box
    part = pixels[y0:y1, x0:x1]
    d = ink_distance(part, paper).astype(np.float32)
    lo, hi = SOFT
    alpha = ((d - lo) * (255 / (hi - lo))).clip(0, 255).astype(np.uint8)
    return cv2.cvtColor(part, cv2.COLOR_BGR2RGB), alpha
