"""Inverse rendering: find the parameters that reproduce a text line in an image
(architecture plan section 7).

Measured directly: text and background colour, polarity, rotation (line
through the characters' ink bottoms), blur (steepest edge), position (each
trial rendering is aligned to the image by cross-correlation, sub-pixel).

Optimised, stage 1: font size, horizontal scale, character spacing. A coarse
one-dimension-at-a-time pass, then Nelder-Mead in 3-D (written here; the plan
avoids SciPy's ~40 MB). Objective: symmetric distance-transform residual
between the image's ink mask and the rendering's, in units of the font size.

Stage 2: the weight, choosing among the faces of the same family.
Kerning comes from the font's own tables via HarfBuzz; per-pair tuning is not
done yet.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

import cv2
import numpy as np

from .text_renderer import FaceRef, Rendered, RenderParams, render

DESCENDERS = set("gjpqyQ,;()[]{}|/_")


@dataclass
class Measured:
    ink: np.ndarray  # uint8 mask of the text (255 = ink)
    text_color: tuple[int, int, int]
    bg_color: tuple[int, int, int]
    rotation_deg: float
    blur_sigma: float
    ink_height: float  # median character ink height in pixels


@dataclass
class InverseResult:
    params: RenderParams
    residual: float  # mean distance between ink masks, in font-size units (0 = identical)
    origin: tuple[float, float]  # baseline start in the input image (pixels)
    measured: Measured
    evaluations: int


def _is_punct(c: str) -> bool:
    import unicodedata

    return unicodedata.category(c).startswith("P")


def _own_line(ink: np.ndarray, chars: list[tuple[str, tuple[float, float, float, float]]]) -> np.ndarray:
    """Only the ink of this line: pieces that lie mostly outside the rows of its
    character boxes belong to the lines above and below. With tight line spacing
    the crop around a line holds their ink bottoms and tops, which made the line
    look twice as tall (a 16 px line was fitted at 33 px, grey and blurred)."""
    boxes = [b for c, b in chars if not c.isspace()]
    if not boxes:
        return ink
    top, bottom = min(b[1] for b in boxes), max(b[3] for b in boxes)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    keep = np.zeros(n, bool)
    for i in range(1, n):
        y, h = stats[i, cv2.CC_STAT_TOP], stats[i, cv2.CC_STAT_HEIGHT]
        inside = min(y + h, bottom) - max(y, top)
        keep[i] = inside >= 0.5 * h
    if not keep.any():
        return ink
    return np.where(keep[labels], ink, 0).astype(np.uint8)


def light_text(img: np.ndarray) -> bool:
    """Whether the text in a line's crop is lighter than what is around it (a
    white or coloured logo on a dark band), judged as ``measure`` judges it:
    the text is the smaller of the two classes Otsu splits the crop into."""
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
    if gray.size == 0:
        return False
    _, ink = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    if (ink > 0).mean() > 0.5:
        ink = 255 - ink
    fg = ink > 0
    if not fg.any() or fg.all():
        return False
    return float(gray[fg].mean()) > float(gray[~fg].mean())


def measure(img: np.ndarray, chars: list[tuple[str, tuple[float, float, float, float]]]) -> Measured:
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
    _, ink = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    # polarity: text covers less area than background
    if (ink > 0).mean() > 0.5:
        ink = 255 - ink
    # table rules and underlines are not text: leave them out of the ink the fit compares
    from .inpaint import rules

    box_h = [b[3] - b[1] for c, b in chars if not c.isspace()]
    ink = cv2.bitwise_and(ink, cv2.bitwise_not(rules(ink, float(np.median(box_h)) if box_h else 20.0)))
    ink = _own_line(ink, chars)
    bgr = img if img.ndim == 3 else cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    # text colour: the most saturated ink (blur lightens stroke edges and thin strokes)
    fg = ink > 0
    gvals = gray[fg].astype(np.float32)
    dark_is_ink = gray[fg].mean() < gray[~fg].mean() if (~fg).any() else True
    cut = np.percentile(gvals, 30 if dark_is_ink else 70)
    deep = fg & ((gray <= cut) if dark_is_ink else (gray >= cut))
    text_color = tuple(int(v) for v in np.median(bgr[deep if deep.any() else fg], axis=0))
    far = cv2.dilate(ink, np.ones((7, 7), np.uint8)) == 0
    bg_color = tuple(int(v) for v in np.median(bgr[far], axis=0)) if far.any() else (255, 255, 255)
    # rotation: line through the ink bottoms of characters that sit on the baseline.
    # Full-width punctuation sits anywhere in its cell (Taiwanese 、。： are
    # centred): not on the baseline. Marks are shorter than the text: not in the
    # height. Both only when the line has enough other characters.
    xs, ys, heights = [], [], []
    h, w = ink.shape
    letters = sum(1 for ch, _ in chars if not ch.isspace() and not _is_punct(ch)) >= 3
    for ch, (x0, y0, x1, y1) in chars:
        x0, x1 = max(0, int(x0)), min(w, int(math.ceil(x1)))
        if x1 <= x0 or ch.isspace() or (letters and _is_punct(ch) and _is_wide(ch)):
            continue
        col = ink[:, x0:x1]
        rows = np.nonzero(col.any(axis=1))[0]
        if len(rows) == 0:
            continue
        if not (letters and _is_punct(ch)):
            heights.append(rows[-1] - rows[0] + 1)
        if ch not in DESCENDERS and ch not in "$" and not ch.isspace():
            xs.append(((x0 + x1) / 2, _is_wide(ch)))
            ys.append(rows[-1])
    # Han characters and Latin letters bottom out on different lines: use the more frequent kind
    wide = sum(1 for _, wd in xs if wd)
    use_wide = wide * 2 >= len(xs)
    keep_idx = [i for i, (_, wd) in enumerate(xs) if wd == use_wide]
    xs = [xs[i][0] for i in keep_idx]
    ys = [ys[i] for i in keep_idx]
    rotation = 0.0
    if len(xs) >= 3:
        a, b = np.polyfit(xs, ys, 1)
        resid = np.abs(np.polyval([a, b], xs) - ys)
        keep = resid <= max(2.0, np.median(resid) * 3)
        if keep.sum() >= 3:
            a, b = np.polyfit(np.array(xs)[keep], np.array(ys)[keep], 1)
        rotation = -math.degrees(math.atan(a))  # image y grows down; positive = counter-clockwise
    # blur: a step edge blurred by sigma has a peak gradient of contrast / (sigma * sqrt(2 pi))
    g = gray.astype(np.float32)
    gx, gy = cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3) / 8, cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3) / 8
    mag = np.sqrt(gx * gx + gy * gy)
    contrast = abs(float(np.mean(text_color)) - float(np.mean(bg_color)))
    peak = float(np.percentile(mag[mag > 0], 97)) if (mag > 0).any() else 0.0
    sigma = contrast / (peak * math.sqrt(2 * math.pi)) if peak > 0 else 0.0
    sigma = math.sqrt(max(0.0, sigma * sigma - 0.45 ** 2))  # minus what anti-aliasing alone gives
    return Measured(ink, text_color, bg_color, round(rotation, 3), round(min(sigma, 3.0), 3),
                    float(np.median(heights)) if heights else float(h))


def _is_wide(c: str) -> bool:
    import unicodedata

    return unicodedata.east_asian_width(c) in ("W", "F")


def _extent_per_em(face: FaceRef, text: str) -> float:
    """Vertical ink extent of the whole line per em (same measure as the image side)."""
    r = render(text, RenderParams(face, 100))
    rows = np.nonzero((r.coverage > 0.5).any(axis=1))[0]
    return (rows[-1] - rows[0] + 1) / 100 if len(rows) else 0.9


def _line_extent(ink: np.ndarray, rotation_deg: float = 0.0) -> float:
    """Ink extent across the line. A tilted line is measured across its own
    baseline: straight up and down, a 2-degree tilt over 500 px adds 17 px
    (phase 10 dataset: initial sizes were 30 % too large on tilted lines)."""
    if abs(rotation_deg) > 0.1:
        h, w = ink.shape
        pad = int(w * abs(np.sin(np.radians(rotation_deg)))) + 2
        big = cv2.copyMakeBorder(ink, pad, pad, 0, 0, cv2.BORDER_CONSTANT, value=0)
        m = cv2.getRotationMatrix2D((w / 2, h / 2 + pad), -rotation_deg, 1.0)
        ink = cv2.warpAffine(big, m, (w, h + 2 * pad), flags=cv2.INTER_NEAREST)
    rows = np.nonzero((ink > 0).sum(axis=1) > 0)[0]
    return float(rows[-1] - rows[0] + 1) if len(rows) else float(ink.shape[0])


def _width_ratio(ink: np.ndarray, text: str, face: FaceRef, size: float, rotation_deg: float) -> float | None:
    """Measured ink width of the line / rendered ink width at ``size`` (no
    stretching, no tracking); None when either is empty."""
    cols = np.nonzero((ink > 0).any(axis=0))[0]
    r = render(text, RenderParams(face, size))
    rc = np.nonzero((r.coverage > 0.5).any(axis=0))[0]
    if not len(cols) or not len(rc):
        return None
    measured = (cols[-1] - cols[0] + 1) / max(1e-6, np.cos(np.radians(rotation_deg)))
    return float(measured / (rc[-1] - rc[0] + 1))


class _Objective:
    def __init__(self, text: str, m: Measured, base: RenderParams):
        self.text, self.m, self.base = text, m, base
        self.edge_img = cv2.morphologyEx(m.ink, cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8))
        self.dt_img = cv2.distanceTransform(255 - self.edge_img, cv2.DIST_L2, 3)
        self.ink_f = (m.ink > 0).astype(np.float32)
        self.evals = 0
        self.cache: dict[tuple, tuple[float, tuple[float, float]]] = {}
        self._big = None
        self._big_pad = (0, 0)
        self._last: tuple[int, int] | None = None

    def __call__(self, size: float, h_scale: float, tracking: float) -> tuple[float, tuple[float, float]]:
        key = (round(size, 3), round(h_scale, 4), round(tracking, 3))
        if key in self.cache:
            return self.cache[key]
        self.evals += 1
        p = self.base.with_(size_px=size, h_scale=h_scale, tracking_px=tracking)
        r = render(self.text, p)
        out = self._residual(r, size)
        self.cache[key] = out
        return out

    def _residual(self, r: Rendered, size: float) -> tuple[float, tuple[float, float]]:
        mask = (r.coverage > 0.5).astype(np.float32)
        H, W = self.ink_f.shape
        h, w = mask.shape
        # pad the image so the rendering can slide over it, then align by correlation
        py, px = h + 4, w + 4
        if self._big is None or self._big_pad[0] < py or self._big_pad[1] < px:
            # padding grows with the rendering; keep one padded copy per size class
            self._big_pad = (py + 16, px + 64)
            self._big = cv2.copyMakeBorder(self.ink_f, *(self._big_pad[0],) * 2, *(self._big_pad[1],) * 2,
                                           cv2.BORDER_CONSTANT, value=0)
        bpy, bpx = self._big_pad
        big = self._big
        # After the first trial the placement is known within a few pixels: search
        # only around it (correlating over the whole image was most of the cost).
        if self._last is not None:
            lx, ly = self._last
            rad = max(8, int(0.3 * h))
            cx0 = max(0, lx + bpx - rad)
            cy0 = max(0, ly + bpy - rad)
            cx1 = min(big.shape[1], lx + bpx + w + rad)
            cy1 = min(big.shape[0], ly + bpy + h + rad)
            window = big[cy0:cy1, cx0:cx1]
        else:
            cx0 = cy0 = 0
            window = big
        if window.shape[0] < h or window.shape[1] < w:
            cx0 = cy0 = 0
            window = big
        if self._last is not None and min(h, w) >= 16:
            # coarse to fine: find the peak at half resolution, then refine it at
            # full resolution in a small neighbourhood (≈ 15× fewer operations)
            half = cv2.matchTemplate(cv2.resize(window, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA),
                                     cv2.resize(mask, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA),
                                     cv2.TM_CCORR_NORMED)
            _, _, _, (hx, hy) = cv2.minMaxLoc(half)
            r_ = 3
            sx0, sy0 = max(0, 2 * hx - r_), max(0, 2 * hy - r_)
            sx1 = min(window.shape[1], 2 * hx + r_ + w)
            sy1 = min(window.shape[0], 2 * hy + r_ + h)
            window = window[sy0:sy1, sx0:sx1]
            cx0, cy0 = cx0 + sx0, cy0 + sy0
        res = cv2.matchTemplate(window, mask, cv2.TM_CCORR_NORMED)
        _, _, _, (bx, by) = cv2.minMaxLoc(res)
        # sub-pixel: quadratic fit around the peak (plan section 7)
        fx, fy = float(bx), float(by)
        if 0 < bx < res.shape[1] - 1:
            l, c, rr = res[by, bx - 1], res[by, bx], res[by, bx + 1]
            d = l - 2 * c + rr
            fx += 0.5 * (l - rr) / d if d else 0.0
        if 0 < by < res.shape[0] - 1:
            u, c, dn = res[by - 1, bx], res[by, bx], res[by + 1, bx]
            d = u - 2 * c + dn
            fy += 0.5 * (u - dn) / d if d else 0.0
        bx, by = bx + cx0, by + cy0
        fx, fy = fx + cx0, fy + cy0
        px, py = bpx, bpy
        ox, oy = bx - px, by - py  # top-left of the rendering in image coordinates (integer)
        self._last = (ox, oy)
        placed = np.zeros((H, W), np.uint8)
        x0, y0 = max(0, ox), max(0, oy)
        x1, y1 = min(W, ox + w), min(H, oy + h)
        if x1 > x0 and y1 > y0:
            placed[y0:y1, x0:x1] = (mask[y0 - oy:y1 - oy, x0 - ox:x1 - ox] > 0) * 255
        if not placed.any():
            return 1e3, (0.0, 0.0)
        edge_r = cv2.morphologyEx(placed, cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8))
        dt_r = cv2.distanceTransform(255 - edge_r, cv2.DIST_L2, 3)
        a = float(self.dt_img[edge_r > 0].mean())
        b = float(dt_r[self.edge_img > 0].mean())
        inter = float(np.logical_and(placed > 0, self.m.ink > 0).sum())
        union = float(np.logical_or(placed > 0, self.m.ink > 0).sum())
        iou = inter / union if union else 0.0
        origin = (fx - px + r.origin[0], fy - py + r.origin[1])
        # edge distance (smooth, tolerant to small offsets) + overlap (sees size mismatches)
        return (a + b) / 2 / max(size, 1.0) + 0.5 * (1 - iou), origin


def _nelder_mead(f, x0: np.ndarray, step: np.ndarray, iters: int = 40, tol: float = 1e-4) -> tuple[np.ndarray, float]:
    n = len(x0)
    pts = [x0] + [x0 + np.eye(n)[i] * step[i] for i in range(n)]
    vals = [f(p) for p in pts]
    for _ in range(iters):
        order = np.argsort(vals)
        pts, vals = [pts[i] for i in order], [vals[i] for i in order]
        if abs(vals[-1] - vals[0]) < tol:
            break
        c = np.mean(pts[:-1], axis=0)
        xr = c + (c - pts[-1])
        fr = f(xr)
        if fr < vals[0]:
            xe = c + 2 * (c - pts[-1])
            fe = f(xe)
            pts[-1], vals[-1] = (xe, fe) if fe < fr else (xr, fr)
        elif fr < vals[-2]:
            pts[-1], vals[-1] = xr, fr
        else:
            xc = c + 0.5 * (pts[-1] - c)
            fc = f(xc)
            if fc < vals[-1]:
                pts[-1], vals[-1] = xc, fc
            else:  # shrink towards the best point
                pts = [pts[0]] + [pts[0] + 0.5 * (p - pts[0]) for p in pts[1:]]
                vals = [vals[0]] + [f(p) for p in pts[1:]]
    i = int(np.argmin(vals))
    return pts[i], vals[i]


def fit(img: np.ndarray, text: str, chars: list[tuple[str, tuple[float, float, float, float]]],
        face: FaceRef, measured: Measured | None = None) -> InverseResult:
    """Stage 1 for one face."""
    m = measured or measure(img, chars)
    base = RenderParams(face, 10.0, rotation_deg=m.rotation_deg, blur_sigma=m.blur_sigma,
                        color=m.text_color)
    size0 = _line_extent(m.ink, m.rotation_deg) / _extent_per_em(face, text)
    obj = _Objective(text, m, base)

    def f(x) -> float:
        size, hs, tr = x
        if not (0.5 * size0 < size < 2 * size0 and 0.7 < hs < 1.3 and -0.3 * size0 < tr < 0.5 * size0):
            return 1e3
        return obj(size, hs, tr)[0]

    # Starts: the height-based size, and the same with the line's width matched
    # (as a wider face or as a larger size). The objective is sharp (a 1 px
    # tracking error moves the line's end by a character's stroke), so a start
    # near the right width matters more than a wide grid (phase 10 dataset).
    ratio = _width_ratio(m.ink, text, face, size0, m.rotation_deg)
    starts = [np.array([size0, 1.0, 0.0])]
    if ratio and 0.8 < ratio < 1.25:
        starts += [np.array([size0, ratio, 0.0]), np.array([size0 * ratio, 1.0, 0.0])]
    best = min(starts, key=f)
    # coarse: one dimension at a time, around the best start
    for dim, rel in ((0, (0.96, 0.98, 1.0, 1.02, 1.04)), (1, (0.96, 0.98, 1.0, 1.02, 1.04)),
                     (2, None), (0, (0.99, 1.0, 1.01))):
        cands = []
        values = ([best[2] + size0 * d for d in (-0.03, -0.015, 0.0, 0.015, 0.03)] if rel is None
                  else [best[dim] * k for k in rel])
        for v in values:
            x = best.copy()
            x[dim] = v
            cands.append((f(x), x))
        best = min(cands, key=lambda c: c[0])[1]
    x, _ = _nelder_mead(f, best, np.array([size0 * 0.02, 0.02, size0 * 0.01]))
    resid, origin = obj(*x)
    params = base.with_(size_px=float(x[0]), h_scale=float(x[1]), tracking_px=float(x[2]))
    params = _fit_blur(img, text, params, origin, m)
    params = _fit_color(img, text, params, origin, m)
    return InverseResult(params, round(resid, 5), origin, m, obj.evals)


def _fit_color(img: np.ndarray, text: str, p: RenderParams, origin, m: Measured) -> RenderParams:
    """Least-squares text colour given the fitted coverage: pixel = bg + a * (color - bg).
    Blur keeps thin strokes from ever reaching the full colour, so the darkest
    pixels alone underestimate it."""
    from .text_renderer import composite

    if img.ndim != 3:
        return p
    white = RenderParams(p.face, p.size_px, p.h_scale, p.tracking_px, p.rotation_deg, p.skew_deg,
                         (255, 255, 255), 1.0, p.blur_sigma, p.variations)
    a = composite(np.zeros_like(img), render(text, white), white, origin)[:, :, 0].astype(np.float32) / 255
    sel = a > 0.05
    if sel.sum() < 20:
        return p
    bg = np.array(m.bg_color, np.float32)
    pix = img.astype(np.float32)[sel] - bg
    aa = a[sel][:, None]
    c = bg + (aa * pix).sum(0) / (aa * aa).sum()
    return p.with_(color=tuple(int(round(v)) for v in np.clip(c, 0, 255)))


def _fit_blur(img: np.ndarray, text: str, p: RenderParams, origin, m: Measured) -> RenderParams:
    """Blur is chosen by comparing the grayscale reproduction with the image."""
    from .text_renderer import composite

    gray = (cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img).astype(np.float32)
    bg = np.full(img.shape if img.ndim == 3 else img.shape + (3,), m.bg_color, np.uint8)
    roi = cv2.dilate(m.ink, np.ones((5, 5), np.uint8)) > 0
    best = (1e18, p)
    for sigma in (0.0, 0.35, 0.7, 1.0, 1.4, 1.9, 2.5):
        q = p.with_(blur_sigma=sigma)
        rep = cv2.cvtColor(composite(bg, render(text, q), q, origin), cv2.COLOR_BGR2GRAY).astype(np.float32)
        err = float(((rep - gray)[roi] ** 2).mean())
        if err < best[0]:
            best = (err, q)
    return best[1]


def fit_family(img, text, chars, faces: list[FaceRef], measured: Measured | None = None) -> InverseResult:
    """Stage 2: the best weight among faces of one family (stage 1 on the first,
    then each other weight starts from those parameters)."""
    m = measured or measure(img, chars)
    first = fit(img, text, chars, faces[0], m)
    best = first
    for face in faces[1:]:
        obj = _Objective(text, m, first.params.with_(face=face))
        p = first.params
        for k in (0.98, 1.0, 1.02):
            r, origin = obj(p.size_px * k, p.h_scale, p.tracking_px)
            if r < best.residual:
                best = InverseResult(p.with_(face=face, size_px=p.size_px * k), round(r, 5), origin, m,
                                     best.evaluations + obj.evals)
    return best


def appearance_error(img: np.ndarray, text: str, r: InverseResult) -> float:
    """How far the fitted rendering is from the image in grayscale: mean squared
    difference around the ink, relative to the text/background contrast. The
    fit's own objective compares thresholded ink masks, where the thin strokes
    of a Ming (Sung) face fade out of a blurred scan and a sans face can fit the
    mask better; the grayscale comparison, after colour and blur are fitted,
    still sees them."""
    from .text_renderer import composite

    gray = (cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img).astype(np.float32)
    m = r.measured
    bg = np.full(img.shape if img.ndim == 3 else img.shape + (3,), m.bg_color, np.uint8)
    rep = cv2.cvtColor(composite(bg, render(text, r.params), r.params, r.origin), cv2.COLOR_BGR2GRAY)
    rep = rep.astype(np.float32)
    bg_g = float(np.mean(m.bg_color))
    ink = (m.ink > 0) | (np.abs(rep - bg_g) > 8)
    roi = cv2.dilate(ink.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    if not roi.any():
        return 1.0
    contrast = max(16.0, abs(bg_g - float(np.mean(r.params.color))))
    return round(float((((rep - gray) / contrast)[roi] ** 2).mean()), 5)


@dataclass
class Ranked:
    face_id: int
    result: InverseResult
    appearance: float = 0.0  # appearance_error of the fitted rendering (ranking key)


def rerank(img, text, chars, candidates, index, top: int = 3, cancelled=None,
           weights: bool = True, level: bool = False) -> list[Ranked]:
    """Plan section 6, level 4: inverse-render the best matches (each with its
    family's other weights) and order them by how closely the fitted rendering
    reproduces the image in grayscale (``appearance_error``). ``weights``
    False: only the given faces, not their family's other weights. ``level``: the
    line is known not to be tilted."""
    m = measure(img, chars)
    if level:
        m = replace(m, rotation_deg=0.0)
    out = []
    for face in candidates[:top]:
        if cancelled and cancelled():
            raise InterruptedError
        family = [f for f in index.faces() if f.family == face.family and f.italic == face.italic
                  and f.id != face.id and abs(f.weight - face.weight) <= 300] if weights else []
        faces = [FaceRef(face.path, face.index)] + [FaceRef(f.path, f.index) for f in family[:4]]
        r = fit_family(img, text, chars, faces, m)
        chosen = next((f for f in [face, *family] if (f.path, f.index) == (r.params.face.path, r.params.face.index)),
                      face)
        out.append(Ranked(chosen.id, r, appearance_error(img, text, r)))
    out.sort(key=lambda x: x.appearance)
    return out
