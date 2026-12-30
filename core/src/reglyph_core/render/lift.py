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
PICTURE = "a piece of a picture is in the part: it would lose its colour or a corner"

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
BROAD = (0.008, 0.05)  # of the page's and of the part's shorter side: wider than the strokes of print and of
# stamps (the part's counts up to three times the page's: a small slip scanned finely)
GREY = 0.15  # of the light: what a stamp taken off a place this wide does not leave there ...
GREY_LEFT = 0.003  # ... on more of the part than this
FILLED = 2  # times that width: not a stroke of a thick stamp either
TINTED = 25  # gray levels, one channel over another: a coloured place
TINTED_SHARE = 0.12  # of the part, in wide coloured places: a filled seal or a picture, which
UNEVEN = (35, 20)  # ... is this much lighter and darker, or of this many hues (CIE Lab, 10th to 90th percentile)
# A JPEG keeps colour at half the size, so what it says of a stroke and of the ink around it runs together
# over a few pixels. Light and dark are kept finely: in a thick ink they tell the print (``_by_light``)
LIGHT = np.array([0.114, 0.587, 0.299], np.float32)  # of B, G and R
COARSE = 0.88  # of what light and dark lose at half the size: colour that loses no more has been there
FINE_PRINT = 0.35  # of the print under such an ink: strokes less than three pixels wide
THICK = 0.7  # of the light: an ink that lets no more than this through, all colours together
CORE = 0.7  # of the ink's usual density: ink all over the pixel
AROUND = 10  # pixels: an ink is as light and dark as it is this near (a stamp is never even)
UNDER_THICK = 0.45  # of the light that comes through the ink: print takes it, a pressed spot does not ...
SURE_THICK = 0.6  # ... and every piece of it has some of this
AT_EDGE = 0.5  # ... and with this it goes on across the edge of the ink
BLACK = 0.85  # the light black print takes, where the part shows none by itself

LOOK = "the upper layer is off; fine print stood under thick ink: compare it with the original"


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


