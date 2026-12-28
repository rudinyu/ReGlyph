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
the surrounding brightness. When no single patch fits (irregular blotches,
photo backgrounds), the hole is filled with PatchMatch (``patchmatch.fill``,
content-aware fill built from many small pieces of the surrounding
background). When even that does not continue the texture, the edit is
refused rather than smeared.
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from . import ground, interrupt, patchmatch

COMPLEX_STD = 14.0  # background spread (gray levels) above which the background is "complex"
MIN_SAMPLES = 60


class ComplexBackground(Exception):
    pass


@dataclass
class Background:
    coef: np.ndarray  # (3, 3): per channel a, b, c
    std: np.ndarray  # (3,) residual spread per channel


def rules(ink: np.ndarray, line_h: float, around: bool = False) -> np.ndarray:
    """Long horizontal/vertical strokes (table rules, underlines) inside ``ink``. ``around``:
    ``ink`` is a line with some paper around it, where what runs from edge to edge is a rule
    however short it is: the sides of a small cell."""
    n = max(15, int(line_h * 3))
    wide, high = (min(n, max(15, int(0.9 * v))) if around else n for v in (ink.shape[1], ink.shape[0]))
    horiz = cv2.morphologyEx(ink, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (wide, 1)))
    vert = cv2.morphologyEx(ink, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, high)))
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
    # (a rule inside the region is not erased, so neither are its soft edges)
    target = cv2.dilate(cv2.bitwise_and(cv2.bitwise_and(ink, region), cv2.bitwise_not(protect)), np.ones((2 * halo + 1, 2 * halo + 1), np.uint8))
    target = cv2.bitwise_and(target, cv2.bitwise_not(protect))
    busy = cv2.dilate(ink, np.ones((2 * halo + 3, 2 * halo + 3), np.uint8)) | protect
    ring = cv2.dilate(region, np.ones((int(line_h) | 1, int(line_h) | 1), np.uint8))
    samples = cv2.bitwise_and(ring, cv2.bitwise_not(busy))
    if int((samples > 0).sum()) < MIN_SAMPLES:
        samples = _wider_samples(img, samples, ring, busy, line_h)
    out = _repair(img, target, samples, busy, line_h, seed, ink)
    if ground.checked():  # was the old text really removed? (edits made before this was asked replay as they were)
        n = 2 * max(2, int(round(line_h * 0.12))) + 1
        zone = cv2.dilate(region, np.ones((n, n), np.uint8))
        others = cv2.dilate(cv2.bitwise_and(ink, cv2.bitwise_not(region)), np.ones((2 * halo + 1, 2 * halo + 1), np.uint8))
        if ground.remains(out, target, zone, cv2.bitwise_or(others, protect), halo, line_h) > ground.MAX_REMAINS:
            if not ground.forced():
                raise ComplexBackground(ground.REMAINS)
            # an outline or a shadow: all that stood there goes, not only the strokes
            whole = cv2.bitwise_and(zone, cv2.bitwise_not(cv2.bitwise_or(others, protect)))
            near = cv2.dilate(target, np.ones((2 * n + 1, 2 * n + 1), np.uint8))
            whole = cv2.bitwise_and(whole, near)
            out = _repair(img, whole, cv2.bitwise_and(samples, cv2.bitwise_not(whole)), cv2.bitwise_or(busy, whole),
                          line_h, seed, ink)
    return out


MAX_FILL = 40  # steps of 2 px: more than half of any stroke


def from_edges(img: np.ndarray, holes: np.ndarray) -> np.ndarray:
    """``img`` as floats, its ``holes`` (a mask) filled from their edges inwards: each pixel the
    mean of those next to it that are known. (The OpenCV the app ships has no inpainting, ADR 0013.)"""
    whole = img.astype(np.float32)
    ys, xs = np.nonzero(holes)
    if not len(ys):
        return whole
    area = np.s_[max(0, ys.min() - 3):ys.max() + 4, max(0, xs.min() - 3):xs.max() + 4]
    out, known = whole[area].copy(), (~holes[area]).astype(np.float32)
    if not known.any():
        return whole
    out[known == 0] = 0
    kernel = cv2.getGaussianKernel(5, 1.2).astype(np.float32)
    kernel = kernel @ kernel.T
    for _ in range(MAX_FILL):
        weight = cv2.filter2D(known, -1, kernel, borderType=cv2.BORDER_CONSTANT)
        total = cv2.filter2D(out, -1, kernel, borderType=cv2.BORDER_CONSTANT)
        edge = (known == 0) & (weight > 0.2)
        if not edge.any():
            edge = (known == 0) & (weight > 0)
        out[edge] = total[edge] / weight[edge][:, None]
        known[edge] = 1
        if known.all():
            break
    if not known.all():  # the middle of a large part
        out[known == 0] = out[known > 0].mean(axis=0)
    whole[area] = out
    return whole


