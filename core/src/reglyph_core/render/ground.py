"""What lies under the text to change, and whether it was really rebuilt (ADR 0024, step 1).

An edit in a picture is answered "ok" only when the old text is gone and the ground behind it
looks as it did. Edits recorded before these checks replay without them (``scope``), so a project
keeps its look.
"""

from __future__ import annotations

import math
import threading
from contextlib import contextmanager

import cv2
import numpy as np

_local = threading.local()


@contextmanager
def scope(checked: bool | None = None, zoom: int = 1, forced: bool | None = None):
    """Edits made in it are checked (None: as they were); per thread, as ``interrupt.scope``.
    ``zoom``: small print is edited enlarged that many times. ``forced``: the user wants the edit
    however it looks ("edit anyway"): the ground is repaired as well as it can be, not refused.
    It never lets text on a security pattern through (LOCKED: see ``render.locked``)."""
    prev = (getattr(_local, "checked", False), getattr(_local, "zoom", 1), getattr(_local, "careful", False),
            getattr(_local, "forced", False))
    _local.checked, _local.zoom = prev[0] if checked is None else checked, zoom
    _local.forced = prev[3] if forced is None else forced
    try:
        yield
    finally:
        _local.checked, _local.zoom, _local.careful, _local.forced = prev


MAX_PLANE_SHOWS = 1.4  # of ``plane_shows``: a flat patch that can be seen in the ground
MAX_PLANE_SHOWS_SMALL = 1.75  # under small print, where the patch is a pixel or two wide
MAX_REMAINS = 0.03  # of ``remains``
STANDS_OUT = (20.0, 1.5)  # gray levels, and times what the ground varies by itself
MIN_PATTERN = 0.02  # of ``fine_pattern``
PATTERN = "the background has a fine, regular pattern that may be security printing"
REMAINS = "the old text cannot be removed cleanly here (it may have an outline or a shadow)"
FLAT_PATCH = "the background is textured and a flat patch would show"


def checked() -> bool:
    return getattr(_local, "checked", False)


def forced() -> bool:
    return getattr(_local, "forced", False)


def is_picture(crop: np.ndarray, text: np.ndarray, paper: np.ndarray) -> bool:
    """Whether the ground beside the text (``text``: where that is) is a picture rather than paper:
    less than half of it has about the colour ``paper``. What is left of the text there is then
    looked at more closely, up to the end of the ``scope``."""
    beside = crop[~text].astype(np.float32)
    if len(beside) < 60 or float((np.linalg.norm(beside - paper, axis=1) < 45).mean()) >= 0.5:
        return False
    _local.careful = True
    return True


def flat_patch_shows(*about) -> bool:
    small = getattr(_local, "zoom", 1) > 1
    return plane_shows(*about) > (MAX_PLANE_SHOWS_SMALL if small else MAX_PLANE_SHOWS)