def _coarse_colour(part: np.ndarray) -> bool:
    """Whether the picture has its colour at half the size, as most JPEGs do: made so once more it
    loses less than its light and dark do."""
    img = part.astype(np.float32)
    light = img @ LIGHT

    def lost(plane: np.ndarray) -> float:
        change = np.abs(np.diff(plane, axis=0)).sum() + np.abs(np.diff(plane, axis=1)).sum()
        least = np.inf
        for a in (0, 1):  # (where the picture's pairs of pixels begin is not known here)
            for b in (0, 1):
                v = plane[a:, b:]
                v = v[:v.shape[0] // 2 * 2, :v.shape[1] // 2 * 2]
                if not v.size:
                    return 1.0
                half = cv2.resize(v, (v.shape[1] // 2, v.shape[0] // 2), interpolation=cv2.INTER_AREA)
                for how in (cv2.INTER_LINEAR, cv2.INTER_NEAREST):
                    least = min(least, float(np.abs(v - cv2.resize(half, v.shape[::-1], interpolation=how)).mean()))
        return least * v.size / max(float(change), 1e-6)

    return lost(img[..., 2] - light) + lost(img[..., 0] - light) < 2 * COARSE * lost(light)


def _by_light(crop: np.ndarray, paper: np.ndarray, cores: list[np.ndarray], heres: list[np.ndarray]
              ) -> tuple[np.ndarray, np.ndarray]:
    """What the print takes of the light that comes through the thick inks, and where that holds:
    where the ink covers all of the paper (``cores``, one of each ink), and around it."""
    light = ((crop.astype(np.float32) + 1) @ LIGHT) / ((paper + 1) @ LIGHT)
    taken, solid = np.zeros(light.shape, np.float32), np.zeros(light.shape, bool)
    for core, here in zip(cores, heres):
        if core.sum() < MIN_PIXELS:
            continue
        through = float(np.median(light[core]))
        through = float(np.median(light[core & (light > 0.75 * through)]))  # (without the print)
        if through > THICK:
            continue
        w = (core & (light > 0.8 * through) & (light < 1.4 * through)).astype(np.float32)
        near = (cv2.GaussianBlur(w * light, (0, 0), AROUND) + 0.02 * through) / (cv2.GaussianBlur(w, (0, 0), AROUND) + 0.02)
        taken = np.where(here, np.maximum(taken, 1 - light / near), taken)
        solid |= cv2.dilate(core.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    return np.where(solid, np.clip(taken, 0, 0.98), 0), solid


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
    wet, cores, heres = [], [], []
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
        cores.append((which == i) & (amount > CORE * most))
        heres.append(here)
    black = np.maximum(black, 0)
    fine = np.zeros(black.shape, np.float32)
    if _coarse_colour(img[y0:y1, x0:x1]):
        fine, solid = _by_light(crop, paper, cores, heres)
        solid &= part
        print_ = np.where(solid, fine > AT_EDGE, black > np.log(2)).astype(np.uint8)
        # beside the print both count: there the ink may only cover a part of the pixel
        solid &= ~((cv2.dilate(print_, np.ones((5, 5), np.uint8)) > 0) & (fine < AT_EDGE))
        black = np.maximum(np.where(solid, 0, black), -np.log(1 - fine))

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
    n, labels, stats, _ = cv2.connectedComponentsWithStats(
        ((share > least) | (fine > UNDER_THICK * full)).astype(np.uint8), connectivity=8)
    size, peak = stats[:, cv2.CC_STAT_AREA], np.zeros(n)
    np.maximum.at(peak, labels.ravel(), share.ravel())
    clear, soaked = np.zeros(n, bool), np.zeros(n, bool)
    clear[labels[~reach]] = True  # it goes on outside the ink
    soaked[labels[thick]] = True
    alone = np.where(soaked, (peak > BLACK_WET) & (size >= PIECE_WET), (peak > DENSE) & (size >= DOT))
    lit = np.zeros(n)
    np.maximum.at(lit, labels.ravel(), fine.ravel())
    held = ((clear | (lit > SURE_THICK * full)) & (size >= SPECK)) | alone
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


def print_in_doubt(img: np.ndarray, out: np.ndarray, box) -> bool:
    """Whether fine print stood under a thick ink in a picture that keeps its colour coarsely:
    a stroke can be lost there, or broken where the ink ends. ``out`` is what ``lift`` made."""
    x0, y0, x1, y1 = (int(v) for v in box)
    was, now = (v[max(0, y0):y1, max(0, x0):x1].astype(np.float32) for v in (img, out))
    if not was.size or was.ndim != 3 or not _coarse_colour(was):
        return False
    gone = np.abs(now - was).max(2) > BARE
    paper = float(np.percentile(now @ LIGHT, 90))
    left = now @ LIGHT < 0.6 * paper
    bare = gone & (now @ LIGHT > 0.85 * paper)
    if bare.sum() < MIN_PIXELS or np.median((was @ LIGHT)[bare]) > 0.9 * THICK * paper:
        return False
    fine = left & ~(cv2.morphologyEx(left.astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8)) > 0)
    under = gone & left
    return bool(under.sum() >= MIN_PIXELS and (under & fine).sum() > FINE_PRINT * under.sum())


def over_picture(img: np.ndarray, out: np.ndarray, box) -> bool:
    """Whether the part ``lift`` changed (``img`` into ``out``) holds a piece of a picture: a
    wide place that stays grey without its colour, one the part's edge cuts through, or wide
    places of uneven colour. A stamp leaves paper and thin strokes, and a filled one is of one
    colour and wholly in the part. A guess: asked before the edit is made, never when it is
    replayed."""
    x0, y0, x1, y1 = (int(v) for v in box)
    a, b = img[max(0, y0):y1, max(0, x0):x1], out[max(0, y0):y1, max(0, x0):x1]
    if a.ndim != 3 or not a.size:
        return False
    k = max(7, round(min(img.shape[:2]) * BROAD[0]))
    k = max(k, min(3 * k, round(min(a.shape[:2]) * BROAD[1])))

    def wide(mask, k=k):
        return cv2.morphologyEx(mask.astype(np.uint8), cv2.MORPH_OPEN, np.ones((k, k), np.uint8)) > 0

    changed = np.abs(a.astype(np.int16) - b).max(2) > 0
    sheet = max(float(np.percentile(b.reshape(-1, 3), 90, axis=0).mean()), 1.0)
    if wide(changed & (b.mean(2) < (1 - GREY) * sheet)).mean() > GREY_LEFT:
        return True
    filled = wide(changed & (a.min(2) < (1 - GREY) * sheet), FILLED * k)
    if any(e.any() for e in (filled[0], filled[-1], filled[:, 0], filled[:, -1])):
        return True
    tinted = wide(changed & (a.max(2).astype(np.int16) - a.min(2) > TINTED), FILLED * k)
    if tinted.mean() <= TINTED_SHARE:
        return False
    lab = cv2.cvtColor(cv2.GaussianBlur(a, (0, 0), 1.5), cv2.COLOR_BGR2LAB)[tinted].astype(np.float32)
    span = np.percentile(lab, 90, axis=0) - np.percentile(lab, 10, axis=0)
    return bool(span[0] > UNEVEN[0] or np.hypot(span[1], span[2]) > UNEVEN[1])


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