def _smooth_fill(img: np.ndarray, target: np.ndarray, busy: np.ndarray, line_h: float, seed: int) -> np.ndarray:
    """What an edit the user wants anyway gets where nothing better can be made: the colours
    around carried into ``target``, with their grain."""
    hole = cv2.bitwise_or(target, cv2.bitwise_and(busy, cv2.dilate(target, np.ones((5, 5), np.uint8))))
    fine = from_edges(img, hole > 0)
    ring = (cv2.dilate(target, np.ones((int(line_h) | 1, int(line_h) | 1), np.uint8)) > 0) & (busy == 0) & (target == 0)
    grain = (img.astype(np.float32) - cv2.GaussianBlur(img, (0, 0), 2).astype(np.float32))[ring]
    std = grain.std(axis=0) if len(grain) >= MIN_SAMPLES else np.zeros(3, np.float32)
    out, at = img.copy(), target > 0
    noise = np.random.default_rng(seed).normal(0, 1, (int(at.sum()), 3)) * np.minimum(std, COMPLEX_STD)
    out[at] = np.clip(fine[at] + noise, 0, 255).astype(np.uint8)
    return out


def _repair(img: np.ndarray, target: np.ndarray, samples: np.ndarray, busy: np.ndarray, line_h: float, seed: int,
            ink: np.ndarray) -> np.ndarray:
    try:
        return _repaired(img, target, samples, busy, line_h, seed, ink)
    except ComplexBackground:
        if not ground.forced():
            raise
    # "edit anyway": pieces of the ground where it has a structure, its colours where it is smooth
    around = (cv2.dilate(target, np.ones((2 * int(line_h) | 1,) * 2, np.uint8)) > 0) & (busy == 0)
    detail = img.astype(np.float32) - cv2.GaussianBlur(img, (0, 0), max(1.5, line_h / 10)).astype(np.float32)
    if around.sum() >= MIN_SAMPLES and float(detail[around].std()) > PATTERN_MIN:
        try:
            return patch_fill(img, target, busy, line_h, seed, anyway=True)
        except ComplexBackground:
            pass
    return _smooth_fill(img, target, busy, line_h, seed)


def _repaired(img: np.ndarray, target: np.ndarray, samples: np.ndarray, busy: np.ndarray, line_h: float, seed: int,
              ink: np.ndarray) -> np.ndarray:
    try:
        bg = fit_background(img, samples)
    except ComplexBackground:
        return textured_fill(img, target, busy, line_h, seed, ink)
    if _patterned(img, samples, bg):
        # a plane plus grain would leave a flat hole in a woven or printed pattern
        try:
            return textured_fill(img, target, busy, line_h, seed, ink)
        except ComplexBackground:
            if ground.checked() and ground.flat_patch_shows(img, samples, bg.coef, bg.std, line_h):
                raise ComplexBackground(ground.FLAT_PATCH) from None
    return fill(img, target, bg, seed)


