"""Take the coloured ink off a part of a scan and leave the black print under it.

A stamp, a signature in blue or a coloured mark over black print are two inks on one
sheet. Ink lets light through: what a pixel darkens by (its optical density, the
logarithm of the paper's brightness over its own) is the sum of what each ink darkens
it by. Black print darkens the three channels alike, a coloured ink darkens some of
them more. So each pixel is split into an amount of the coloured ink and an amount of
black, the coloured part is dropped, and the page shows the black part on its paper.

What this cannot do: two inks of one colour (a black stamp on black print, or anything
on a scan without colour) are one density and cannot be told apart; the caller is told
so (``NoColour``) and nothing changes.

Only pixels the coloured ink reaches change. What was taken off can go back where it was
(the edit is turned off, or ``put_back`` when the print under it changed meanwhile), but
it is never kept as a cut-out that could be pasted elsewhere, and a seal does not go back
over changed text (ADR 0026; LOCKED, see ``render.locked``).
"""

from __future__ import annotations

import cv2
import numpy as np

from .inpaint import from_edges

NO_COLOUR = "there is no coloured ink in the part: ink of one colour cannot be told from the text under it"
MOSTLY_COLOUR = "the part is mostly coloured: it is a picture, not ink over print"

MIN_TINT = 0.12  # density one channel has over another: coloured ink (scanner and JPEG noise is about 0.05)
TRACE = 0.05  # ... and what touches it with this much is its thin or pale end
MIN_SHARE = 0.10  # ... of the pixel's own density: black print has a cast of its own
MIN_GAP = 0.06  # of the light, one channel over another: coloured. Near black a few gray levels are a large
# density, so black print looks coloured by density alone (on scans it is at 0.05 at most, inks at 0.07 or more)
NO_GAP = 0.03  # ... and this little is no colour at all
MIN_PIXELS = 40
MIN_PART = 0.0005  # of the part: fewer coloured pixels than this are specks of the scan, not a mark
SPECK = 8  # pixels: less black than this in a coloured stroke is the ink's own dense spot, not print
DOT = 3  # ... unless it is black in earnest: a full stop on a coarse scan
MAX_SHARE = 0.6  # of the part covered in colour: more is a picture or a coloured ground
MINOR = 0.08  # of all the colour in the part: another ink, not a fringe
HUE_GAP = 25  # degrees (of 180) between two inks
REACH = 3  # pixels a stroke's soft edge and a JPEG's colour go beyond it
DENSE = 0.7  # of the light the print takes: black in earnest. Every piece of print has some of it
PRINT = 0.5  # of the light the print takes: print, where no coloured ink is (a stamp's edges leave less)
UNDER = 0.4  # ... and under a coloured ink, where the scanner lets a thin stroke's black seem less
DARKER = 3.0  # ... or this many times what the ink itself seems to have, if that is more
WET = 0.05  # of the light: an ink that lets less than this through somewhere is so thick that its own
# dense spots look black (a wet stamp). Under it print is
UNDER_WET = 0.6  # ... this dark at least, and every piece of it
BLACK_WET = 0.93  # ... has some this black, and
PIECE_WET = 12  # ... this many pixels
FAINT = 0.12  # ... and what touches it is its soft edge down to this
BARE = 28  # gray levels from the sheet's own: still paper
BLACK = 0.85  # the light black print takes, where the part shows none by itself


class NoColour(Exception):
    pass


class MostlyColour(Exception):
    pass


