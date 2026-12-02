"""Remove old text from a plain or gradient background (plan section 12, MVP).

The background around the line is modelled per colour channel as a plane
(value = a + b·x + c·y), fitted by least squares on the pixels that are
neither ink nor protected structure. The text pixels are replaced by the
model plus noise with the same spread as the real background, so the patch
keeps the scan's grain. Long horizontal and vertical rules (table lines,
underlines) are protected: they are never erased.

Textured backgrounds (paper patterns, photos, stamps) do not fit a plane;
they are refused rather than smeared (texture repair is a version-2 feature).
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

COMPLEX_STD = 14.0  # background spread (gray levels) above which the background is "complex"
MIN_SAMPLES = 60


class ComplexBackground(Exception):
    pass


@dataclass
class Background:
    coef: np.ndarray  # (3, 3): per channel a, b, c
    std: np.ndarray  # (3,) residual spread per channel


def rules(ink: np.ndarray, line_h: float) -> np.ndarray:
    """Long horizontal/vertical strokes (table rules, underlines) inside ``ink``."""
    n = max(15, int(line_h * 3))
    horiz = cv2.morphologyEx(ink, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (n, 1)))
    vert = cv2.morphologyEx(ink, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, n)))
    return cv2.dilate(horiz | vert, np.ones((3, 3), np.uint8))


def fit_background(img: np.ndarray, samples: np.ndarray) -> Background:
    ys, xs = np.nonzero(samples)
    if len(xs) < MIN_SAMPLES:
        raise ComplexBackground("not enough background around the text to model it")
    a = np.stack([np.ones_like(xs, np.float32), xs.astype(np.float32), ys.astype(np.float32)], 1)
    coef, std = [], []
    for ch in range(3):
        v = img[ys, xs, ch].astype(np.float32)
        c, *_ = np.linalg.lstsq(a, v, rcond=None)
        # one robust pass: drop the worst 5 % (stray specks, neighbouring ink halos)
        r = np.abs(a @ c - v)
        keep = r <= np.percentile(r, 95)
        c, *_ = np.linalg.lstsq(a[keep], v[keep], rcond=None)
        coef.append(c)
        std.append(float(np.std(a[keep] @ c - v[keep])))
    bg = Background(np.array(coef, np.float32), np.array(std, np.float32))
    if float(bg.std.max()) > COMPLEX_STD:
        raise ComplexBackground(f"the background is textured (spread {bg.std.max():.0f}); "
                                "only plain or gradient backgrounds can be repaired in this version")
    return bg


def fill(img: np.ndarray, mask: np.ndarray, bg: Background, seed: int) -> np.ndarray:
    """Replace ``mask`` pixels with the background model plus matching grain (deterministic)."""
    out = img.copy()
    ys, xs = np.nonzero(mask)
    if not len(xs):
        return out
    rng = np.random.default_rng(seed)
    a = np.stack([np.ones_like(xs, np.float32), xs.astype(np.float32), ys.astype(np.float32)], 1)
    for ch in range(3):
        v = a @ bg.coef[ch] + rng.normal(0, bg.std[ch], len(xs)).astype(np.float32)
        out[ys, xs, ch] = np.clip(v, 0, 255).astype(np.uint8)
    return out


def erase(img: np.ndarray, region: np.ndarray, ink: np.ndarray, line_h: float, seed: int,
          keep: np.ndarray | None = None) -> np.ndarray:
    """Erase the ink inside ``region`` (uint8 masks, 255 = yes) from ``img`` (BGR crop).
    ``keep``: pixels that must not change (neighbouring glyphs the halo would touch)."""
    protect = rules(ink, line_h)
    if keep is not None:
        protect = cv2.bitwise_or(protect, keep)
    halo = max(2, int(round(line_h * 0.06)))
    target = cv2.dilate(cv2.bitwise_and(ink, region), np.ones((2 * halo + 1, 2 * halo + 1), np.uint8))
    target = cv2.bitwise_and(target, cv2.bitwise_not(protect))
    busy = cv2.dilate(ink, np.ones((2 * halo + 3, 2 * halo + 3), np.uint8)) | protect
    ring = cv2.dilate(region, np.ones((int(line_h) | 1, int(line_h) | 1), np.uint8))
    samples = cv2.bitwise_and(ring, cv2.bitwise_not(busy))
    bg = fit_background(img, samples)
    return fill(img, target, bg, seed)