def _wider_samples(img: np.ndarray, near: np.ndarray, ring: np.ndarray, busy: np.ndarray,
                   line_h: float) -> np.ndarray:
    """More background, from farther off, for small text in a tight table cell:
    its rules and letters leave a few dozen clean pixels beside it, which is
    no reason to call white paper textured. Only where the paper is plain and
    of the colour found beside the text; else ``near`` as it was."""
    free = cv2.bitwise_not(busy)
    # what there is beside the text; right at the strokes when even that is too little
    beside = img[near > 0] if int((near > 0).sum()) >= 12 else img[ring > 0]
    if not len(beside):
        return near
    gray = beside.astype(np.float32).mean(axis=1)
    light = float(np.median(img[free > 0].mean(axis=1))) >= float(np.median(gray)) if (free > 0).any() else True
    # the paper is the end of the scale the ink is not at
    paper = np.median(beside[gray >= np.percentile(gray, 70)] if light else beside[gray <= np.percentile(gray, 30)], axis=0)
    for lines in (1, 2, 4):
        n = int(line_h * 2 * lines) | 1
        wide = cv2.bitwise_and(cv2.dilate(ring, np.ones((n, n), np.uint8)), free)
        if int((wide > 0).sum()) < 2 * MIN_SAMPLES:
            continue
        same = np.abs(img.astype(np.float32) - paper).max(axis=2) <= COMPLEX_STD
        if float(same[wide > 0].mean()) < 0.9:
            return near
        return cv2.bitwise_or(near, np.where(same, wide, 0).astype(np.uint8))
    return near


def textured_fill(img: np.ndarray, target: np.ndarray, busy: np.ndarray, line_h: float, seed: int,
                  ink: np.ndarray | None = None) -> np.ndarray:
    """A clone stamp first (whole patches keep the texture exactly); where no
    patch fits, PatchMatch."""
    try:
        return clone_fill(img, target, busy, line_h)
    except ComplexBackground:
        if ink is not None:
            busy = cv2.bitwise_and(busy, cv2.bitwise_not(_paper_specks(ink, target, line_h, busy)))
        return patch_fill(img, target, busy, line_h, seed)


def _paper_specks(ink: np.ndarray, target: np.ndarray, line_h: float, busy: np.ndarray) -> np.ndarray:
    """The busy area of small dark specks above or below the text line: dark
    spots of the paper's own texture that the ink threshold caught. As
    PatchMatch sources they keep the fill as dark and blotchy as the paper
    (left out, only the paper's light parts would be copied)."""
    ys = np.nonzero(target.any(axis=1))[0]
    if not len(ys):
        return np.zeros_like(busy)
    top, bottom = int(ys.min()), int(ys.max())
    n, lab, stats, _ = cv2.connectedComponentsWithStats((ink > 0).astype(np.uint8), connectivity=8)
    small = (0.25 * line_h) ** 2
    specks = np.zeros(ink.shape, np.uint8)
    for k in range(1, n):
        x, y, w, h, a = stats[k]
        if a < small and (y + h < top or y > bottom):
            specks[lab == k] = 255
    if not specks.any():
        return specks
    grow = cv2.dilate(specks, np.ones((9, 9), np.uint8))
    # only where no other ink is near
    others = cv2.dilate(cv2.bitwise_and(ink, cv2.bitwise_not(specks)), np.ones((9, 9), np.uint8))
    return cv2.bitwise_and(cv2.bitwise_and(grow, busy), cv2.bitwise_not(others))


PM_THICK = 0.2  # hole depth (distance to its edge, in line heights) beyond any pen stroke and halo
PM_MAX_THICK_AREA = 0.05  # area that deep, in square line heights: stroke junctions only
DARK_GROUND = "the background has dark areas that cannot be told apart from the text"
PM_MAX_COST = 1.25  # RMS patch difference over the background's own patch-to-patch difference
PM_MAX_STAT_DIFF = 0.4  # filled vs surrounding texture: relative difference of structure
PATCH_SEARCH_RADII = (2, 4)  # retry a missing-source search once, farther from dense text
CLONE_MAX_OFFSET_LINES = 6