def _paper(img: np.ndarray) -> np.ndarray:
    """The sheet without its ink, shading included (float BGR): the bare pixels around
    each place, near ones first, so that ink however dense does not colour it."""
    h, w = img.shape[:2]
    k = 4 if min(h, w) >= 80 else 1
    small = cv2.resize(img, (max(1, w // k), max(1, h // k)), interpolation=cv2.INTER_AREA).astype(np.float32)
    sheet = np.percentile(small.reshape(-1, 3), 85, axis=0)  # the sheet as a whole
    level, bare = np.broadcast_to(sheet, small.shape).astype(np.float32), None
    for wide in (0.25 * max(small.shape[:2]), 40 / k):  # once roughly, then by what is near
        off = small - level
        bare = ((np.abs(off).max(2) < BARE) & (off.max(2) - off.min(2) < BARE / 2)).astype(np.uint8)
        bare = cv2.erode(bare, np.ones((3, 3), np.uint8)).astype(np.float32)
        if bare.sum() < 20:
            break
        total = np.zeros_like(small)
        weight = np.zeros(small.shape[:2], np.float32)
        for sigma, share in ((max(2.0, wide), 1.0), (3 * max(2.0, wide), 1e-2)):  # farther ones only where none is near
            total += share * cv2.GaussianBlur(small * bare[..., None], (0, 0), sigma)
            weight += share * cv2.GaussianBlur(bare, (0, 0), sigma)
        known = weight > 1e-6
        level = np.where(known[..., None], total / np.maximum(weight, 1e-6)[..., None], level)
    return np.maximum(cv2.resize(level.astype(np.float32), (w, h), interpolation=cv2.INTER_LINEAR), 8.0)


def _inks(density: np.ndarray, sure: np.ndarray) -> tuple[list[np.ndarray], np.ndarray]:
    """The coloured inks of the part (unit density vectors, purest pixels) and which of
    them each pixel in ``sure`` has (-1 elsewhere)."""
    vec = density[sure]
    # the hue of an ink is that of the light it lets through
    light = np.exp(-vec / np.maximum(vec.max(1, keepdims=True), 1e-3) * 1.2)
    hue = cv2.cvtColor((light[None] * 255).astype(np.uint8), cv2.COLOR_BGR2HSV)[0, :, 0].astype(np.float32)
    tint = vec.max(1) - vec.min(1)
    left, of, inks = np.ones(len(vec), bool), np.full(len(vec), -1), []
    while left.sum() >= MIN_PIXELS and len(inks) < 4:
        hist = np.bincount(hue[left].astype(int), weights=tint[left], minlength=180)
        near = np.convolve(np.concatenate([hist[-6:], hist, hist[:6]]), np.ones(13), "valid")
        peak = int(np.argmax(near))
        away = np.abs(hue - peak)
        mine = left & (np.minimum(away, 180 - away) <= HUE_GAP)
        if mine.sum() < MIN_PIXELS or (inks and tint[mine].sum() < MINOR * tint.sum()):
            break  # (the fringe a scanner or a JPEG leaves on black is not another ink)
        pure = tint[mine] / vec[mine].max(1)
        best = pure >= np.percentile(pure, 60)  # least mixed with black
        ink = np.median(vec[mine][best] / np.linalg.norm(vec[mine][best], axis=1, keepdims=True), axis=0)
        inks.append((ink / max(np.linalg.norm(ink), 1e-6)).astype(np.float32))
        of[mine] = len(inks) - 1
        left &= ~mine
    which = np.full(sure.shape, -1)
    which[sure] = of
    return inks, which


def lift(img: np.ndarray, box, seed: int = 0, force: bool = False) -> tuple[np.ndarray, tuple[int, int, int, int]]:
    """``img`` (BGR) without the coloured ink inside ``box`` (x0, y0, x1, y1), and the box
    of what changed. Raises ``NoColour`` when the part has none that can be taken off, and
    ``MostlyColour`` when it looks like a picture (not with ``force``)."""
    H, W = img.shape[:2]
    x0, y0, x1, y1 = (int(v) for v in box)
    x0, y0, x1, y1 = max(0, x0), max(0, y0), min(W, x1), min(H, y1)
    if x1 - x0 < 2 or y1 - y0 < 2:
        raise ValueError("the part to erase is empty")
    if img.ndim != 3:
        raise NoColour(NO_COLOUR)
    m = 24 + min(200, max(x1 - x0, y1 - y0) // 4)  # paper around it, to know the sheet and the print by
    cx0, cy0, cx1, cy1 = max(0, x0 - m), max(0, y0 - m), min(W, x1 + m), min(H, y1 + m)
    crop = img[cy0:cy1, cx0:cx1]
    part = np.zeros(crop.shape[:2], bool)
    part[y0 - cy0:y1 - cy0, x0 - cx0:x1 - cx0] = True

    paper = _paper(crop)
    density = -np.log(np.clip((crop.astype(np.float32) + 1) / (paper + 1), 1 / 256, 1.0))
    # (a JPEG keeps colour at half the size: judged without its speckle)
    calm = cv2.GaussianBlur(density, (0, 0), 0.7)
    tint = calm.max(2) - calm.min(2)
    passes = np.exp(-density)
    light = cv2.GaussianBlur(passes, (0, 0), 0.7)
    gap = light.max(2) - light.min(2)
    coloured = part & (tint > np.maximum(MIN_TINT, MIN_SHARE * calm.max(2))) & (gap > MIN_GAP)
    coloured = cv2.morphologyEx(coloured.astype(np.uint8), cv2.MORPH_OPEN, np.ones((2, 2), np.uint8)) > 0
    if coloured.sum() < max(MIN_PIXELS, MIN_PART * part.sum()):
        raise NoColour(NO_COLOUR)
    if coloured.sum() > MAX_SHARE * part.sum() and not force:
        raise MostlyColour(MOSTLY_COLOUR)
    inks, which = _inks(calm, coloured)
    if not inks:
        raise NoColour(NO_COLOUR)

    # every pixel the ink reaches belongs to the nearest coloured one's ink
    n, labels = cv2.connectedComponents((coloured | (part & (tint > TRACE) & (gap > NO_GAP))).astype(np.uint8), connectivity=8)
    held = np.zeros(n, bool)
    held[np.unique(labels[coloured])] = True
    held[0] = False
    reach = (cv2.dilate(held[labels].astype(np.uint8), np.ones((2 * REACH + 1,) * 2, np.uint8)) > 0) & part
    black = np.full(crop.shape[:2], np.inf, np.float32)  # density of black print, per channel
    wet = []
    near = [cv2.distanceTransform((which != i).astype(np.uint8), cv2.DIST_L2, 3) for i in range(len(inks))]
    nearest = np.min(near, axis=0)
    for i, ink in enumerate(inks):
        # read where this ink lets the light through, less the little it does stop there
        clear, dark = int(np.argmin(ink)), int(np.argmax(ink))
        amount = (density[..., dark] - density[..., clear]) / max(float(ink[dark] - ink[clear]), 0.05)
        most = float(np.percentile(amount[which == i], 90))
        wet.append(np.exp(-most * float(ink[dark])) < WET)
        left = density[..., clear] - np.clip(amount, 0, most) * ink[clear]
        # black print darkens every channel: where two inks cross, the lower reading holds
        here = near[i] <= np.maximum(nearest, REACH)
        black[here] = np.minimum(black, left)[here]
    black = np.maximum(black, 0)

    # how dark the print is here (a share of the light taken: densities have no end near
    # black), from ink without colour, away from the coloured one
    taken = 1 - np.exp(-black)
    other = 1 - np.exp(-density.min(2))
    plain = other[~reach & (tint < MIN_TINT) & (other > 0.4)]
    full = float(np.percentile(plain, 75)) if len(plain) >= MIN_PIXELS else BLACK
    # a stamp's soft edges leave a little grey: kept only where it touches real print.
    # Print under a coloured ink is black still, however thin; what an ink seems to have of
    # black by itself is seen where it stands on bare paper (a dense navy one: a lot)
    share = np.where(reach, taken, other) / full
    least, thick = np.full(share.shape, PRINT, np.float32), np.zeros(share.shape, bool)
    for i in range(len(inks)):
        by_itself = share[(which == i) & (share < PRINT)]
        seems = float(np.median(by_itself)) if len(by_itself) >= MIN_PIXELS else 0.0
        mine = reach & (near[i] <= np.maximum(nearest, REACH))
        thick |= mine & wet[i]
        least[mine & (gap > NO_GAP)] = UNDER_WET if wet[i] else np.clip(DARKER * seems, UNDER, DENSE)
    n, labels, stats, _ = cv2.connectedComponentsWithStats((share > least).astype(np.uint8), connectivity=8)
    size, peak = stats[:, cv2.CC_STAT_AREA], np.zeros(n)
    np.maximum.at(peak, labels.ravel(), share.ravel())
    clear, soaked = np.zeros(n, bool), np.zeros(n, bool)
    clear[labels[~reach]] = True  # it goes on outside the ink
    soaked[labels[thick]] = True
    alone = np.where(soaked, (peak > BLACK_WET) & (size >= PIECE_WET), (peak > DENSE) & (size >= DOT))
    held = (clear & (size >= SPECK)) | alone
    held[0] = False
    sure = held[labels].astype(np.uint8)
    beside = cv2.dilate(sure, np.ones((5, 5), np.uint8)) > 0
    black[~(beside & (taken > FAINT * full))] = 0

    # print the ink does not reach, only stands close to: black by itself, with the soft
    # edge that touches it. It stays as it is, pixel for pixel
    grey = passes.max(2) - passes.min(2) < NO_GAP
    n, labels, stats, _ = cv2.connectedComponentsWithStats((grey & (other > PRINT * full)).astype(np.uint8), connectivity=8)
    solid = stats[:, cv2.CC_STAT_AREA] >= SPECK
    solid[0] = False
    own = solid[labels]
    own |= grey & (other > FAINT * full) & (cv2.dilate(own.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0)
    reach &= ~own

    out = img.copy()
    bare = paper.copy()
    clean = ~reach & ~part | (part & ~reach & (density.max(2) < 0.08))
    if clean.sum() >= MIN_PIXELS:  # the sheet's own grain goes on where the ink stood
        left = crop.astype(np.float32) - paper
        left = left[clean]
        left = left[np.abs(left).max(1) < 25]
        if len(left):
            bare += left[np.random.default_rng(seed).integers(0, len(left), crop.shape[:2])]
    new = np.clip(bare * np.exp(-black)[..., None], 0, 255)
    view = out[cy0:cy1, cx0:cx1]
    view[reach] = new[reach].astype(np.uint8)
    ys, xs = np.nonzero(reach)
    if not len(xs):
        raise NoColour(NO_COLOUR)
    return out, (cx0 + int(xs.min()), cy0 + int(ys.min()), cx0 + int(xs.max()) + 1, cy0 + int(ys.max()) + 1)


def looks_like_seal(img: np.ndarray, box) -> bool:
    """Whether the coloured ink in the part is likely a seal: strong red or blue, as seal
    ink is, and not a pale mark or another colour. A guess for the user to put right."""
    from ..ocr import seals

    x0, y0, x1, y1 = (max(0, int(v)) for v in box)
    part = img[y0:y1, x0:x1]
    if part.ndim != 3 or not part.size:
        return False
    hsv = cv2.cvtColor(part, cv2.COLOR_BGR2HSV)
    coloured = (hsv[..., 1] >= seals.MIN_SAT // 2) & (hsv[..., 2] >= seals.MIN_VAL)
    ink = seals._hue_mask(hsv, seals.RED_HUES) | seals._hue_mask(hsv, seals.BLUE_HUES)
    return bool(coloured.sum() >= MIN_PIXELS and ink.sum() >= 0.5 * coloured.sum())


def put_back(now: np.ndarray, before: np.ndarray, without: np.ndarray) -> np.ndarray:
    """What was taken off (``before`` it, ``without`` it) back over the page as it is ``now``:
    as it was where nothing changed, and as ink over print where something did.

    Not for seals: LOCKED, see ``render.locked`` (``SEAL_BACK``)."""
    if now.shape != before.shape:
        return now
    out = now.copy()
    same = (now == without).all(axis=2)
    out[same] = before[same]
    moved = ~same & (before != without).any(axis=2)
    if not moved.any():
        return out
    ys, xs = np.nonzero(moved)
    m = 12
    area = np.s_[max(0, ys.min() - m):ys.max() + m + 1, max(0, xs.min() - m):xs.max() + m + 1]
    was, bare = before[area].astype(np.float32), without[area].astype(np.float32)
    through = np.clip((was + 1) / (bare + 1), 0, 1)  # the light the ink lets through
    # where print stood under it that cannot be seen: as beside it
    dark = (bare.max(2) < 0.6 * np.percentile(bare.max(2), 90)).astype(np.uint8)
    dark = cv2.dilate(dark, np.ones((3, 3), np.uint8))
    if dark.all():
        return out
    through = from_edges(through, dark > 0)
    new = np.clip(now[area].astype(np.float32) * through, 0, 255).astype(np.uint8)
    out[area][moved[area]] = new[moved[area]]
    return out
