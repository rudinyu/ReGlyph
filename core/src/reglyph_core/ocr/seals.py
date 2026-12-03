"""Reading text through red or blue seals (OCR input only).

A seal (company chop, 發票專用章, a dated receipt stamp) printed over a line
hides strokes and adds its own characters, so OCR misreads the line or merges
the seal's text into it. Seal ink is a strongly coloured filter: a red seal
lets red light through, so in the red channel the seal almost vanishes while
black text stays dark (blue seals: the blue channel).

``see_through`` finds seals (large coloured connected shapes: rings, frames,
filled blocks; not coloured text lines, whose glyphs are separate small
pieces) and, inside them only, replaces each pixel with its seal-transparent
channel, rescaled so the paper under the seal matches the paper beside it.

This only changes the image the OCR reads. The document and anything saved
are never changed, and image edits under a seal stay refused
(``render.raster_edit._under_stamp``).
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

MIN_SAT = 70  # HSV saturation of seal ink
MIN_VAL = 60  # not the dark text itself
RED_HUES = ((0, 12), (160, 180))
BLUE_HUES = ((95, 135),)
MIN_SIZE_FRACTION = 0.05  # a seal's bounding box: at least this share of the page's shorter side
MIN_SIZE_PX = 60
MAX_ASPECT = 3.0  # seals are round, oval or roughly square; a coloured text line is long
MIN_FRAME = 0.8  # share of directions where the outer edge has ink (ring or frame)
GHOST_LEVELS = 60  # corrected seal pixels this close to the paper are paper (text under a seal is far darker)


@dataclass(frozen=True)
class Seal:
    box: tuple[int, int, int, int]  # x0, y0, x1, y1 (pixels)
    color: str  # "red" | "blue"


def _hue_mask(hsv: np.ndarray, ranges) -> np.ndarray:
    h, s, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    m = np.zeros(h.shape, bool)
    for lo, hi in ranges:
        m |= (h >= lo) & (h <= hi)
    return m & (s >= MIN_SAT) & (v >= MIN_VAL)


def _framed(m: np.ndarray, rays: int = 48) -> float:
    """Share of directions from the centre in which the outer quarter of the
    shape holds ink: a ring or frame encloses its text (≈1), a word does not."""
    h, w = m.shape
    cy, cx = (h - 1) / 2, (w - 1) / 2
    hits = 0
    for a in np.linspace(0, 2 * np.pi, rays, endpoint=False):
        dy, dx = np.sin(a), np.cos(a)
        # distance to the box edge along this ray
        t_edge = min(cx / abs(dx) if abs(dx) > 1e-6 else np.inf, cy / abs(dy) if abs(dy) > 1e-6 else np.inf)
        ts = np.linspace(0.75 * t_edge, t_edge, 12)
        ys = np.clip(np.round(cy + ts * dy).astype(int), 0, h - 1)
        xs = np.clip(np.round(cx + ts * dx).astype(int), 0, w - 1)
        hits += bool(m[ys, xs].any())
    return hits / rays


def find(img: np.ndarray) -> list[tuple[Seal, np.ndarray]]:
    """Seals in a BGR image, each with its ink mask (bool, image-sized)."""
    if img.ndim != 3:
        return []
    H, W = img.shape[:2]
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    min_side = max(MIN_SIZE_PX, MIN_SIZE_FRACTION * min(H, W))
    found = []
    for color, ranges in (("red", RED_HUES), ("blue", BLUE_HUES)):
        ink = _hue_mask(hsv, ranges)
        if ink.sum() < min_side * 2:
            continue
        # a seal's ring, frame and characters join up once slightly grown
        k = max(3, int(round(min_side * 0.08)) | 1)
        grown = cv2.morphologyEx(ink.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((k, k), np.uint8))
        n, lab, stats, _ = cv2.connectedComponentsWithStats(grown, connectivity=8)
        for i in range(1, n):
            x, y, w, h, _a = stats[i]
            if min(w, h) < min_side or max(w, h) > MAX_ASPECT * min(w, h):
                continue
            mask = (lab == i) & ink
            if _framed(mask[y:y + h, x:x + w]) < MIN_FRAME:
                continue  # big coloured text, not a seal
            found.append((Seal((x, y, x + w, y + h), color), mask))
    return found


def see_through(img: np.ndarray) -> tuple[np.ndarray, list[Seal]]:
    """The image with seal ink made transparent (for OCR), and the seals found.
    Returns the input itself when there is no seal."""
    seals = find(img)
    if not seals:
        return img, []
    out = img.copy()
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32)
    sat = hsv[..., 1].astype(np.float32)
    for seal, _ in seals:
        x0, y0, x1, y1 = seal.box
        ch = 2 if seal.color == "red" else 0  # BGR: red passes R, blue passes B
        area = np.zeros(gray.shape, bool)
        area[y0:y1, x0:x1] = True
        # all ink of the seal's colour inside its box: ring, frame and the
        # seal's own characters (separate pieces), plus their soft edges
        ink = _hue_mask(hsv, RED_HUES if seal.color == "red" else BLUE_HUES) & area
        if ink.sum() < 20:
            continue
        sel = (cv2.dilate(ink.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0) & area
        through = img[..., ch].astype(np.float32)
        # paper beside the seal, and its value in the seal's channel
        ring = (cv2.dilate(area.astype(np.uint8), np.ones((31, 31), np.uint8)) > 0) & ~sel
        light = ring & (gray >= np.percentile(gray[ring], 60))
        seal_only = ink & (through >= np.percentile(through[ink], 40))
        if light.sum() < 20 or seal_only.sum() < 20:
            continue
        paper_gray = float(np.median(gray[light]))
        paper_ch = max(float(np.median(through[light])), 1.0)
        # the seal ink's transmission in its own channel (ink multiplies the paper)
        t = min(1.0, max(float(np.median(through[seal_only])), 1.0) / paper_ch)
        # how much seal ink covers each pixel: its saturation against the
        # seal's own (soft stroke edges are partly covered); the channel then
        # holds paper_ch · (1 − c + c·t) · (whatever lies under the seal)
        s_ink = max(float(np.median(sat[seal_only])), 1.0)
        c = np.clip(sat[sel] / s_ink, 0.0, 1.0)
        gain = paper_gray / (paper_ch * (1.0 - c + c * t))
        v = np.clip(through[sel] * gain, 0, 255)
        # what is left of the seal's stroke edges: tinted, and close to the
        # paper after the correction (text under the seal stays far darker)
        ghost = np.abs(v - paper_gray) < GHOST_LEVELS
        v[ghost] = paper_gray
        out[sel] = v.astype(np.uint8)[:, None]
    return out, [s for s, _ in seals]