def patch_fill(img: np.ndarray, target: np.ndarray, busy: np.ndarray, line_h: float, seed: int,
               anyway: bool = False) -> np.ndarray:
    """Content-aware fill (PatchMatch) of ``target`` from the clean background
    within a few line heights. Raises ComplexBackground when the result does
    not continue the texture: patches inside the hole differ from their
    sources more than clean background patches differ from each other, or the
    filled area is flatter or busier than its surroundings; ``anyway``: only when there is
    nothing to take."""
    ys, xs = np.nonzero(target)
    if not len(xs):
        return img.copy()
    H, W = img.shape[:2]
    depth_full = cv2.distanceTransform((target > 0).astype(np.uint8), cv2.DIST_L2, 3)
    thick = float((depth_full > PM_THICK * line_h).sum()) / (line_h * line_h)
    if thick > PM_MAX_THICK_AREA and not anyway:
        # pen strokes (plus the halo) are thin; a thick "ink" blob is the
        # background's own dark structure, which a fill would wipe out
        raise ComplexBackground(DARK_GROUND)

    # Dense forms can leave no 9x9 patch centres in the closest two line
    # heights, even when clean paper is just beyond the neighbouring text.
    # Search farther only when the close window has too few sources; quality
    # failures below still refuse rather than borrowing a mismatched patch.
    for radius in PATCH_SEARCH_RADII:
        m = int(round(radius * line_h)) + 2 * patchmatch.PATCH_R
        y0, y1 = max(0, int(ys.min()) - m), min(H, int(ys.max()) + 1 + m)
        x0, x1 = max(0, int(xs.min()) - m), min(W, int(xs.max()) + 1 + m)
        win = img[y0:y1, x0:x1]
        hole = target[y0:y1, x0:x1] > 0
        avoid = (busy[y0:y1, x0:x1] > 0) & ~hole
        try:
            filled, rms = patchmatch.fill(win, hole, avoid, seed)
            break
        except patchmatch.NoSource as e:
            if radius == PATCH_SEARCH_RADII[-1]:
                raise ComplexBackground(str(e)) from None
    ref = _patch_spread(win, ~(hole | avoid), seed)
    if rms > PM_MAX_COST * ref and not anyway:
        raise ComplexBackground("the background is textured and cannot be continued across the text")
    if not _same_structure(filled, hole, avoid, line_h) and not anyway:
        raise ComplexBackground("the background is textured and cannot be continued across the text")
    out = img.copy()
    out[y0:y1, x0:x1] = filled
    return out


def _patch_spread(img: np.ndarray, clean: np.ndarray, seed: int) -> float:
    """Typical RMS difference between a clean patch and its nearest clean
    neighbour patch a little way off: how alike the background is with
    itself, the yardstick for a fill's patch differences."""
    r = patchmatch.PATCH_R
    k = np.ones((2 * r + 1, 2 * r + 1), np.uint8)
    ok = cv2.erode(clean.astype(np.uint8), k, borderValue=0) > 0
    pts = np.argwhere(ok)
    if len(pts) < 20:
        return 1.0
    rng = np.random.default_rng(seed ^ 0x5EED)
    pts = pts[rng.choice(len(pts), min(300, len(pts)), replace=False)]
    f = img.astype(np.float32)
    best = np.full(len(pts), np.inf, np.float32)
    cands = np.argwhere(ok)
    # best of a few hundred random clean partners, at least a patch width away
    for _ in range(200):
        q = cands[rng.integers(0, len(cands), len(pts))]
        far = np.abs(q - pts).max(1) > 2 * r
        d = np.zeros(len(pts), np.float32)
        for dy, dx in patchmatch.OFFS:
            e = f[pts[:, 0] + dy, pts[:, 1] + dx] - f[q[:, 0] + dy, q[:, 1] + dx]
            d += (e * e).sum(-1)
        d /= len(patchmatch.OFFS)
        best = np.where(far, np.minimum(best, d), best)
    best = best[np.isfinite(best)]
    return float(np.sqrt(np.median(best))) if len(best) else 1.0


def _same_structure(img: np.ndarray, hole: np.ndarray, avoid: np.ndarray, line_h: float) -> bool:
    """The filled area has about the surroundings' texture: the spread of the
    image after removing its smooth trend, inside vs around the hole."""
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32) if img.ndim == 3 else img.astype(np.float32)
    trend = cv2.GaussianBlur(gray, (0, 0), max(2.0, line_h / 3))
    detail = gray - trend
    ring = cv2.dilate(hole.astype(np.uint8), np.ones((int(line_h) | 1, int(line_h) | 1), np.uint8)) > 0
    ring &= ~hole & ~avoid
    if hole.sum() < 30 or ring.sum() < 30:
        return True
    a, b = float(detail[hole].std()), float(detail[ring].std())
    return abs(a - b) <= PM_MAX_STAT_DIFF * max(b, 1.0)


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
        interrupt.check()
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
        offsets = [(dx, 0) for dx in range(-CLONE_MAX_OFFSET_LINES * lh,
                                           CLONE_MAX_OFFSET_LINES * lh + 1,
                                           max(1, lh // 4)) if abs(dx) >= w + pad]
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
