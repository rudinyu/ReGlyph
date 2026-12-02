"""Remove old text from a plain or gradient background (plan section 12, MVP).

The background around the line is modelled per colour channel as a plane
(value = a + b·x + c·y), fitted by least squares on the pixels that are
neither ink nor protected structure. The text pixels are replaced by the
model plus noise with the same spread as the real background, so the patch
keeps the scan's grain. Long horizontal and vertical rules (table lines,
underlines) are protected: they are never erased.

Textured backgrounds (paper patterns) do not fit a plane. They are repaired
like a clone stamp with a healing brush (``clone_fill``): each piece of old
text is covered with a clean patch of the same shape from beside, above or
below it, chosen so the texture continues across its edge, then shifted to
the surrounding brightness. When no clean patch with the same texture
exists (photos, busy areas), the edit is refused rather than smeared.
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
    try:
        bg = fit_background(img, samples)
    except ComplexBackground:
        return clone_fill(img, target, busy, line_h)
    if _patterned(img, samples, bg):
        # a plane plus grain would leave a flat hole in a woven or printed pattern
        try:
            return clone_fill(img, target, busy, line_h)
        except ComplexBackground:
            pass
    return fill(img, target, bg, seed)


PATTERN_MIN = 3.0  # gray levels of background structure (after smoothing away the grain)


def _patterned(img: np.ndarray, samples: np.ndarray, bg: Background) -> bool:
    """Whether the background has structure beyond the plane and the grain: the
    residual still varies after smoothing (grain does not, a pattern does)."""
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32) if img.ndim == 3 else img.astype(np.float32)
    H, W = gray.shape
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    coef = bg.coef.mean(axis=0)
    res = (gray - (coef[0] + coef[1] * xx + coef[2] * yy)) * (samples > 0)
    w = cv2.GaussianBlur((samples > 0).astype(np.float32), (0, 0), 1.5)
    sm = cv2.GaussianBlur(res, (0, 0), 1.5) / np.maximum(w, 1e-3)
    sel = (samples > 0) & (w > 0.5)
    return bool(sel.sum() >= MIN_SAMPLES and float(sm[sel].std()) > PATTERN_MIN)


CLONE_MAX_MISMATCH = 1.6  # ring RMS difference over the texture's spread
CLONE_MAX_STAT_DIFF = 0.35  # source vs surroundings: relative difference of spread


def clone_fill(img: np.ndarray, target: np.ndarray, busy: np.ndarray, line_h: float) -> np.ndarray:
    """Cover ``target`` with patches of clean background (a clone stamp).

    For each connected piece: candidate offsets left/right (beyond the piece)
    and above/below (a line height or more) whose source has no ink; the one
    whose copy best continues the texture on a ring around the piece wins.
    The copy is shifted by the ring's mean difference (healing), and its edge
    blended over two pixels. Raises ComplexBackground when no candidate's
    texture matches the surroundings."""
    out = img.copy()
    H, W = img.shape[:2]
    work = img.astype(np.float32)
    n, lab, stats, _ = cv2.connectedComponentsWithStats((target > 0).astype(np.uint8), connectivity=8)
    lh = max(4, int(round(line_h)))
    for k in range(1, n):
        x, y, w, h, _a = stats[k]
        m = lab[y:y + h, x:x + w] == k
        pad = max(3, lh // 6)
        X0, Y0, X1, Y1 = max(0, x - pad), max(0, y - pad), min(W, x + w + pad), min(H, y + h + pad)
        mm = np.zeros((Y1 - Y0, X1 - X0), bool)
        mm[y - Y0:y - Y0 + h, x - X0:x - X0 + w] = m
        ring = cv2.dilate(mm.astype(np.uint8), np.ones((2 * pad + 1, 2 * pad + 1), np.uint8)) > 0
        ring &= ~mm & ~(busy[Y0:Y1, X0:X1] > 0)
        if ring.sum() < 8:
            raise ComplexBackground("not enough background around the text to match a patch")
        dst = work[Y0:Y1, X0:X1]
        spread = float(dst[ring].std()) or 1.0
        offsets = [(dx, 0) for dx in range(-6 * lh, 6 * lh + 1, max(1, lh // 4)) if abs(dx) >= w + pad]
        offsets += [(dx, dy) for dy in (-2 * lh, -lh - pad, lh + pad, 2 * lh) for dx in range(-lh, lh + 1, max(1, lh // 3))]
        best = None
        for dx, dy in offsets:
            sx0, sy0 = X0 + dx, Y0 + dy
            if sx0 < 0 or sy0 < 0 or sx0 + (X1 - X0) > W or sy0 + (Y1 - Y0) > H:
                continue
            sb = busy[sy0:sy0 + Y1 - Y0, sx0:sx0 + X1 - X0] > 0
            if (sb & (mm | ring)).any():
                continue
            src = work[sy0:sy0 + Y1 - Y0, sx0:sx0 + X1 - X0]
            d = src[ring] - dst[ring]
            d -= d.mean(axis=0)  # healing removes the mean difference
            score = float(np.sqrt((d ** 2).mean())) / spread
            if best is None or score < best[0]:
                best = (score, src, dst[ring].mean(axis=0) - src[ring].mean(axis=0))
        if best is None or best[0] > CLONE_MAX_MISMATCH:
            raise ComplexBackground("the background is textured and no clean patch around the text matches it")
        score, src, shift = best
        if abs(float(src[mm].std()) - spread) > CLONE_MAX_STAT_DIFF * spread and src[mm].size > 30:
            raise ComplexBackground("the background is textured and no clean patch around the text matches it")
        patch = src + shift
        # blend the patch edge over two pixels so no seam shows
        alpha = cv2.GaussianBlur(mm.astype(np.float32), (0, 0), 1.0)
        alpha = np.maximum(alpha, mm.astype(np.float32))[..., None]
        reg = out[Y0:Y1, X0:X1].astype(np.float32)
        out[Y0:Y1, X0:X1] = np.clip(reg * (1 - alpha) + patch * alpha, 0, 255).astype(np.uint8)
        work[Y0:Y1, X0:X1] = out[Y0:Y1, X0:X1].astype(np.float32)
    return out