def plane_shows(img: np.ndarray, samples: np.ndarray, coef: np.ndarray, std: np.ndarray, line_h: float) -> float:
    """How much a plane with grain would show in this ground: tried where the ground is known,
    in the clean pixels (``samples``). Up to about 1 it does not."""
    k = getattr(_local, "zoom", 1)
    if k > 1:  # judged at the size it is seen at: enlarged grain is blotchy
        img, samples = img[k // 2::k, k // 2::k], samples[k // 2::k, k // 2::k]
        coef, line_h = np.stack([coef[:, 0] + (coef[:, 1] + coef[:, 2]) * (k // 2), coef[:, 1] * k, coef[:, 2] * k], 1), line_h / k
    at = samples > 0
    w = at.astype(np.float32)
    s = max(1.5, 0.06 * line_h)
    H, W = at.shape
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    plane = (coef[:, 0] + xx[..., None] * coef[:, 1] + yy[..., None] * coef[:, 2]).astype(np.float32)
    rest = (img.astype(np.float32) - plane) * w[..., None]

    def smooth(a: np.ndarray, sigma: float) -> np.ndarray:
        m = np.maximum(cv2.GaussianBlur(w, (0, 0), sigma), 1e-3)
        return cv2.GaussianBlur(a, (0, 0), sigma) / (m[..., None] if a.ndim == 3 else m)

    inner = at & (cv2.GaussianBlur(w, (0, 0), s) > 0.6)
    if inner.sum() < 60:
        return 0.0
    near = smooth(rest, s)
    tone = float(np.sqrt((near[inner] ** 2).mean()))
    own = float((near - smooth(rest, 3 * s))[inner].std())
    have = float((rest - near)[inner].std())
    grain = np.random.default_rng(1).normal(0, 1, img.shape).astype(np.float32) * std * w[..., None]
    laid = float((grain - smooth(grain, s))[inner].std())
    return math.hypot(tone / (2.0 + 0.5 * own), abs(have - laid) / (1.5 + 0.25 * have))


def remains(out: np.ndarray, target: np.ndarray, zone: np.ndarray, busy: np.ndarray, halo: int, line_h: float) -> float:
    """What is still there of the old text once it is erased: the pixels of ``zone`` (where it
    stood, and just around) that stand out from the ground beside it, as a share of those erased
    (``target``). ``busy``: other print, not looked at with ``halo`` pixels around it: a line close
    below may reach in with the tips of its strokes."""
    s = max(2.0, 0.35 * line_h)
    around = (cv2.dilate(zone, np.ones((int(line_h) | 1, int(line_h) | 1), np.uint8)) > 0) & (zone == 0) & (busy == 0)
    look = (zone > 0) & (cv2.dilate(busy, np.ones((2 * halo + 1, 2 * halo + 1), np.uint8)) == 0)
    if around.sum() < 60 or not look.any():
        return 0.0
    f = cv2.GaussianBlur(out, (0, 0), 1.0).astype(np.float32)
    w = around.astype(np.float32)
    weight = cv2.GaussianBlur(w, (0, 0), s)
    ground = cv2.GaussianBlur(f * w[..., None], (0, 0), s) / np.maximum(weight, 1e-4)[..., None]
    far = weight < 0.01  # too far from any clean pixel: their mean
    ground[far] = f[around].mean(axis=0)
    off = np.abs(f - ground).max(axis=2)
    least = STANDS_OUT[0] * (0.4 if getattr(_local, "careful", False) else 1.0)
    limit = least + STANDS_OUT[1] * float(np.percentile(off[around], 95))
    return float((off[look] > limit).sum()) / max(1, int((target > 0).sum()))


# What tells security printing from a screen of dots, ruled or squared paper, hatching, bricks and
# wood: its fine lines bend, so their direction differs from place to place. The others run the same
# way everywhere.
SAME_WAY = 3.0  # degrees
SAME_SHARE = 0.9  # of the tiles
CROSSED = 0.75  # the weaker of two directions against the stronger, in one tile: dots, squares
FINE_STEP = 10.0  # pixels; straight lines or rows closer than this, in colour, may be a cheque's tint
FINE_COLOUR = 2.0
TILE = 64  # pixels
STEP = (3.5, 16)  # between the lines of a fine pattern


def _even(g: np.ndarray) -> bool:
    """Whether a pattern fills the tile: a line or a few characters beside blank paper do not."""
    n = TILE // 4
    parts = g.reshape(4, n, 4, n).transpose(0, 2, 1, 3).reshape(16, -1).std(axis=1)
    return bool((parts > 0.4 * g.std()).sum() >= 13)


def _repeats(g: np.ndarray, win: np.ndarray, own: np.ndarray, lag: np.ndarray) -> float:
    """How well a tile repeats itself at a short step (0–1): a dip and then a rise again, away from
    the middle; 0 for just a soft blob."""
    f = np.fft.rfft2((g - g.mean()) * win)
    ac = np.fft.fftshift(np.fft.irfft2(np.abs(f) ** 2, s=g.shape)) / own
    ac = (ac / max(float(ac[TILE // 2, TILE // 2]), 1e-6)).astype(np.float32)
    near = lag <= STEP[1]
    peak = (ac == cv2.dilate(ac, np.ones((5, 5), np.uint8))) & near & (lag >= STEP[0])
    if not peak.any() or float(ac[near].min()) >= -0.1:
        return 0.0
    return float(ac[peak].max())


_FY, _FX = np.meshgrid(np.fft.fftfreq(4 * TILE), np.fft.fftfreq(4 * TILE), indexing="ij")
_FR = np.hypot(_FX, _FY)
_FA = np.degrees(np.arctan2(_FY, _FX))


def _apart(a, b):
    """The angle between two directions (degrees, 0-90)."""
    return np.abs((a - b + 90.0) % 180.0 - 90.0)


def _runs(g: np.ndarray, win: np.ndarray) -> tuple[float, float, float]:
    """Which way the pattern of a tile repeats (degrees), at which step (pixels), and how strong the
    strongest other direction is against that one."""
    power = np.abs(np.fft.fft2((g - g.mean()) * win, s=_FR.shape)) ** 2
    power[(_FR < 1 / 24) | (_FR > 1 / 3)] = 0
    k = int(np.argmax(power))
    top, way = float(power.flat[k]), float(_FA.flat[k])
    if top <= 0:
        return 0.0, 0.0, 0.0
    along = _apart(_FA, way)
    # thin lines are as strong in their overtones: the step is that of the lowest strong one
    step = 1 / float(_FR[(along < SAME_WAY) & (power > 0.5 * top)].min())
    return way, step, float(power[along > 25].max()) / top


def _ordinary(tiles: list[np.ndarray], win: np.ndarray, colour: float) -> bool:
    """Whether a regular pattern is ordinary print rather than security printing: it runs the same
    way all over. Fine straight lines or rows in colour are not let through: cheques have those too."""
    runs = np.array([_runs(g, win) for g in tiles])
    way, step, second = runs.T
    crossed = float(np.median(second)) >= CROSSED
    if crossed:  # two directions as strong as each other: either may come out on top
        way = way % 90.0
        gap = np.abs((way[:, None] - way[None] + 45.0) % 90.0 - 45.0)
    else:
        gap = _apart(way[:, None], way[None])
    if float((gap <= SAME_WAY).mean(axis=1).max()) < SAME_SHARE:
        return False
    return crossed or colour < FINE_COLOUR or float(np.median(step)) >= FINE_STEP


def fine_pattern(pixels: np.ndarray, quad) -> float:
    """Share of the ground around a line that is a fine, regular pattern, as security printing is
    (certificates, cheques, tickets): lines a few pixels apart, coloured or strong, that bend. A
    woven paper is regular too, but pale and of one colour; for others see ``_ordinary``. Tiles
    with print in them tell nothing and are left out. Lines of pale or coloured text that are not
    told as print repeat a little too: tiles that do so only fairly well count when there are many.
    0 when there is too little ground to tell."""
    q = np.array(quad, np.float32)
    lh = float(max(np.linalg.norm(q[0] - q[3]), np.linalg.norm(q[1] - q[2])))
    H, W = pixels.shape[:2]
    pad = int(max(1.5 * lh, 1.5 * TILE))
    x0, x1 = int(max(0, q[:, 0].min() - pad)), int(min(W, q[:, 0].max() + pad))
    y0, y1 = int(max(0, q[:, 1].min() - pad)), int(min(H, q[:, 1].max() + pad))
    crop = pixels[y0:y1, x0:x1]
    if min(crop.shape[:2]) < TILE:
        return 0.0
    lum = crop.astype(np.float32).mean(axis=2)
    line = np.zeros(lum.shape, np.uint8)
    cv2.fillPoly(line, [np.round(q - (x0, y0)).astype(np.int32)], 1)
    paper = float(np.median(lum))
    inside = np.abs(lum[line > 0] - paper)
    if not len(inside):
        return 0.0
    print_ = np.abs(lum - paper) > 0.6 * max(150.0, float(np.percentile(inside, 97)))
    # ... and what has the colour of the text: red on dark blue is about as light as its ground
    off = crop.astype(np.float32) - np.median(crop.reshape(-1, 3), axis=0).astype(np.float32)
    mine = off[line > 0]
    far = np.linalg.norm(mine, axis=1) / math.sqrt(3)
    text = mine[far >= np.percentile(far, 97)].mean(axis=0)
    text /= max(1.0, float(np.linalg.norm(text)))
    print_ |= np.abs(off @ text) / math.sqrt(3) > 0.6 * max(150.0, float(np.percentile(far, 97)))
    detail = crop.astype(np.float32) - cv2.GaussianBlur(crop, (0, 0), 8).astype(np.float32)
    grey = detail.mean(axis=2)
    tint = detail - grey[..., None]
    win = np.outer(np.hanning(TILE), np.hanning(TILE)).astype(np.float32)
    own = np.maximum(np.fft.fftshift(np.fft.irfft2(np.abs(np.fft.rfft2(win)) ** 2, s=(TILE, TILE))), 1e-3)
    lag = np.hypot(*np.meshgrid(np.arange(-TILE // 2, TILE // 2), np.arange(-TILE // 2, TILE // 2)))
    sure = fair = total = 0
    regular, colours = [], []
    for y in range(0, lum.shape[0] - TILE + 1, TILE // 2):
        for x in range(0, lum.shape[1] - TILE + 1, TILE // 2):
            t = (slice(y, y + TILE), slice(x, x + TILE))
            if print_[t].mean() > 0.02:
                continue
            total += 1
            g = grey[t]
            strong, colour = float(g.std()), float(tint[t].std())
            printed = strong >= 14.0 or colour >= 3.0 or colour >= max(2.2, 0.25 * strong)
            if strong >= 3.0 and printed and _even(g):
                again = _repeats(g, win, own, lag)
                fair += again > 0.45
                if again > 0.45:
                    regular.append(g)
                    colours.append(colour)
                sure += again > (0.65 if strong >= 14.0 else 0.68)
    if total < 4 or not regular or _ordinary(regular, win, float(np.median(colours))):
        return 0.0
    if fair >= 6 and fair > 0.2 * total:
        return fair / total
    return sure / total if sure >= 3 else 0.0  # (one or two may be chance)


def patterned(pixels: np.ndarray, quad) -> bool:
    """Whether the ground there is security printing. LOCKED: text on it is refused with no way
    round, also not ``force``; why: ``render.locked``."""
    return fine_pattern(pixels, quad) > MIN_PATTERN
