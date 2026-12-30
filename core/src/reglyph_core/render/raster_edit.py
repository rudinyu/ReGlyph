"""Replace one line of text in an image (phase 6, plan section 12 MVP).

1. Erase the old text (``inpaint``: plain or gradient background only).
2. Place the new text (``layout``) with the parameters that reproduce the old
   line (``inverse``).
3. Draw it: characters that already appear in the same line are copied from
   the image itself (plan section 6, level 0, the in-document glyph bank);
   the others are rendered with the fitted font by the shared renderer.

Only what changes is touched (``span``): characters the old and new text share
at the start and end, which stay where they are, keep their original pixels.
Changing one number in a line erases and redraws that number (and whatever
has to move), so the rest of the line is the scan itself, and an OCR misreading
elsewhere in the line is not written into the image. Edits recorded before
this (no ``span`` in the record) replay as whole-line replacements.

When characters are added or taken away (2,269.43 -> 12,269.43), what follows
them is moved as it is, pixels and all, by the line's own digit spacing
(``_relay``); digits the line already shows are copied into the new places and
the rest replaced slot by slot, as below. Only where the line's spacing cannot
be read from its ink is everything after the change redrawn in the fitted font.

When the new text has as many characters as the old (the usual number edit:
12,345 -> 45,678), each changed character is replaced in its own slot: the
old glyph's ink box (OCR box snapped to the gaps in the ink) is erased, its
neighbours are protected, and the new glyph is centred in that box on the
fitted baseline, scaled so its ink height and width follow the line's other
digits (or Han characters) rather than the fitted font's. Nothing else moves, so a substitute font's different
advance widths cannot shift or cut the characters around it.

New glyphs are blended the way ink sits on paper: the ink multiplies what is
underneath (``Ink.draw``), so the paper's tint and grain show through the
strokes, and the strokes get the image's own grain (measured beside the
line, seeded so a replayed edit is identical). Nothing to set: both come
from the image.

Text under a stamp or seal (saturated ink of another colour than the text,
over the characters to change) is not edited: changing it would mean
repainting the seal, and a seal stands for whoever approved what is under it.

Positions follow the tilted baseline: a character ``d`` pixels along the line
sits at ``origin + d * (cos a, -sin a)``.

Everything is computed in the image's own pixels. Given the same inputs the
result is identical (seeded grain), so replaying an edit reproduces it.
"""

from __future__ import annotations

import itertools
import math
import re
import unicodedata
import zlib
from contextvars import ContextVar
from dataclasses import dataclass, replace

import cv2
import numpy as np

from ..ocr.seals import seal_content
from . import ground, in_cell, inpaint, interrupt
from .layout import place
from .text_renderer import FaceRef, RenderParams, composite, render


@dataclass(frozen=True)
class LineGeometry:
    quad: tuple[tuple[float, float], ...]  # old line, image pixels (tl, tr, br, bl)
    chars: tuple[tuple[str, tuple[float, float, float, float], float], ...]  # char, box (px), confidence


@dataclass
class RasterOutcome:
    status: str  # ok | overflow | complex_background | stamp | missing_glyph | unread | security_pattern
    detail: str = ""
    overflow_px: float = 0.0
    in_cell: bool = False  # with an overflow: it is the side of its table cell the text would go over
    bbox: tuple[int, int, int, int] | None = None  # changed area, image pixels
    banked: int = 0  # characters copied from the image
    anchor: tuple[float, float] | None = None  # of a moved line: what it was resized from, in the original
    lines: dict[int, str] | None = None  # a paragraph reflowed: what its changed lines read now (0: the edited one)
    areas: list[list[float]] | None = None  # ... and where they are
    ends: tuple[float, float] | None = None  # how far the text's left and right end moved; None: not at all
    # a line with unread print (``unread.edit``): its stretches of read text, each (index of its
    # first character in the new text, old text, new text, characters, (left, right) of its columns)
    parts: list[tuple] | None = None


def params_to_dict(p: RenderParams) -> dict:
    return {"path": p.face.path, "index": p.face.index, "size_px": p.size_px, "h_scale": p.h_scale,
            "tracking_px": p.tracking_px, "rotation_deg": p.rotation_deg, "skew_deg": p.skew_deg,
            "color": list(p.color), "opacity": p.opacity, "blur_sigma": p.blur_sigma}


def params_from_dict(d: dict) -> RenderParams:
    return RenderParams(FaceRef(d["path"], d["index"]), d["size_px"], d["h_scale"], d["tracking_px"],
                        d["rotation_deg"], d["skew_deg"], tuple(d["color"]), d["opacity"], d["blur_sigma"])


FLAT_PAPER_SPREAD = 1.5  # gray levels: paper this even is a clean rendering, which has no grain


def _flat_paper(crop: np.ndarray, bg: np.ndarray) -> bool:
    """Paper without any noise (a screenshot, a digitally made page). What varies
    inside the strokes there is their soft edges, not grain. A coloured stamp or
    highlight is not noise; the spread is robust against the edges of the text."""
    if bg.sum() < 20:
        return False
    gray = _ink_gray(crop).astype(np.float32)
    v = (gray - cv2.GaussianBlur(gray, (0, 0), 1.5))[bg]
    return 1.4826 * float(np.median(np.abs(v - np.median(v)))) < FLAT_PAPER_SPREAD


class Ink:
    """Draws glyph coverage onto the image like ink on paper (multiply), with
    the image's grain. ``paper``: the background colour beside the line;
    ``grain``: the spread of fine noise there (gray levels). Not measured in
    the strokes: soft ones are all edge, which passes for coarse grain and
    leaves the new ones speckled."""

    def __init__(self, crop: np.ndarray, ink: np.ndarray, near: np.ndarray, seed: int, blur: float = 0.0):
        bg = (ink == 0) & (near > 0)
        self.paper = np.median(crop[bg], axis=0).astype(np.float32) if bg.sum() >= 20 else np.full(3, 255.0, np.float32)
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY).astype(np.float32)
        fine = gray - cv2.GaussianBlur(gray, (0, 0), 1.5)
        clear = bg & (cv2.dilate(ink, np.ones((7, 7), np.uint8)) == 0)  # nor in the soft edges around the strokes
        src = clear if clear.sum() >= 50 else bg
        self.grain = float(np.std(fine[src])) if src.sum() >= 20 and not _flat_paper(crop, bg) else 0.0
        self.blur = blur
        self.rng = np.random.default_rng(seed)

    def _noise(self, shape) -> np.ndarray:
        """Grain like the image's: blurred as much as the image, then scaled so its
        fine part has the measured spread."""
        n = self.rng.normal(0, 1, shape).astype(np.float32)
        if self.blur > 0.3:
            n = cv2.GaussianBlur(n, (0, 0), self.blur)
        f = n - cv2.GaussianBlur(n, (0, 0), 1.5)
        sd = float(f.std()) or 1.0
        return n * (self.grain / sd)

    def draw_alpha(self, out: np.ndarray, alpha: np.ndarray, x: int, y: int, color,
                   copied: bool = False) -> np.ndarray:
        """``copied``: the alpha was cut from the image and carries its own grain."""
        h, w = alpha.shape
        H, W = out.shape[:2]
        x0, y0, x1, y1 = max(0, x), max(0, y), min(W, x + w), min(H, y + h)
        if x1 <= x0 or y1 <= y0:
            return out
        a = alpha[y0 - y:y1 - y, x0 - x:x1 - x, None].astype(np.float32)
        reg = out[y0:y1, x0:x1].astype(np.float32)
        ratio = np.clip(np.array(color, np.float32) / np.maximum(self.paper, 1.0), 0, 1.5)
        res = reg * (1 - a * (1 - ratio))  # multiply: the paper under the ink stays
        ink = self.paper * ratio
        over = reg.mean(axis=2) < (float(np.mean(self.paper)) + float(ink.mean())) / 2
        if ink.mean() < np.mean(self.paper) and over.any():  # ink on ink (a coloured underline) gets no darker
            res[over] = np.maximum(res, np.minimum(reg, ink))[over]
        if self.grain > 0.5 and not copied:
            res += self._noise(res.shape[:2])[..., None] * a
        out[y0:y1, x0:x1] = np.clip(res, 0, 255).astype(np.uint8)
        return out

    def draw(self, out: np.ndarray, r, p: RenderParams, at: tuple[float, float]) -> np.ndarray:
        """A rendering with its baseline start at ``at`` (sub-pixel), like composite()."""
        fx, fy = at[0] - r.origin[0], at[1] - r.origin[1]
        ix, iy = int(np.floor(fx)), int(np.floor(fy))
        m = np.float32([[1, 0, fx - ix], [0, 1, fy - iy]])
        cov = cv2.warpAffine(r.coverage, m, (r.coverage.shape[1] + 1, r.coverage.shape[0] + 1)) * p.opacity
        return self.draw_alpha(out, cov, ix, iy, p.color)


STAMP_MIN_FRACTION = 0.03


def _paper(crop: np.ndarray, ink: np.ndarray, line_region: np.ndarray):
    bg = (ink == 0) & (cv2.dilate(line_region, np.ones((9, 9), np.uint8)) > 0)
    return np.median(crop[bg], axis=0) if bg.sum() >= 20 else np.full(3, 255.0)


def _cells(boxes, idx, band, shape) -> np.ndarray:
    m = np.zeros(shape[:2], np.uint8)
    for i in idx:
        b = boxes[i]
        m[band[0]:band[1], max(0, int(b[0])):max(0, int(np.ceil(b[2])))] = 255
    return m


def _line_ink_color(crop: np.ndarray, ink: np.ndarray, line_region: np.ndarray):
    """The text's own ink colour: the darkest third of the line's ink pixels."""
    sel = (ink > 0) & (line_region > 0)
    if sel.sum() < 20:
        return None
    px = crop[sel].astype(np.float32)
    lum = px.mean(axis=1)
    return np.median(px[lum <= np.percentile(lum, 33)], axis=0)


def _printed_tones(crop: np.ndarray, x0: int, y0: int) -> np.ndarray:
    """``crop`` (at ``x0``, ``y0`` of the picture) with no tone that is not in the
    page: enlarging small print goes past the ink at the edge of a stroke, and
    coloured or gray print measured there is darker than it is. For measuring
    colours only: the shape of the strokes is judged on the enlarged picture."""
    k = _enlarged.get()
    if k == 1:
        return crop
    at = np.zeros(crop.shape[:2], bool)  # the middles, which have the page's own pixels
    at[(k // 2 - y0) % k::k, (k // 2 - x0) % k::k] = True
    near = np.ones((3 * k, 3 * k), np.uint8)
    low = cv2.erode(np.where(at[..., None], crop, np.uint8(255)), near)
    high = cv2.dilate(np.where(at[..., None], crop, np.uint8(0)), near)
    return np.clip(crop, low, high)


def _stroke_color(crop: np.ndarray, gray: np.ndarray, ink: np.ndarray, line_region: np.ndarray,
                  line_h: float, bg_lum: float):
    """The colour at the core of the line's strokes (BGR): the median of the
    third of its stroke pixels farthest from the paper, rules left out."""
    rule = cv2.dilate(inpaint.rules(ink, line_h), np.ones((3, 3), np.uint8))
    strokes = (cv2.bitwise_and(ink, cv2.bitwise_not(rule)) > 0) & (line_region > 0)
    if strokes.sum() < 20:
        return None
    g = gray[strokes].astype(np.float32)
    dark = g <= np.percentile(g, 30) if bg_lum > g.mean() else g >= np.percentile(g, 70)
    return tuple(int(v) for v in np.median(crop[strokes][dark], axis=0))


def _under_stamp(crop: np.ndarray, region: np.ndarray, text_color, paper) -> bool:
    """Whether a stamp or seal covers the area to change: saturated pixels there
    that are not a mix of the paper and the text's ink (anti-aliased edges of
    coloured text are such a mix; a red seal over black or blue text is not)."""
    if text_color is None:
        return False
    sel = cv2.dilate(region, np.ones((5, 5), np.uint8)) > 0
    if not sel.any():
        return False
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    px = crop[sel].astype(np.float32)
    pa, tx = np.asarray(paper, np.float32), np.asarray(text_color, np.float32)
    d = tx - pa
    t = np.clip(((px - pa) @ d) / max(float(d @ d), 1.0), 0, 1)
    off_mix = np.linalg.norm(px - (pa + t[:, None] * d), axis=1) > 60
    n = int(((hsv[..., 1][sel] > 90) & off_mix).sum())
    if n < max(30, STAMP_MIN_FRACTION * int(sel.sum())):
        return False
    # a stamp is print on paper; where the ground has no one colour, that is a picture's own colours
    return not (ground.checked() and ground.is_picture(crop, sel, pa))


def _pen(origin: tuple[float, float], d: float, rotation_deg: float) -> tuple[float, float]:
    """Where the pen is ``d`` pixels along a baseline starting at ``origin``
    (the renderer rotates counter-clockwise around the baseline start)."""
    a = math.radians(rotation_deg)
    return origin[0] + d * math.cos(a), origin[1] - d * math.sin(a)


def _level(pixels: np.ndarray, geo: LineGeometry, p: RenderParams, origin: tuple[float, float]):
    """A line whose digits stand on one pixel row, fitted with a tilt under one
    pixel over its width, or with one that would have put them on different
    rows: take it as level (baseline kept at mid-line). Such a
    tilt is noise of the fit (the OCR quad of a level line can lean too), yet it
    rounds a glyph copied along the line up or down by a whole pixel."""
    q = np.array(geo.quad, np.float32)
    rise = math.sin(math.radians(p.rotation_deg)) * float(q[1][0] - q[0][0])
    tall = float(np.linalg.norm(q[0] - q[3]))
    if not 0 < abs(rise) < max(1.0, 0.25 * tall):
        return p, origin
    x0, y0 = (int(max(0, v)) for v in q.min(axis=0))
    x1, y1 = (int(math.ceil(v)) for v in q.max(axis=0))
    crop = pixels[y0:y1, x0:x1]
    if not crop.size:
        return p, origin
    ink = _ink(crop)
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY).astype(np.float32)
    dark = np.abs(float(np.median(gray[ink == 0])) - gray) / 255 if (ink == 0).any() else None
    bottoms, at = [], []
    for ch, box, _ in geo.chars:
        if ch.isdigit():
            cols = slice(max(0, int(box[0]) + 1 - x0), max(0, int(box[2]) - x0))
            rows = np.nonzero(ink[:, cols].any(axis=1))[0]
            if len(rows):
                bottoms.append(rows[-1])
                e = _extent(dark[:, cols]) if dark is not None else None
                if e is not None:
                    at.append(((box[0] + box[2]) / 2, (e[0] + e[1]) / 2))
    if len(bottoms) < 3 or np.ptp(bottoms) > 1:
        return p, origin
    if abs(rise) >= 1:
        # steep enough to matter: level only when the digits, read to a
        # fraction of a pixel, rise by less than a third of what it says
        pairs = [((v[1] - u[1]) / (v[0] - u[0])) for n, u in enumerate(at) for v in at[n + 1:] if v[0] - u[0] > tall]
        if len(at) < 4 or not pairs or abs(float(np.median(pairs))) > abs(math.tan(math.radians(p.rotation_deg))) / 3:
            return p, origin
    return p.with_(rotation_deg=0.0), (origin[0], origin[1] - rise / 2)


def _ink_params(crop: np.ndarray, rows: slice | None = None) -> tuple[float, bool]:
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    sample = gray[rows] if rows is not None else gray
    t, _ = cv2.threshold(sample, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    _, band = cv2.threshold(sample, t, 255, cv2.THRESH_BINARY_INV)
    return float(t), bool((band > 0).mean() > 0.5)


def _ink(crop: np.ndarray, rows: slice | None = None, threshold: float | None = None,
         invert: bool | None = None) -> np.ndarray:
    """Ink mask of the crop, with Otsu's threshold taken from ``rows`` (the
    line's own band): the extra background kept for texture patches must not
    move the threshold."""
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    if threshold is None or invert is None:
        threshold, invert = _ink_params(crop, rows)
    _, ink = cv2.threshold(gray, threshold, 255, cv2.THRESH_BINARY_INV)
    if invert:
        ink = 255 - ink
    return ink


def _erase_with_context(pixels: np.ndarray, crop: np.ndarray, region: np.ndarray, ink: np.ndarray,
                        line_h: float, seed: int, keep: np.ndarray | None, offset: tuple[int, int],
                        ink_threshold: float, ink_inverted: bool) -> np.ndarray:
    """Retry a no-source repair with farther page context, keeping its mask fixed."""
    try:
        return inpaint.erase(crop, region, ink, line_h, seed, keep=keep)
    except inpaint.ComplexBackground as error:
        if str(error) != "not enough clean background around the text to copy from":
            raise
        initial_error = error

    pad = 2 * inpaint.patchmatch.PATCH_R
    extra_x = int(math.ceil(max(0, inpaint.CLONE_MAX_OFFSET_LINES - 2) * line_h)) + pad
    extra_y = int(math.ceil(max(0, inpaint.PATCH_SEARCH_RADII[-1] - 2) * line_h)) + pad
    ox, oy = offset
    H, W = pixels.shape[:2]
    x0, y0 = max(0, ox - extra_x), max(0, oy - extra_y)
    x1 = min(W, ox + crop.shape[1] + extra_x)
    y1 = min(H, oy + crop.shape[0] + extra_y)
    if (x0, y0, x1, y1) == (ox, oy, ox + crop.shape[1], oy + crop.shape[0]):
        raise initial_error

    expanded = pixels[y0:y1, x0:x1].copy()
    dx, dy = ox - x0, oy - y0

    def embed(mask: np.ndarray | None) -> np.ndarray | None:
        if mask is None:
            return None
        out = np.zeros(expanded.shape[:2], np.uint8)
        out[dy:dy + mask.shape[0], dx:dx + mask.shape[1]] = mask
        return out

    expanded_ink = _ink(expanded, threshold=ink_threshold, invert=ink_inverted)
    expanded_region = embed(region)
    assert expanded_region is not None
    repaired = inpaint.erase(expanded, expanded_region, expanded_ink, line_h, seed, keep=embed(keep))
    return repaired[dy:dy + crop.shape[0], dx:dx + crop.shape[1]]


TINT_CHROMA = 50  # max - min channel: a coloured ground (stamp, highlight), not a paper's cast
TINT_MIN_SHARE = 0.02


def _ink_gray(bgr: np.ndarray) -> np.ndarray:
    """Gray levels to cut glyphs from. Black print over a coloured stamp or
    highlight is read from each pixel's brightest channel, where the colour
    reads as paper: copying it as ink would carry a gray patch along."""
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    top = bgr.max(axis=2)
    chroma = top.astype(np.int16) - bgr.min(axis=2)
    # the print's own darkness, from the very darkest pixels: in a roomy crop the
    # text is a few percent of it, and a wider sample would be mostly stamp
    darkest = float(np.percentile(gray, 0.5))
    tinted = (chroma > TINT_CHROMA) & (gray > darkest + 60)
    black = chroma[gray <= darkest + 30]
    if tinted.mean() < TINT_MIN_SHARE or np.median(black) >= TINT_CHROMA:  # no tint, or coloured print
        return gray
    return top


def _drop_outsiders(alpha: np.ndarray, expected: np.ndarray) -> None:
    """Clear from a glyph's cut the pieces lying mostly outside its rendering:
    the edge of the character beside it, which the margin of the cut reaches."""
    strong = alpha > 0.3
    n, lab = cv2.connectedComponents(strong.astype(np.uint8), connectivity=8)
    out = np.zeros(alpha.shape, np.uint8)
    for k in range(1, n):
        piece = lab == k
        if (piece & expected).sum() < 0.5 * piece.sum():
            out[piece] = 1
    if out.any():
        kernel = np.ones((5, 5), np.uint8)
        kept = cv2.dilate((strong & (out == 0)).astype(np.uint8), kernel)
        alpha[(cv2.dilate(out, kernel) > 0) & (kept == 0)] = 0
        alpha[out > 0] = 0


def _ligated(text: str) -> set[int]:
    """The letters that fonts often draw as one glyph (ff fi fl ffi ffl). Cut out by
    itself such an i keeps the bar of the f and reads as another f."""
    return {i for m in re.finditer("ff[il]|f[fil]", text) for i in range(*m.span())}


def _bank(crop, ink, geo: LineGeometry, old_text, p: RenderParams, origin, off, text_color, bg_lum):
    """Glyph images of this line's characters: char -> (alpha, dx, dy), with the
    offset from where the renderer puts the character's origin.

    Where each glyph is comes from the fitted rendering of the old line (the
    OCR boxes are only approximate): the source pixels are cut along the
    rendered glyph's outline, grown by a few pixels. A glyph whose source ink
    does not overlap its rendering well is not banked."""
    old = render(old_text, p)
    gray = _ink_gray(crop).astype(np.float32)
    span = bg_lum - float(np.mean(text_color))
    if abs(span) < 30:
        return {}
    conf = {j: c for j, (_, _, c) in enumerate(geo.chars)} if len(geo.chars) == len(old_text) else {}
    bank: dict[str, tuple[float, np.ndarray, float, float]] = {}
    grow = max(2, int(round(p.size_px * 0.06)))
    joined = _ligated(old_text)
    for j, ch in enumerate(old_text):
        if ch.isspace() or j in joined or conf.get(j, 1.0) < 0.9 or j >= len(old.char_x):
            continue
        g = render(ch, p)
        mask = (g.coverage > 0.15).astype(np.uint8) * 255
        if not mask.any():
            continue
        px, py = _pen(origin, old.char_x[j], p.rotation_deg)
        gx = px - g.origin[0]  # top-left of the glyph rendering in the crop
        gy = py - g.origin[1]
        ix, iy = int(round(gx)), int(round(gy))
        h, w = mask.shape
        x0, y0, x1, y1 = ix - grow, iy - grow, ix + w + grow, iy + h + grow
        if x0 < 0 or y0 < 0 or x1 > crop.shape[1] or y1 > crop.shape[0]:
            continue
        expected = np.zeros((y1 - y0, x1 - x0), np.uint8)
        expected[grow:grow + h, grow:grow + w] = mask
        allowed = cv2.dilate(expected, np.ones((2 * grow + 1, 2 * grow + 1), np.uint8))
        src_ink = cv2.bitwise_and(ink[y0:y1, x0:x1], allowed)
        inter = np.logical_and(src_ink > 0, expected > 0).sum()
        union = np.logical_or(src_ink > 0, expected > 0).sum()
        if union == 0 or inter / union < 0.5:
            continue  # the source glyph does not look like its rendering: do not copy it
        # above 1 where a stroke's core is darker than the line's ink colour (soft
        # print reaches its full ink only there): cut off, moved text looks faded
        alpha = np.clip((bg_lum - gray[y0:y1, x0:x1]) / span, 0, max(1.0, bg_lum / span)) * (allowed > 0)
        _drop_outsiders(alpha, expected > 0)
        dx = x0 - px
        dy = y0 - py
        score = conf.get(j, 1.0) + inter / union
        if ch not in bank or score > bank[ch][0]:
            bank[ch] = (score, alpha, dx, dy)
    return {c: (a, dx, dy) for c, (_, a, dx, dy) in bank.items()}


DONOR_MIN_CONF = 0.85
LINE_DONOR_MIN_CONF = 0.5  # the same line: the right typeface even when the reading is less certain
SEPARATOR_MIN_CONF = 0.9  # a comma or point read with less may be the other, unless its amount says which it is
AMOUNT = re.compile(r"(?<![0-9.,])[0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]+)?(?![0-9.,])")
DONOR_MIN_SCALE = 0.7  # a donor this much smaller than needed turns to a blur when enlarged: draw the font
PRINT_SIZE_TOL = 0.2  # two lines' digits (or Han) within 20% in ink height: the same size
PRINT_STROKE_TOL = {"digit": 0.12, "han": 0.17}  # ... and their strokes this close: the same weight
PRINT_STROKE_TOL_PX = 0.4  # ... or within this many pixels: small print's strokes are a pixel or two
PRINT_HAN_MIN = 5  # fewer different Han on a line do not tell its weight (dot-matrix runs dense ones together) ...
PRINT_FEW_HAN_TOL = 0.4  # ... strokes up to this far apart may still be the same
PRINT_LINE_TOL = 0.4  # no kind in common: line heights within 40% (OCR's box is lower around digits alone) ...
PRINT_ANY_STROKE_TOL = 0.2  # ... and the strokes of all their glyphs within 20%
CRISP_TONES = 0.05  # of a line's ink between paper and full ink: none in a program's own pixels, 0.2 and more in scans
SAME_SIZE = 0.04  # of the ink height (or a pixel): characters of one print, one size
PRINT_TINT_TOL = 40  # two lines' inks differ this much in colour (channel levels, their darkness aside): not one print ...
PRINT_TINT_SHARE = 0.4  # ... nor this share of the paler one's contrast: a pale stamp has little colour to differ by


def _sure_marks(text: str, confs) -> set[int]:
    """The commas and points of a line that are surely what they were read as,
    and so can be copied for it: read with certainty, or where an amount with
    thousands has them (2,269.43). In 2.269.43 the first may be a comma."""
    fits = {i for m in AMOUNT.finditer(text) for i in range(m.start(), m.end())}
    return {i for i, (c, conf) in enumerate(zip(text, confs)) if c in ".," and (i in fits or conf >= SEPARATOR_MIN_CONF)}


def _drop_neighbours(alpha: np.ndarray, strip: np.ndarray, window: tuple[int, int], paper: float, dark: float,
                     chars, k: int, lh: float) -> None:
    """Clear from ``alpha`` (a donor's window) the neighbours' ink that reaches
    into it. OCR boxes drift, so a window out to a neighbour's centre can take
    half of that glyph, and print set closer than the dot spacing leaves no gap
    wide enough to split it off. Only pieces crossing the window's edge are
    looked at (dots wholly inside it stay): one belongs to the nearest box
    centre; one joining this glyph to a neighbour is cut at its thinnest
    column between them."""
    c0, c1 = window
    w0, w1 = int(max(0, c0 - lh)), int(min(strip.shape[1], c1 + lh))
    gray = cv2.cvtColor(strip[:, w0:w1], cv2.COLOR_BGR2GRAY).astype(np.float32)
    mask = (paper - gray) / (paper - dark) > 0.3
    n, labels, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)
    centre = lambda j: (chars[j][1][0] + chars[j][1][2]) / 2 - w0  # noqa: E731
    own = centre(k)
    others = [centre(j) for j in (k - 1, k + 1) if 0 <= j < len(chars) and not chars[j][0].isspace()]
    drop = np.zeros(mask.shape, bool)
    for m in range(1, n):
        x, _, w, _, _ = stats[m]
        if not others or (x >= c0 - w0 and x + w <= c1 - w0):
            continue
        piece = labels == m
        joined = [c for c in others if x <= c < x + w] if x <= own < x + w else []
        if not joined:
            mid = x + w / 2
            if min(abs(mid - c) for c in others) < abs(mid - own):
                drop |= piece
            continue
        colsum = piece.sum(axis=0)
        for c in joined:
            lo, hi = sorted((c, own))
            a, b = int(max(0, lo + (hi - lo) / 4)), int(min(len(colsum), hi - (hi - lo) / 4 + 1))
            if b <= a:
                continue
            cut = a + int(np.argmin(colsum[a:b]))
            side = slice(0, cut + 1) if c < own else slice(cut, None)
            drop[:, side] |= piece[:, side]
    if not drop.any():
        return
    near = cv2.dilate(drop.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0  # with their soft edges
    alpha[(near & ~(mask & ~drop))[:, c0 - w0:c1 - w0]] = 0


def _ink_columns(pixels: np.ndarray, quad: np.ndarray, chars, lh: float) -> dict[int, tuple[float, float]] | None:
    """Each character's columns (image pixels) read from the line's ink, or
    None when its ink cannot be told apart. OCR boxes can sit half a character
    off, and a window placed by them cuts a glyph in half."""
    H, W = pixels.shape[:2]
    x0, x1 = int(max(0, quad[:, 0].min() - lh)), int(min(W, quad[:, 0].max() + lh))
    y0, y1 = int(max(0, quad[:, 1].min())), int(min(H, math.ceil(quad[:, 1].max())))
    if x1 - x0 < 4 or y1 - y0 < 4 or not chars:
        return None
    boxes = [(b[0] - x0, b[1] - y0, b[2] - x0, b[3] - y0) for _, b, _ in chars]
    seg = _token_boxes(_ink(pixels[y0:y1, x0:x1]), boxes, "".join(c for c, _, _ in chars),
                       list(range(len(chars))), (0, y1 - y0), lh)
    if seg is None:
        return None
    seg = {k: (a + x0, b + x0) for k, (a, b) in seg.items()}
    mids = [(b[0] + b[2]) / 2 for _, b, _ in chars]
    if len(mids) > 1:
        # stray ink beside the line (half a colon) counted as a character shifts
        # every column by one: each must stay near its box and no wider than a cell
        pitch = float(np.median(np.diff(mids)))
        if any(b - a > 1.6 * pitch or abs((a + b) / 2 - mids[k]) > 0.8 * pitch for k, (a, b) in seg.items()):
            return None
        # a Han character is no wider than its cell: else it has a part of the next one (户 the 钅 of 银)
        cells = [n - m for m, n, c, d in zip(mids, mids[1:], chars, chars[1:]) if _kind(c[0]) == _kind(d[0]) == "han"]
        if cells and any(b - a > 1.1 * float(np.median(cells)) for k, (a, b) in seg.items()
                         if _kind(chars[k][0]) == "han"):
            return None
    return seg


def _cell_window(seg: dict, k: int, lh: float, W: int) -> tuple[int, int]:
    """Columns out to the middle of the blank beside character ``k``."""
    a, b = seg[k]
    left = (seg[k - 1][1] + a) / 2 if k - 1 in seg else a - 0.1 * lh
    right = (b + seg[k + 1][0]) / 2 if k + 1 in seg else b + 0.1 * lh
    return int(max(0, math.floor(min(left, a)))), int(min(W, math.ceil(max(right, b))))


MOVE_PAPER_STD = 8.0  # for text moved along its line: only its strokes move, so JPEG noise around them may stay
COPY_PAPER_STD = 3.0  # gray levels: above this a copied cell would bring its own paper texture along


def _kind_region(shape, line_region: np.ndarray, boxes, text: str, kind: str,
                 band: tuple[int, int], line_h: float) -> np.ndarray:
    """A padded band around the old glyphs of one kind, clipped to the line."""
    if len(boxes) != len(text):
        return line_region > 0
    area = np.zeros(shape[:2], np.uint8)
    pad = max(1, int(round(0.35 * line_h)))
    for ch, box in zip(text, boxes):
        if _kind(ch) != kind:
            continue
        x0 = max(0, int(math.floor(box[0])) - pad)
        x1 = min(area.shape[1], int(math.ceil(box[2])) + pad)
        if x1 > x0:
            area[band[0]:band[1], x0:x1] = 255
    area = cv2.bitwise_and(area, line_region)
    return area > 0 if area.any() else line_region > 0


# how much the picture being edited was enlarged (``_apply_enlarged``)
_enlarged: ContextVar[int] = ContextVar("enlarged", default=1)


def _measures_strokes(line_h: float) -> bool:
    """Whether strokes are wide enough to measure, as printed: enlarging a
    picture adds pixels, not detail, and soft edges then pass for width."""
    return line_h / _enlarged.get() >= WEIGHT_MIN_LINE_PX


def _margin(size: int) -> np.ndarray:
    """A square to widen strokes by, to take their soft edges in. Edges are as
    many of the picture's own pixels wide as ever when it is enlarged."""
    k = 2 if _enlarged.get() > 1 else 1
    return np.ones((k * (size - 1) + 1,) * 2, np.uint8)


def _ink_weight(gray: np.ndarray, measure_region: np.ndarray, strokes: np.ndarray, bg_lum: float,
                ink_lum: float, rendered: np.ndarray, line_h: float) -> tuple[float, float]:
    """Estimate source-to-render stroke width and density for a glyph kind.

    Binary stroke width is useful at readable scan sizes. At smaller sizes its
    one-pixel steps are too coarse, so compare total ink coverage over the same
    glyph band and use a damped density correction instead. In particular,
    never infer heavier ink from the average darkness of foreground pixels
    alone: that ignores how many pixels the print actually uses.
    """
    area = measure_region > 0
    source = (strokes > 0) & area
    if int(source.sum()) < 30:
        return 1.0, 1.0
    polarity = 1.0 if ink_lum > bg_lum else -1.0
    contrast = abs(bg_lum - ink_lum)
    if contrast < 40:
        return 1.0, 1.0

    coverage = np.clip(rendered.astype(np.float32) / 255.0, 0.0, 1.0)
    darkness = np.clip(polarity * (gray.astype(np.float32) - bg_lum) / contrast, 0.0, 1.0)
    if _measures_strokes(line_h):
        drawn = (coverage > 0.5) & area
        if int(drawn.sum()) < 30:
            return 1.0, 1.0
        old_width, rendered_width = _stroke_width(source), _stroke_width(drawn)
        if old_width <= 0 or rendered_width <= 0:
            return 1.0, 1.0
        width_ratio = old_width / rendered_width
        rendered_strength = float(coverage[drawn].mean())
        source_strength = float(darkness[source].mean())
        density = math.sqrt(source_strength / max(rendered_strength, 0.1))
    else:
        drawn_mass = float(coverage[area].sum())
        if drawn_mass < 20:
            return 1.0, 1.0
        # The square root tempers noise and small placement differences while
        # still correcting a visibly denser substitute at low resolution.
        width_ratio = 1.0
        density = math.sqrt(float(darkness[area].sum()) / drawn_mass)
    return float(np.clip(width_ratio, 0.4, 2.0)), float(np.clip(density, 0.4, 1.35))


def _ink_weight_samples(samples, bg_lum: float, ink_lum: float, line_h: float) -> tuple[float, float] | None:
    """A robust weight estimate from individual Han glyphs.

    Each sample is (source gray, source stroke mask, rendered coverage). Simple
    glyphs can have a very different amount of ink from dense glyphs like 整;
    use the densest quarter of reliable source glyphs so one sparse glyph does
    not make a complex replacement look pale. The per-glyph median also keeps
    a single unusually bold source character from setting the line's weight.
    """
    valid = [(gray, source > 0, coverage.astype(np.float32))
             for gray, source, coverage in samples if int((source > 0).sum()) >= 30]
    if len(valid) < 3:
        return None
    if len(valid) >= 4:
        counts = np.array([int(source.sum()) for _, source, _ in valid], np.float32)
        threshold = float(np.percentile(counts, 75))
        dense = [sample for sample, count in zip(valid, counts) if count >= threshold]
        if len(dense) >= 2:
            valid = dense

    contrast = abs(bg_lum - ink_lum)
    if contrast < 40:
        return 1.0, 1.0
    polarity = 1.0 if ink_lum > bg_lum else -1.0
    ratios, densities = [], []
    for gray, source, coverage in valid:
        drawn = coverage > 0.5
        if int(drawn.sum()) < 30:
            continue
        source_strength = float(np.clip(
            polarity * (gray.astype(np.float32) - bg_lum) / contrast, 0.0, 1.0
        )[source].mean())
        rendered_strength = float(coverage[drawn].mean())
        if source_strength <= 0 or rendered_strength <= 0:
            continue
        if _measures_strokes(line_h):
            source_width, rendered_width = _stroke_width(source), _stroke_width(drawn)
            if source_width <= 0 or rendered_width <= 0:
                continue
            ratios.append(source_width / rendered_width)
        densities.append(math.sqrt(source_strength / max(rendered_strength, 0.1)))
    if len(densities) < 2:
        return None
    width_ratio = float(np.median(ratios)) if ratios else 1.0
    density = float(np.median(densities))
    return float(np.clip(width_ratio, 0.4, 2.0)), float(np.clip(density, 0.4, 1.35))


def _han_ink_weight(gray: np.ndarray, strokes: np.ndarray, boxes, text: str, band: tuple[int, int],
                    p: RenderParams, bg_lum: float, ink_lum: float, line_h: float):
    """Estimate Han weight from the line's own denser Han glyphs.

    OCR boxes are narrow, so neighbouring character centres delimit each
    source cell. Render each source character in isolation for its coverage
    sample; this compares similarly complex source strokes with the substitute
    face instead of averaging whole strings with unlike character mixes.
    """
    if len(boxes) != len(text):
        return None
    centres = [(float(b[0]) + float(b[2])) / 2 for b in boxes]
    visible = [i for i, ch in enumerate(text) if not ch.isspace()]
    samples_by_char = {}
    y0, y1 = band
    for i, ch in enumerate(text):
        if _kind(ch) != "han":
            continue
        pos = visible.index(i)
        prev = visible[pos - 1] if pos > 0 else None
        nxt = visible[pos + 1] if pos + 1 < len(visible) else None
        left = (centres[prev] + centres[i]) / 2 if prev is not None else centres[i] - line_h / 2
        right = (centres[i] + centres[nxt]) / 2 if nxt is not None else centres[i] + line_h / 2
        x0, x1 = max(0, int(math.floor(left))), min(gray.shape[1], int(math.ceil(right)))
        if x1 - x0 < 3 or y1 - y0 < 4:
            continue
        source = strokes[y0:y1, x0:x1] > 0
        if int(source.sum()) < 30:
            continue
        candidate = render(ch, p).coverage
        current = samples_by_char.get(ch)
        if current is None or int(source.sum()) > int(current[1].sum()):
            samples_by_char[ch] = (gray[y0:y1, x0:x1], source, candidate)
    return _ink_weight_samples(list(samples_by_char.values()), bg_lum, ink_lum, line_h)


def _clean_paper(crop: np.ndarray, ink: np.ndarray, line_region: np.ndarray, spread: float | None = None) -> bool:
    clear = cv2.dilate(ink, np.ones((5, 5), np.uint8)) == 0
    away = clear & (line_region > 0)
    if away.sum() < 20 and line_region.any():
        # small print fills its line: judge by the paper right around it
        ys = np.nonzero(line_region.any(axis=1))[0]
        n = 2 * max(2, int(0.4 * len(ys))) + 1
        away = clear & (cv2.dilate(line_region, np.ones((n, n), np.uint8)) > 0)
    # a coloured stamp or highlight is not paper texture: a copy leaves it behind
    return away.sum() >= 20 and float(_ink_gray(crop)[away].std()) <= (spread or COPY_PAPER_STD)


def _blotched(ink: np.ndarray, line_region: np.ndarray, lh: float) -> bool:
    """Whether the line's ink has dark areas thicker than any pen stroke: the
    background's own (the measure ``inpaint.patch_fill`` refuses a hole by)."""
    clean = cv2.bitwise_and(cv2.bitwise_and(ink, cv2.bitwise_not(inpaint.rules(ink, lh))), line_region)
    depth = cv2.distanceTransform((clean > 0).astype(np.uint8), cv2.DIST_L2, 3)
    return float((depth > inpaint.PM_THICK * lh).sum()) / (lh * lh) > inpaint.PM_MAX_THICK_AREA


def _main_run(mass: np.ndarray, lh: float) -> tuple[list[list[int]], list[int], int]:
    """Runs of inked rows (split at blank gaps wider than the space between a
    print head's dots), the ink in each, and which run is the glyph's body."""
    idx = np.nonzero(mass)[0]
    if not len(idx):
        return [], [], -1
    gap = max(1, int(round(0.1 * lh)))
    runs = [[int(idx[0]), int(idx[0])]]
    for y in idx[1:]:
        if y - runs[-1][1] - 1 > gap:
            runs.append([int(y), int(y)])
        else:
            runs[-1][1] = int(y)
    weight = [int(mass[a:b + 1].sum()) for a, b in runs]
    return runs, weight, int(np.argmax(weight))


def _body_height(on: np.ndarray, lh: float) -> int:
    """Height of a glyph's body in a mask: specks apart from it do not count."""
    runs, _w, main = _main_run(on.sum(axis=1), lh)
    return runs[main][1] - runs[main][0] + 1 if runs else 0


def _solid(coverage: np.ndarray, level: float = 0.5) -> np.ndarray:
    """Where a rendering has its strokes: above ``level``, or half its own peak
    when that is less. The thin strokes of a Song face at screen size never
    reach half coverage, and a fixed level measures a few specks instead of
    the glyph."""
    return coverage > min(level, 0.5 * max(float(coverage.max(initial=0.0)), 0.1))


def _extent(cover: np.ndarray) -> tuple[float, float] | None:
    """Top and bottom of a glyph to a fraction of a pixel: where its rows pass
    half of its own darkness. Counting inked rows is a pixel off either way,
    a step one can see between digits side by side."""
    if cover.shape[0] < 3 or not cover.shape[1]:
        return None
    n = min(3, cover.shape[1])
    rows = np.sort(cover, axis=1)[:, -n:].mean(axis=1)
    level = 0.5 * float(rows.max())
    on = np.nonzero(rows >= level)[0]
    if level <= 0.05 or not len(on):
        return None

    def edge(y: int, step: int) -> float:
        before = float(rows[y + step]) if 0 <= y + step < len(rows) else 0.0
        return (float(rows[y]) - level) / max(float(rows[y]) - before, 1e-6)

    return float(on[0]) - edge(int(on[0]), -1), float(on[-1]) + edge(int(on[-1]), 1)


def _ink_level(bg_lum: float, threshold: float, color) -> float:
    """The coverage at which a rendering in ``color`` crosses the gray level that
    made the ink mask. Glyphs and renderings measured at different levels
    differ by a pixel all round: a fifth of the size of small print."""
    contrast = abs(bg_lum - float(np.mean(color)))
    return float(np.clip(abs(bg_lum - threshold) / contrast, 0.2, 0.5)) if contrast >= 40 else 0.5


def _drawn_height(coverage: np.ndarray) -> int:
    """Height of a rendering's ink. All of it counts (a rendering has no specks,
    and a thin stroke must not read as a gap)."""
    rows = np.nonzero((coverage > 0.25).any(axis=1))[0]
    return int(rows[-1] - rows[0] + 1) if len(rows) else 0


SIZE_TOLERANCE = 0.15  # a new glyph's height may differ this much from what the replaced one calls for


def _right_size(on: np.ndarray, want: float | None, lh: float) -> bool:
    """Whether a glyph about to be drawn is as tall as it should be."""
    return want is None or abs(_body_height(on, lh) - want) <= max(2.0, SIZE_TOLERANCE * want)


def _drop_stray_rows(alpha: np.ndarray, ch: str, lh: float) -> None:
    """Clear from a donor's window the ink above or below the glyph that is not
    part of it (a speck, the foot of the line above): counted into its height it
    would shrink the glyph when it is scaled to another line."""
    mass = (alpha > 0.3).sum(axis=1)
    runs, weight, main = _main_run(mass, lh)
    gap = max(1, int(round(0.1 * lh)))
    for k, (a, b) in enumerate(runs):
        cut_off = a == 0 or b == len(mass) - 1  # reaches past the window: another line's
        if k != main and (ch.isdigit() or cut_off or weight[k] < 0.08 * weight[main]):
            alpha[max(0, a - gap):min(len(mass), b + gap + 1)] = 0


def _drop_beyond_line(alpha: np.ndarray, pixels: np.ndarray, window: tuple[int, int, int, int], paper: float,
                      dark: float, rows: tuple[float, float], lh: float) -> None:
    """Clear from a donor's window (``window``: rows, columns of ``pixels``) the ink that
    is no part of the line: the sides of a table cell, an underline, and strokes of the
    line above or below that reach into the window. ``rows``: the line's top and bottom."""
    r0, r1, c0, c1 = window
    top, end = int(max(0, r0 - lh)), int(min(pixels.shape[0], math.ceil(r1 + lh)))
    left = int(max(0, c0 - 3 * lh))
    gray = _ink_gray(pixels[top:end, left:int(c1 + 3 * lh)]).astype(np.float32)
    mask = ((paper - gray) / (paper - dark) > 0.3).astype(np.uint8)
    flat = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((1, max(15, int(3 * lh))), np.uint8))
    mask, flat = (m[:, c0 - left:c1 - left] for m in (mask, flat))
    drop = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((max(8, int(CELL_SIDE * lh)), 1), np.uint8)) | flat
    edge = cv2.dilate(flat, np.ones((5, 1), np.uint8))
    n, labels, stats, _ = cv2.connectedComponentsWithStats(cv2.subtract(mask, drop), connectivity=8)
    for k in range(1, n):
        if stats[k][3] <= max(1, 0.08 * lh) and edge[labels == k].all():  # the ragged edge of a scanned rule
            drop[labels == k] = 1
            continue
        a, b = top + stats[k][1], top + stats[k][1] + stats[k][3]
        beyond = (a < r0 and (a + b) / 2 < rows[0]) or (b > r1 and (a + b) / 2 > rows[1])
        if not beyond and (b <= rows[0] or a >= rows[1]):
            # a stroke by itself outside the line (the foot of 鱼 above): the line's whose ink is nearer
            x = stats[k][0]
            ink = np.nonzero(mask[:, x:x + stats[k][2]].any(axis=1))[0] + top
            up, down = ink[ink < a], ink[ink >= b]
            over, under = a - up[-1] if len(up) else math.inf, down[0] + 1 - b if len(down) else math.inf
            beyond = over < under if b <= rows[0] else under < over
        if beyond:
            drop[labels == k] = 1
    if drop.any():
        near = cv2.dilate(drop, np.ones((3, 3), np.uint8)) > 0  # with their soft edges
        alpha[(near & ~((mask > 0) & (drop == 0)))[r0 - top:r1 - top]] = 0


RINGED = "0689０６８９"


def _closes_ring(digit: np.ndarray, piece: np.ndarray) -> bool:
    """Whether ``piece`` is the side broken off a worn ``digit`` (masks): the digit has no
    ring of its own, the two make one when a narrow break between them is bridged, and the
    piece is no taller. A whole 0 has its ring, and a bracket reaches past the digit."""
    ys, xs = np.nonzero(digit)
    top, bottom, w = int(ys.min()), int(ys.max()), int(np.ptp(xs)) + 1
    h = bottom - top + 1
    rows = np.nonzero(piece.any(axis=1))[0]
    slack = max(1, int(round(0.04 * h)))
    if rows[0] < top - slack or rows[-1] > bottom + slack:
        return False
    most = 3 + int(round(0.1 * h))

    def enclosed(inked: np.ndarray) -> float:
        _n, lab = cv2.connectedComponents(1 - inked, connectivity=4)
        return float(((lab != 0) & (lab != lab[0, 0])).sum()) / (h * w)

    alone, both = (np.pad(m.astype(np.uint8), most) for m in (digit, digit | piece))
    if enclosed(alone) >= 0.02:
        return False
    if any(enclosed(cv2.morphologyEx(both, cv2.MORPH_CLOSE, np.ones((1, k), np.uint8))) >= 0.05 for k in (3, most)):
        return True
    # the ends of a break across a bend are a few rows apart: thicker strokes meet
    return enclosed(cv2.dilate(both, np.ones((1 + 2 * int(round(0.1 * h)), 3), np.uint8))) >= 0.05


def _digit_size(pixels: np.ndarray, quad: np.ndarray, chars, k: int, lh: float) -> tuple[int, int] | None:
    """Width and height of a line's digits as printed, the 1s and character ``k`` apart: the
    digits of a typeface are about as wide as each other. None without whole ones to measure."""
    others = [b for i, (c, b, _) in enumerate(chars) if i != k and len(c) == 1 and c.isdigit() and c not in "1１"]
    if not others:
        return None
    H, W = pixels.shape[:2]
    x0, x1 = int(max(0, quad[:, 0].min() - lh)), int(min(W, quad[:, 0].max() + lh))
    y0, y1 = int(max(0, quad[:, 1].min() - 0.15 * lh)), int(min(H, quad[:, 1].max() + 0.15 * lh))
    gray = _ink_gray(pixels[y0:y1, x0:x1]).astype(np.float32)
    paper, dark = float(np.percentile(gray, 90)), float(np.percentile(gray, 2))
    if paper - dark < 40:
        return None
    n, _labels, stats, _ = cv2.connectedComponentsWithStats(
        ((paper - gray) / (paper - dark) > 0.3).astype(np.uint8), connectivity=8)
    sizes = []
    for a, _t, b, _b in others:
        inside = [stats[m] for m in range(1, n) if a <= x0 + stats[m][0] + stats[m][2] / 2 <= b]
        if inside:
            _x, _y, w, h, _area = max(inside, key=lambda st: st[4])
            if h >= 0.4 * lh and 0.35 * h <= w <= 1.1 * h:  # not a dot, a broken part, or two run together
                sizes.append((int(w), int(h)))
    if not sizes:
        return None
    return tuple(int(round(v)) for v in np.percentile(np.array(sizes), 75, axis=0))


def _completes(box, piece, size: tuple[int, int]) -> bool:
    """Whether a digit's part (``box``: x0, y0, x1, y1) and the ``piece`` beside it are together
    as large as the line's digits (``_digit_size``): a bracket or the next digit makes it wider."""
    w, h = max(box[2], piece[2]) - min(box[0], piece[0]), max(box[3], piece[3]) - min(box[1], piece[1])
    return w <= size[0] + max(1, round(0.08 * size[0])) and h <= size[1] + max(1, round(0.06 * size[1]))


def _drop_beside_digit(alpha: np.ndarray, ch: str, size=None) -> None:
    """Clear from a digit's window what stands wholly beside it: in "(02)" the bracket is
    closer than a print head's dots, and OCR boxes half a character off put it in the 2's.
    No digit has a part beside another, but a worn one may have broken in two: a piece stays
    that closes a ring with the digit (``_closes_ring``), or makes it as large as the line's
    others (``size``: gives ``_digit_size``), such as the tail of a 9. Left as it is when no piece is
    surely the digit: dots, half of a broken 0, or a 1 (as narrow as a bracket)."""
    if not ch.isdigit() or ch in "1１":
        return
    n, labels, stats, _ = cv2.connectedComponentsWithStats((alpha > 0.3).astype(np.uint8), connectivity=8)
    if n < 3:
        return
    main = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    x, _y, w, h, area = stats[main]
    if area < 0.55 * stats[1:, cv2.CC_STAT_AREA].sum() or w < 0.35 * h:
        return
    beside = [m for m in range(1, n) if stats[m][0] >= x + w or stats[m][0] + stats[m][2] <= x]
    if beside and ch in RINGED:
        beside = [m for m in beside if not _closes_ring(labels == main, labels == m)]
        whole = size() if beside and size else None
        if whole:
            box, others = (x, _y, x + w, _y + h), []
            for m in sorted(beside, key=lambda m: max(stats[m][0] - x - w, x - stats[m][0] - stats[m][2])):
                a, b, c, d = (int(v) for v in stats[m][:4])
                if _completes(box, (a, b, a + c, b + d), whole):
                    box = (min(box[0], a), min(box[1], b), max(box[2], a + c), max(box[3], b + d))
                else:
                    others.append(m)
            beside = others
    if beside:
        near = cv2.dilate(np.isin(labels, beside).astype(np.uint8), np.ones((5, 5), np.uint8)) > 0  # with soft edges
        own = cv2.dilate((labels == main).astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
        alpha[near & ~own] = 0


def line_print(pixels: np.ndarray, quad, chars, unsure: bool = False) -> dict | None:
    """How a line is printed, to tell which other lines of its page lend it glyphs
    (``donor_glyphs``' ``like``): its height, the stroke width of its glyphs, and
    by kind (digits, Han) their ink height, stroke width and how many there are; and
    the colour of its ink, apart from how dark it is ("tint"), and how far that is from the
    paper ("contrast"); whether it is ink and paper with nothing between ("crisp").
    ``quad`` and ``chars`` as in ``donor_glyphs``. None when no glyph of it can be cut. With
    ``unsure`` a line none of whose characters was read surely (a fax) is measured all the
    same, but without "kinds": what its characters are is not known."""
    q = np.array(quad, np.float32)
    lh = float(max(np.linalg.norm(q[0] - q[3]), np.linalg.norm(q[1] - q[2])))
    chosen = {c for c, _, _ in chars if not c.isspace()}
    own = donor_glyphs(pixels, [(quad, chars)], chosen, LINE_DONOR_MIN_CONF, ink_box=True)
    sure = bool(own)
    if not own and unsure:
        own = donor_glyphs(pixels, [(quad, chars)], chosen, 0.0, ink_box=True)
    if not own:
        return None
    inks, tones = [], []
    for g in own.values():
        x0, y0, x1, y1 = g["ink_box"]
        cell = pixels[y0:y1, x0:x1].reshape(-1, 3).astype(np.float32)
        gray = cell.mean(axis=1)
        depth = (gray.max() - gray) / max(1.0, float(gray.max() - gray.min()))
        tones.append(np.count_nonzero((depth > 0.15) & (depth < 0.85)) / max(1, np.count_nonzero(depth > 0.15)))
        inks.append(np.median(cell[gray <= np.percentile(gray, 15)], axis=0))
    ink = np.median(inks, axis=0)
    # the paper of the whole line: the box of a bold 1 holds hardly any
    (x0, y0), (x1, y1) = np.maximum(q.min(axis=0), 0).astype(int), np.ceil(q.max(axis=0)).astype(int)
    paper = float(np.percentile(pixels[y0:y1, x0:x1].mean(axis=2), 90))
    kinds: dict[str, list[tuple[int, float]]] = {}
    for ch, g in own.items():
        if sure and _kind(ch):
            kinds.setdefault(_kind(ch), []).append((g["ink_h"], g["stroke"]))
    return {"line_h": lh, "stroke": float(np.median([g["stroke"] for g in own.values()])),
            "tint": tuple(float(v) for v in ink - ink.mean()),
            "contrast": max(0.0, paper - float(ink.mean())),
            "crisp": float(np.median(tones)) < CRISP_TONES,
            # the upper quartile: some Han are low by nature (口, 四, 二)
            "kinds": {k: (float(np.percentile([h for h, _ in v], 75)), float(np.median([w for _, w in v])), len(v))
                      for k, v in kinds.items()}}


def _same_print(a: dict, b: dict, ch: str) -> int | None:
    """Whether two lines (``line_print``) are printed at one size and weight, so that
    ``b`` can lend ``a`` its ``ch``: 0 when they are, 1 when they may be (lent only
    when no line of 0 has it), None when they are not: a heading's bold digit or a
    footnote's small one would stand out. Lines are compared, not the glyph with the
    line: one character says little (口 is lower than 號, and 聯 has thinner strokes).
    The kind of ``ch`` decides when both lines have it (a bold amount after a regular
    label), else a kind both have."""
    kind = next((k for k in (_kind(ch), "digit", "han") if k in a["kinds"] and k in b["kinds"]), None)
    if kind is None:
        alike = (abs(b["line_h"] / a["line_h"] - 1) <= PRINT_LINE_TOL
                 and abs(b["stroke"] - a["stroke"]) <= max(PRINT_ANY_STROKE_TOL * a["stroke"], PRINT_STROKE_TOL_PX))
        return 1 if alike else None
    (ha, wa, na), (hb, wb, nb) = a["kinds"][kind], b["kinds"][kind]
    if abs(hb / ha - 1) > PRINT_SIZE_TOL:
        return None
    off = abs(wb - wa)
    if off <= max(PRINT_STROKE_TOL[kind] * wa, PRINT_STROKE_TOL_PX):
        return 0
    return 1 if kind == "han" and min(na, nb) < PRINT_HAN_MIN and off <= PRINT_FEW_HAN_TOL * wa else None


def _evened(chars, lh: float) -> list:
    """``chars`` with the boxes of the Han moved to where their neighbours say they are
    (``_han_drift``): Han stand at an even pitch, OCR boxes some pixels off it, and a
    window that begins inside a character cuts part of it off (银 without its 钅)."""
    mids = [(b[0] + b[2]) / 2 for _, b, _ in chars]
    out = list(chars)
    for i, x in _han_drift("".join(c for c, _, _ in chars), mids).items():
        if abs(x - mids[i]) <= 0.35 * lh:  # (further: a blank in the line, not a box that is off)
            c, b, conf = chars[i]
            out[i] = (c, (b[0] + x - mids[i], b[1], b[2] + x - mids[i], b[3]), conf)
    return out


def _same_size(a: dict, b: dict, ch: str) -> bool:
    """Whether ``ch`` is as large in both lines (``line_print``), up to the pixel by
    which characters of one size differ."""
    kind = _kind(ch)
    if kind not in a["kinds"] or kind not in b["kinds"]:
        return False
    ha, hb = a["kinds"][kind][0], b["kinds"][kind][0]
    return abs(ha - hb) <= max(1.0, SAME_SIZE * hb)


def _slope(quad) -> float:
    return (quad[1][1] - quad[0][1]) / ((quad[1][0] - quad[0][0]) or 1.0)


def _foot(pixels: np.ndarray, quad, chars, kind: str) -> float | None:
    """The height (at x = 0, the line's slope taken off) on which the line's Han (or
    digits: ``kind``) stand."""
    own = donor_glyphs(pixels, [(quad, chars)], {c for c, _, _ in chars if _kind(c) == kind}, 0.0, ink_box=True)
    feet = [g["ink_box"][3] - _slope(quad) * (g["ink_box"][0] + g["ink_box"][2]) / 2 for g in own.values()]
    return float(np.percentile(feet, 60)) if feet else None


def same_ink(a: dict, b: dict) -> bool:
    """Whether two lines (``line_print``) are in one colour of ink. A rubber stamp can have
    the size and weight of the form's print, but not its face, and its ink is uneven."""
    off = np.subtract(a["tint"], b["tint"])
    return float(off.max() - off.min()) <= min(PRINT_TINT_TOL, PRINT_TINT_SHARE * min(a["contrast"], b["contrast"]))


def printed_alike(a: dict | None, b: dict | None) -> bool:
    """Whether two Chinese lines (``line_print``) are surely printed at one size and weight."""
    return a is not None and b is not None and _same_print(a, b, "字") == 0


def donor_glyphs(pixels: np.ndarray, lines, wanted: set[str], min_conf: float = DONOR_MIN_CONF,
                 ink_box: bool = False, like: dict | None = None) -> dict[str, dict]:
    """Glyphs for characters a line does not have, cut from other lines of the
    same page (the document's own print head or typeface beats any font).

    ``lines``: (quad, chars) in page-image pixels, chars as (char, box, conf).
    Each glyph is the ink between the midpoints to its neighbours, as alpha
    (0 = paper, 1 = the line's darkest ink) in a tight box, PNG-encoded so an
    edit record can carry it and replay it exactly. Returns char -> {"png",
    "line_h", "ink_h", "stroke"}; the most confident reading of each char wins. With
    ``like`` (``line_print`` of the line to lend to) only lines printed like it lend
    theirs, in the same colour (``same_ink``; pixel-crisp text in any), the surely alike first
    (``_same_print``); "same" marks one of the same size, to be used pixel for pixel, and "drop"
    tells how far below the foot of its line it reaches. With ``ink_box``
    each also gives "ink_box": where its ink is in ``pixels`` (x0, y0, x1, y1), and
    "conf", for the glyph library (``render.glyph_library``)."""
    import base64

    found: dict[str, tuple[tuple[int, float], dict]] = {}  # char -> (how alike its line is, confidence), glyph
    H, W = pixels.shape[:2]
    for quad, chars in lines:
        q = np.array(quad, np.float32)
        lh = float(max(np.linalg.norm(q[0] - q[3]), np.linalg.norm(q[1] - q[2])))
        if lh < 8:
            continue
        if like is not None:
            own = line_print(pixels, quad, chars)
            if own is None:
                continue
            lends = {c: r for c in wanted if (r := _same_print(like, own, c)) is not None}
            if not same_ink(like, own):
                # a program draws a link and the text beside it with one set of pixels: the shape
                # is lent, to be drawn in the line's own colour (scans have no such lines)
                lends = {c: 2 for c in lends if like["crisp"] and own["crisp"] and _same_size(like, own, c)}
            if not lends:
                continue
            feet = {k: _foot(pixels, quad, chars, k) for k in {_kind(c) for c in lends} if k in like["kinds"]}
        else:
            lends = dict.fromkeys(wanted, 0)
        ys = q[:, 1]
        one_each = all(len(c) == 1 for c, _, _ in chars)
        joined = _ligated("".join(c for c, _, _ in chars)) if one_each else set()
        sure = _sure_marks("".join(c for c, _, _ in chars), [conf for _, _, conf in chars]) if one_each else set()
        if one_each:
            chars = _evened(chars, lh)
        seg = _ink_columns(pixels, q, chars, lh) if any(c in lends for c, _, _ in chars) else None
        r0, r1 = int(max(0, ys.min() - 0.15 * lh)), int(min(H, ys.max() + 0.15 * lh))
        for k, (ch, box, conf) in enumerate(chars):
            if ch not in lends or k in joined or (k not in sure if ch in ".," else conf < min_conf) \
                    or (ch in found and found[ch][0] >= (-lends[ch], conf)):
                continue
            # a window out to the neighbours' centres (OCR boxes are approximate)
            left = (chars[k - 1][1][0] + chars[k - 1][1][2]) / 2 if k > 0 else box[0] - 0.4 * lh
            right = (chars[k + 1][1][0] + chars[k + 1][1][2]) / 2 if k + 1 < len(chars) else box[2] + 0.4 * lh
            c0, c1 = int(max(0, left)), int(min(W, right))
            cut = seg is not None and k in seg
            if cut:
                c0, c1 = _cell_window(seg, k, lh, W)
            if c1 - c0 < 2 or r1 - r0 < 4:
                continue
            gray = _ink_gray(pixels[r0:r1, c0:c1]).astype(np.float32)
            paper = float(np.percentile(gray, 90))
            dark = float(np.percentile(gray, 2))
            if paper - dark < 40:
                continue
            alpha = np.clip((paper - gray) / (paper - dark), 0, 1)
            alpha[alpha < 0.12] = 0
            _drop_beyond_line(alpha, pixels, (r0, r1, c0, c1), paper, dark, (ys.min(), ys.max()), lh)
            if not cut:
                _drop_neighbours(alpha, pixels[r0:r1], (c0, c1), paper, dark, chars, k, lh)
            on = alpha > 0.3
            # runs of inked columns, split at gaps wider than a dot spacing
            # (dot-matrix glyphs are dots: columns, not connected pieces, hold
            # them together); the glyph is the run that overlaps its OCR box most
            colon = on.any(axis=0)
            gap = max(1, int(round(0.08 * lh)))
            idx = np.nonzero(colon)[0]
            if not len(idx):
                continue
            runs, start = [], idx[0]
            for a_, b_ in zip(idx, idx[1:]):
                if b_ - a_ > gap:
                    runs.append((start, a_))
                    start = b_
            runs.append((start, idx[-1]))
            bx0, bx1 = box[0] - c0, box[2] - c0
            lo, hi = max(runs, key=lambda r_: (min(r_[1] + 1, bx1) - max(r_[0], bx0),
                                               -abs((r_[0] + r_[1]) / 2 - (bx0 + bx1) / 2)))
            if _kind(ch) == "han":  # its left and right parts may stand a pixel apart (银, 比)
                for a_, b_ in runs:
                    inside = min(b_ + 1, bx1) - max(a_, bx0)
                    if inside >= 0.6 * (b_ + 1 - a_) and max(hi, b_) - min(lo, a_) < 1.1 * max(bx1 - bx0, 0.8 * lh):
                        lo, hi = min(lo, a_), max(hi, b_)
            if cut:  # the window holds this glyph only, hairline breaks and all
                lo, hi = idx[0], idx[-1]
            alpha[:, :lo] = 0
            alpha[:, hi + 1:] = 0
            _drop_beside_digit(alpha, ch, lambda: _digit_size(pixels, q, chars, k, lh))
            _drop_stray_rows(alpha, ch, lh)
            on = alpha > 0.3
            rows, cols = np.nonzero(on.any(axis=1))[0], np.nonzero(on.any(axis=0))[0]
            if not len(rows) or rows[-1] - rows[0] + 1 < 0.25 * lh:
                continue
            pad = 2
            a0, a1 = max(0, rows[0] - pad), min(alpha.shape[0], rows[-1] + 1 + pad)
            b0, b1 = max(0, cols[0] - pad), min(alpha.shape[1], cols[-1] + 1 + pad)
            ok, buf = cv2.imencode(".png", (alpha[a0:a1, b0:b1] * 255).astype(np.uint8))
            if not ok:
                continue
            g = {"png": base64.b64encode(buf.tobytes()).decode("ascii"), "line_h": round(lh, 2),
                 "ink_h": int(rows[-1] - rows[0] + 1), "stroke": round(_stroke_width(alpha > 0.5), 2)}
            if like is not None and _same_size(like, own, ch):
                g["same"] = True  # printed as here: its pixels are used as they are
                if feet.get(_kind(ch)) is not None:  # where it stands among the line's others
                    x = c0 + (cols[0] + cols[-1] + 1) / 2
                    g["drop"] = round(float(r0 + rows[-1] + 1 - feet[_kind(ch)] - _slope(quad) * x), 2)
            if ink_box:
                g.update(ink_box=[int(c0 + cols[0]), int(r0 + rows[0]), int(c0 + cols[-1] + 1), int(r0 + rows[-1] + 1)],
                         conf=round(float(conf), 4))
            found[ch] = ((-lends[ch], conf), g)
    return {ch: d for ch, (_c, d) in found.items()}


def glyph_from_box(pixels: np.ndarray, box, line_h: float) -> dict | None:
    """A glyph the user framed on the page (``box``: x0, y0, x1, y1 in its image's
    pixels), in the form of ``donor_glyphs``: the ink in the box, trimmed. Taken as
    the user says, without the OCR's certainty: on a fax OCR is seldom sure enough
    to lend glyphs, yet the person sees which ones are good. None when the box
    holds no ink."""
    import base64

    H, W = pixels.shape[:2]
    x0, y0 = int(max(0, min(box[0], box[2]))), int(max(0, min(box[1], box[3])))
    x1, y1 = int(min(W, max(box[0], box[2]) + 1)), int(min(H, max(box[1], box[3]) + 1))
    if x1 - x0 < 2 or y1 - y0 < 4:
        return None
    gray = _ink_gray(pixels[y0:y1, x0:x1]).astype(np.float32)
    paper, dark = float(np.percentile(gray, 90)), float(np.percentile(gray, 2))
    if paper - dark < 40:
        return None
    alpha = np.clip((paper - gray) / (paper - dark), 0, 1)
    alpha[alpha < 0.12] = 0
    on = alpha > 0.3
    rows, cols = np.nonzero(on.any(axis=1))[0], np.nonzero(on.any(axis=0))[0]
    if not len(rows):
        return None
    pad = 2
    a0, a1 = max(0, rows[0] - pad), min(alpha.shape[0], rows[-1] + 1 + pad)
    b0, b1 = max(0, cols[0] - pad), min(alpha.shape[1], cols[-1] + 1 + pad)
    ok, buf = cv2.imencode(".png", (alpha[a0:a1, b0:b1] * 255).astype(np.uint8))
    if not ok:
        return None
    return {"png": base64.b64encode(buf.tobytes()).decode("ascii"), "line_h": round(float(line_h), 2),
            "ink_h": int(rows[-1] - rows[0] + 1), "picked": True}


def _with_stroke(coverage: np.ndarray, width: float) -> np.ndarray:
    """A drawn glyph with strokes ``width`` pixels wide, to a fraction of one."""
    more = (width - _stroke_width(coverage > 0.5 * float(coverage.max(initial=0.0)))) / 2
    if abs(more) < 0.25:
        return coverage
    h, w = coverage.shape
    big = cv2.resize(coverage.astype(np.float32), (4 * w, 4 * h), interpolation=cv2.INTER_LINEAR)
    n = min(int(round(4 * abs(more))), 12)
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * n + 1, 2 * n + 1))
    big = cv2.dilate(big, k) if more > 0 else cv2.erode(big, k)
    out = cv2.resize(big, (w, h), interpolation=cv2.INTER_AREA)
    peak = float(out.max(initial=0.0))
    return np.clip(out / peak, 0, 1) if peak > 0.1 else coverage


def _stroke_width(mask: np.ndarray) -> float:
    """Typical stroke width of a binary glyph image: ink pixels' mean distance
    to the edge is about a quarter of the width for long strokes."""
    if mask.sum() < 10:
        return 0.0
    dt = cv2.distanceTransform(mask.astype(np.uint8), cv2.DIST_L2, 3)
    return 4.0 * float(dt[mask > 0].mean())


WEIGHT_TOLERANCE = 0.2  # stroke width differences below this are left alone
HAN_SOFTEST = 3.0  # pixels: the most blur looked for in a line's strokes
CALIBRATION_FAR = 5.0  # size corrections up to this factor when the line's glyphs agree
CALIBRATION_SPREAD = 0.15  # ... agreeing: interquartile range within this share of the median
WEIGHT_MIN_LINE_PX = 32  # shorter lines (150 dpi and below): strokes too few pixels wide to measure
SPLIT_BOX_SPREAD = 0.3  # of the line height: touching glyphs told apart further than this from their OCR boxes are not trusted
CELL_SIDE = 1.8  # line heights: an upright stroke at least this long is the side of a table cell
SPACING_ERASED = 0.1  # of the line height: letter spacing erased with a character, on each side
HAN_DRIFT = 0.04  # of the line height: Han characters fitted further than this from their boxes are moved onto them
DIGIT_MISFIT_MAX = 0.45  # squared difference, as a share of the digits' own: above it nothing was learnt from them
ONE_HEIGHT = 1.2  # of the usual height of a line's digits: one taller has something else in its box
DIGIT_GAIN_MAX = 1.8  # a new digit is darkened at most this much to match the line's own


def _han_blur(measured: float) -> float:
    """How soft to draw a Han character, in the pixels being drawn: as the
    line's own strokes. In an enlarged picture strokes need at least the
    softness one pixel of the original gives: without it thin ones come out
    broken."""
    k = _enlarged.get()
    return measured if k == 1 else max(measured, PIXEL_BLUR * k)


def _han_ink(gray: np.ndarray, area: np.ndarray, sharp: np.ndarray, bg_lum: float) -> tuple[float, float] | None:
    """How soft the line's own strokes are, and how dark their full ink (gray levels
    below the paper), or None when it cannot be told. ``sharp``: the old text drawn
    sharp, 0-1. The softness is the blur at which that has edges as steep, for how
    dark it gets, as the print has in the same ``area``. Thin strokes never reach
    the full ink: steepness alone would read as more blur than there is, and the
    darkest tones as paler ink; drawn ones fall short in the same way. The blur of
    the fit is no measure: it is traded for a heavier or lighter face."""
    def look(ink: np.ndarray) -> tuple[float, float]:
        v = cv2.GaussianBlur(ink, (0, 0), 0.6)  # not the grain
        edge = np.hypot(cv2.Sobel(v, cv2.CV_32F, 1, 0), cv2.Sobel(v, cv2.CV_32F, 0, 1))[area]
        core = max(float(np.percentile(v[area], 98)), 1e-3)
        return float(np.percentile(edge, 95)) / core, core

    if area.sum() < 100 or (sharp[area] > 0.4).sum() < 30:
        return None
    goal, dark = look(np.clip(bg_lum - gray.astype(np.float32), 0, None))
    if dark < 40:
        return None
    low, high = 0.0, HAN_SOFTEST * _enlarged.get()
    for _ in range(7):
        mid = (low + high) / 2
        steep, core = look(cv2.GaussianBlur(sharp, (0, 0), max(mid, 0.05)))
        if steep > goal:
            low = mid
        else:
            high = mid
    return (low + high) / 2, dark / core


def _toned(color, paper: np.ndarray, depth: float):
    """``color`` made as dark as ``depth`` gray levels below the paper, its hue kept."""
    full = float(np.mean(paper)) - float(np.mean(color))
    if full < 30:
        return color
    way = np.array(color, np.float32) - paper
    # no further than to where one channel has no light left: past it only the
    # others go down, and a blue turns violet
    most = min((float(p_ / -w) for p_, w in zip(np.broadcast_to(paper, 3), way) if w < 0), default=1.0)
    return tuple(int(v) for v in np.clip(paper + way * min(depth / full, max(most, 1.0)), 0, 255))


def _lent_color(gray: np.ndarray, boxes, text: str, band: tuple[int, int], paper: np.ndarray, color):
    """The ink colour for a glyph cut from elsewhere, whose alpha is 1 at its darkest:
    as dark as this line's own glyphs are at theirs. The colour of the fit is that of
    full ink, which soft or thin strokes never reach."""
    centres = [(b[0] + b[2]) / 2 for b in boxes]
    found = []
    for i, ch in enumerate(text[:len(boxes)]):
        if not _kind(ch):
            continue
        half = (boxes[i][2] - boxes[i][0]) / 2
        a = centres[i - 1] if i else boxes[i][0] - half
        z = centres[i + 1] if i + 1 < len(boxes) else boxes[i][2] + half
        cell = gray[band[0]:band[1], max(0, int(a)):max(0, int(math.ceil(z)))]
        if cell.size >= 16:
            found.append(float(np.percentile(cell, 2)))
    return _toned(color, paper, max(0.0, float(np.mean(paper)) - float(np.median(found)))) if len(found) > 1 else color


def _char_inks(crop: np.ndarray, gray: np.ndarray, strokes: np.ndarray, boxes, band: tuple[int, int],
               bg_lum: float) -> list[np.ndarray | None]:
    """The ink colour of each character: of the third of its stroke pixels farthest
    from the paper. Without the sides of its box, which hold some of the next one."""
    out: list[np.ndarray | None] = []
    for b in boxes:
        side = 0.15 * (b[2] - b[0])
        cell = (slice(*band), slice(max(0, int(b[0] + side)), max(0, int(math.ceil(b[2] - side)))))
        on = strokes[cell]
        if on.sum() < 8:
            out.append(None)
            continue
        off = np.abs(gray[cell][on].astype(np.float32) - bg_lum)
        out.append(np.median(crop[cell][on][off >= np.percentile(off, 70)].astype(np.float32), axis=0))
    return out


def _other_inks(inks: list, at, bg_lum: float) -> dict[int, tuple]:
    """In a line printed in more than one colour (a link between black brackets) the
    characters in another one than the first of ``at``, with theirs. Empty in any other line."""
    own = next((inks[i] for i in at if inks[i] is not None), None)
    if own is None:
        return {}

    def print_of(c):
        return {"tint": tuple(c - c.mean()), "contrast": abs(bg_lum - float(c.mean()))}

    return {i: tuple(int(v) for v in c) for i, c in enumerate(inks)
            if c is not None and not same_ink(print_of(own), print_of(c))}


def _match_weight(coverage: np.ndarray, width_ratio: float, density: float,
                  match_width: bool = True) -> np.ndarray:
    """A rendering thinned or thickened to the line's stroke width (ratio of
    the line's to the rendering's), and adjusted to its ink density: a thin,
    light print or a pale rendering beside the old glyphs."""
    cov = coverage.astype(np.float32)
    if match_width and abs(width_ratio - 1) > WEIGHT_TOLERANCE:
        sw = _stroke_width(cov > 0.5)
        r = abs(sw * (1 - width_ratio)) / 2  # pixels to take off (or add) on each side
        n = int(round(r))
        if n >= 1:
            k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * n + 1, 2 * n + 1))
            cov = cv2.erode(cov, k) if width_ratio < 1 else cv2.dilate(cov, k)
    if density < 1 - WEIGHT_TOLERANCE / 2:
        cov = cov * density
    elif density > 1 + WEIGHT_TOLERANCE / 2:
        cov = np.clip(cov * density, 0, 1)
    return cov


def _on_grid(v: float, start: int) -> int:
    """``v`` in a crop that begins at ``start``, moved onto the pixels of the picture as
    it was before it was enlarged: a glyph's own pixels then stay as sharp as they are."""
    k = _enlarged.get()
    return int(round((v + start) / k)) * k - start


def _donor_alpha(d: dict, ink_h: float) -> tuple[np.ndarray, int, int, int, int]:
    """A donor glyph scaled so its ink is ``ink_h`` pixels tall: (alpha, ink
    left, ink top, ink right, ink bottom) in the scaled array."""
    import base64

    a = cv2.imdecode(np.frombuffer(base64.b64decode(d["png"]), np.uint8), cv2.IMREAD_GRAYSCALE)
    a = a.astype(np.float32) / 255.0
    k = 1.0 if d.get("same") else ink_h / max(1, d["ink_h"])
    if abs(k - 1) > 0.02:
        size = max(1, int(round(a.shape[1] * k))), max(1, int(round(a.shape[0] * k)))
        a = cv2.resize(a, size, interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_CUBIC)
        a = np.clip(a, 0, 1)
    on = a > 0.3
    rows, cols = np.nonzero(on.any(axis=1))[0], np.nonzero(on.any(axis=0))[0]
    if not len(rows):
        return a, 0, 0, a.shape[1], a.shape[0]
    return a, int(cols[0]), int(rows[0]), int(cols[-1] + 1), int(rows[-1] + 1)


def _shared(old_text: str, new_text: str) -> tuple[int, int]:
    """Lengths of the common prefix and suffix (not overlapping)."""
    a = 0
    while a < min(len(old_text), len(new_text)) and old_text[a] == new_text[a]:
        a += 1
    c = 0
    while (c < min(len(old_text), len(new_text)) - a
           and old_text[len(old_text) - 1 - c] == new_text[len(new_text) - 1 - c]):
        c += 1
    return a, c


def _cell(text: str, r, i: int) -> tuple[float, float]:
    """Pen extent of character ``i`` along the line."""
    return r.char_x[i], (r.char_x[i + 1] if i + 1 < len(text) else r.advance)


def _body(text: str, r, i: int, p: RenderParams) -> tuple[float, float]:
    """``_cell`` without the letter spacing, which follows the character: in a
    label spread out over its column (户　名) that is most of the cell, and the
    middle of the cell is not where the character is."""
    a, b = _cell(text, r, i)
    return a, b - p.tracking_px


def _slots(old_text: str, new_text: str, geo: LineGeometry) -> list[int] | None:
    """Indexes to replace slot by slot, or None when the edit is not of that kind."""
    if len(old_text) != len(new_text) or len(geo.chars) != len(old_text):
        return None
    changed = [i for i in range(len(old_text)) if old_text[i] != new_text[i]]
    if not changed or any(old_text[i].isspace() or new_text[i].isspace() for i in changed):
        return None
    # Han characters fill their em cell: placing them by the fitted pen positions
    # is already exact, and an ink-centred slot is not (phase 10 dataset)
    if any(_kind(old_text[i]) == "han" or _kind(new_text[i]) == "han" for i in changed):
        return None
    return changed


def _slot_segments_reliable(old_text: str, boxes, slots: list[int],
                            seg: dict[int, tuple[float, float]]) -> bool:
    """Whether ink segmentation found enough of each replaced digit to trust
    the OCR character slot. A line can be read correctly while punctuation
    restoration or touching glyphs leave a digit box with only a fragment of
    its ink. In that case the span renderer has better placement evidence than
    a slot inferred from that fragment.
    """
    # small print has thin digits in wide boxes: as wide as the line's other
    # digits is whole, whatever the box says
    usual = [seg[k][1] - seg[k][0] for k in seg if old_text[k].isdigit() and old_text[k] != "1"]
    usual_width = float(np.median(usual)) if len(usual) >= 3 else None
    for i in slots:
        if not _kind(old_text[i]):
            continue
        if usual_width and old_text[i].isdigit() and seg[i][1] - seg[i][0] >= 0.6 * usual_width:
            continue
        box_width = max(1.0, float(boxes[i][2] - boxes[i][0]))
        ink_width = max(0.0, float(seg[i][1] - seg[i][0]))
        if ink_width < 0.4 * box_width:
            return False
    return True


def _local_blur(gray: np.ndarray, mask: np.ndarray, contrast: float) -> float:
    """Blur from the steepest edges around ``mask`` (as inverse.measure)."""
    g = gray.astype(np.float32)
    gx, gy = cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3) / 8, cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3) / 8
    mag = np.sqrt(gx * gx + gy * gy)[cv2.dilate(mask.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0]
    mag = mag[mag > 0]
    if not len(mag) or contrast < 16:
        return 0.0
    sigma = contrast / (float(np.percentile(mag, 97)) * math.sqrt(2 * math.pi))
    return round(min(3.0, math.sqrt(max(0.0, sigma * sigma - 0.45 ** 2))), 3)


def _kind(ch: str) -> str:
    if ch.isdigit():
        return "digit"
    if "\u3400" <= ch <= "\u9fff":
        return "han"
    return ""


def _currency_equivalent(a: str, b: str) -> bool:
    """Whether two glyph spellings are Unicode compatibility variants."""
    return a != b and unicodedata.normalize("NFKC", a) == unicodedata.normalize("NFKC", b)


def _ink_height(ink: np.ndarray, box, band: tuple[int, int]) -> int | None:
    x0, _, x1, _ = (int(round(v)) for v in box)
    cols = ink[band[0]:band[1], max(0, x0):max(0, x1)]
    rows = np.nonzero(cols.any(axis=1))[0] if cols.size else []
    return int(rows[-1] - rows[0] + 1) if len(rows) else None


FIT_MATCH_IOU = 0.7


def _fit_matches(ink, line_region, geo: LineGeometry, old_text: str, idx: list[int], p: RenderParams, o, off,
                 line_h: float) -> bool:
    """Whether the fitted rendering of the old line covers the changed glyphs'
    ink (IoU of the two masks over those characters' columns)."""
    H, W = ink.shape
    cov = composite(np.zeros((H, W, 3), np.uint8), render(old_text, p), p.with_(color=(255, 255, 255)), o)[:, :, 0]
    clean = cv2.bitwise_and(ink, cv2.bitwise_not(inpaint.rules(ink, line_h))) > 0
    ys = np.nonzero(line_region.any(axis=1))[0]
    if not len(ys):
        return False
    cols = np.zeros(W, bool)
    for i in idx:
        b = geo.chars[i][1]
        cols[max(0, int(b[0] - off[0])):min(W, int(np.ceil(b[2] - off[0])))] = True
    area = np.zeros((H, W), bool)
    area[ys.min():ys.max() + 1] = cols[None, :]
    a, r = clean & area, _solid(cov / 255.0 * area)
    union = (a | r).sum()
    return bool(union) and (a & r).sum() / union >= FIT_MATCH_IOU


# Ink width of a character relative to a digit's: a comma or full stop is a
# speck beside the digits, a Han character or full-width sign fills two cells.
_WIDE = "@"  # about two digits wide in most faces, one in fixed-pitch ones
_NARROW = set(".,:;'`|!，。．、：；")


def _ink_weight_of(ch: str) -> float:
    if ch in _NARROW:
        return 0.45
    if ch in "1Iijl":
        return 0.6
    if _kind(ch) == "han" or unicodedata.east_asian_width(ch) in "WF":
        return 1.8
    return 1.0


def _box_spread(steps: list[float]) -> float:
    """How far characters cut by their ink may lie from their OCR boxes, as a
    share of the line height. In small print the boxes are coarse, and digits
    that come out evenly spaced (``steps``, pixels) say more than they do."""
    even = len(steps) >= 3 and max(steps) - min(steps) <= 1.5
    return 0.5 if even else SPLIT_BOX_SPREAD


def _extent_rows(ink: np.ndarray, cols: tuple[float, float]) -> int:
    """Height of the ink in some columns."""
    rows = np.nonzero(ink[:, int(cols[0]):int(math.ceil(cols[1]))].any(axis=1))[0]
    return int(rows[-1] - rows[0] + 1) if len(rows) else 0


def _merge_broken(runs: list[list[int]], boxes) -> list[list[int]]:
    """More ink runs than characters: some glyphs are in pieces (hairlines, a
    Han character in two halves). The closest pieces are joined; where other
    pairs are about as close (digits set tight), the OCR boxes decide."""
    n = len(boxes)
    while len(runs) > n + 3:
        k = int(np.argmin([b[0] - a[1] for a, b in zip(runs, runs[1:])]))
        runs = [*runs[:k], [runs[k][0], runs[k + 1][1]], *runs[k + 2:]]
    if len(runs) <= n:
        return runs
    gaps = [b[0] - a[1] for a, b in zip(runs, runs[1:])]
    extra = len(runs) - n
    limit = sorted(gaps)[extra - 1] + 1

    def joined(pairs) -> list[list[int]]:
        out = [list(runs[0])]
        for m, r in enumerate(runs[1:]):
            if m in pairs:
                out[-1][1] = r[1]
            else:
                out.append(list(r))
        return out

    def misfit(cand) -> float:
        d = np.array([(r[0] + r[1] - b[0] - b[2]) / 2 for r, b in zip(cand, boxes)])
        return float(np.abs(d - np.median(d)).sum())

    near = [m for m, g in enumerate(gaps) if g <= limit]
    if math.comb(len(near), extra) > 500:
        near = sorted(near, key=lambda m: gaps[m])[:extra]
    return min((joined(set(c)) for c in itertools.combinations(near, extra)), key=misfit)


def _split_touching(runs: list[list[int]], token: str, colsum: np.ndarray,
                    mids: list[float], line_h: float) -> list[list[int]] | None:
    """More characters than ink runs: some glyphs touch (a comma against the
    digit before it in a bitmap face). Which runs hold several characters is
    told by their widths against what each character should measure, and by the
    OCR box centres (``mids``; up to half a character off), not by which run is
    widest (a Han character is wider than "2,"). Each such run is then cut at its thinnest column near where the characters' widths put the
    boundaries. None when that cannot be done, or when the result contradicts
    the OCR boxes: the caller then goes by the fitted line."""
    found = []
    for wide in (1.8, 1.0) if any(c in _WIDE for c in token) else (1.0,):
        w = [wide if c in _WIDE else _ink_weight_of(c) for c in token]
        res = _split_by_widths(runs, w, colsum, mids, line_h)
        if res is not None:
            found.append(res)
    return min(found, key=lambda v: v[0])[1] if found else None


def _split_by_widths(runs: list[list[int]], w: list[float], colsum: np.ndarray, mids: list[float],
                     line_h: float) -> tuple[float, list[list[int]]] | None:
    """``_split_touching`` for characters of relative widths ``w``: how badly
    the runs fit them, and the extents."""
    n, m = len(w), len(runs)
    widths = [float(b - a) for a, b in runs]
    unit = sum(widths) / sum(w)
    pre = [0.0]
    for x in w:
        pre.append(pre[-1] + x)
    inf = float("inf")
    # how far each character's box centre lies outside each run
    away = [[max(a - x, x - b, 0.0) / unit for x in mids] for a, b in runs]
    # best[r][c]: least mismatch giving the first c characters to the first r runs
    best = [[inf] * (n + 1) for _ in range(m + 1)]
    back = [[0] * (n + 1) for _ in range(m + 1)]
    best[0][0] = 0.0
    for r in range(1, m + 1):
        for c in range(r, n - (m - r) + 1):
            for c0 in range(r - 1, c):
                if best[r - 1][c0] == inf:
                    continue
                cost = best[r - 1][c0] + abs(widths[r - 1] / unit - (pre[c] - pre[c0])) + sum(away[r - 1][c0:c])
                if cost < best[r][c]:
                    best[r][c], back[r][c] = cost, c0
    if best[m][n] == inf:
        return None
    groups, c = [], n
    for r in range(m, 0, -1):
        groups.append((back[r][c], c))
        c = back[r][c]
    groups.reverse()
    out: list[list[int]] = []
    for (a, b), (c0, c1) in zip(runs, groups):
        if c1 - c0 == 1:
            out.append([a, b])
            continue
        total, cuts, lo = pre[c1] - pre[c0], [], a
        for c in range(c0 + 1, c1):
            want = a + (b - a) * (pre[c] - pre[c0]) / total
            # searched within the two characters it parts, however long the run;
            # digits alone stand at a fixed pitch, so their cuts hardly move (a
            # hollow 0 is as thin in the middle as between two digits)
            loose = 0.4 if any(v != 1.0 for v in w[c0:c1]) else 0.15
            win = max(1, int(loose * (b - a) / total * min(w[c - 1], w[c]) + 0.5))
            l, h = max(lo + 2, int(want) - win), min(b - 2, int(want) + win + 1)
            if h <= l:
                return None
            cut = l + int(np.argmin(colsum[l:h]))
            cuts.append(cut)
            lo = cut
        edges = [a, *cuts, b]
        if any(y - x < 2 for x, y in zip(edges, edges[1:])):
            return None
        out.extend([x, y] for x, y in zip(edges, edges[1:]))
    # boxes can all be off one way, not one character against the others
    centre = [(a + b) / 2 for a, b in out]
    steps = [centre[k + 1] - centre[k] for k in range(n - 1) if w[k] == w[k + 1] == 1.0]
    off = np.array(centre) - np.array(mids)
    if np.abs(off - np.median(off)).max() > _box_spread(steps) * line_h:
        return None
    # of two ways to share out the ink, the one that spaces the digits evenly
    uneven = (max(steps) - min(steps)) / unit if steps else 0.0
    return best[m][n] + uneven, out


FAR_FROM_READ = 0.7  # line heights from where a character was read to its ink


def _inked_boxes(colsum: np.ndarray, boxes, text: str, line_h: float) -> dict[int, tuple[float, float]]:
    """The characters whose OCR box already is the columns of their ink
    (``ocr.char_boxes``): it begins and ends with ink, beside a blank or thin
    column or the next character's box. Told from the ink itself, so the looser
    boxes of an older reading are not taken for these."""
    W = len(colsum)
    tol = max(2, int(round(0.06 * line_h)))
    out: dict[int, tuple[float, float]] = {}

    def edge(x: float, step: int) -> int | None:
        """The first inked column from outside, near ``x``: at a blank, else at the thinnest column."""
        near = [c for c in range(int(round(x)) - tol, int(round(x)) + tol + 1) if 0 <= c < W and colsum[c] > 0]
        clear = [c for c in near if not 0 <= c - step < W or colsum[c - step] == 0]
        if clear:
            return min(clear, key=lambda c: abs(c - x))
        return min(near, key=lambda c: (colsum[c], abs(c - x)), default=None)

    for i, ch in enumerate(text):
        if ch.isspace() or ch in _WIDE or _kind(ch) == "han":
            continue
        a, b = edge(boxes[i][0], 1), edge(boxes[i][2] - 1, -1)
        if a is None or b is None or b < a:
            continue
        inside = colsum[a:b + 1]
        thin = 0.6 * inside.max()
        if (a and colsum[a - 1] > 0 and inside[0] > thin) or (b + 1 < W and colsum[b + 1] > 0 and inside[-1] > thin):
            continue  # cut through a stroke
        out[i] = float(a), float(b + 1)
    return out


def _own_boxes(inked: dict, boxes, text: str, i: int, j: int, line_h: float,
               colsum: np.ndarray) -> dict[int, tuple[float, float]] | None:
    """The columns of the characters ``i`` to ``j`` (a token) by their OCR boxes,
    when these are the ink's (``_inked_boxes``) but for a few: a pale point, a
    letter with a speck beside it. None when they are not."""
    if sum(k in inked for k in range(i, j)) < 0.75 * (j - i):
        return None
    W, far = len(colsum), max(2, int(round(0.12 * line_h)))
    at = [inked.get(k) or (float(boxes[k][0]), float(boxes[k][2])) for k in range(i, j)]
    edges = [_blank_beside(colsum, int(at[0][0]), -1, far)]
    for (a0, b0), (a1, b1) in zip(at, at[1:]):
        if b0 - a1 > far:
            return None
        # they part at the blank between them, or where the ink is thinnest: what is
        # left out of both stays behind when they go
        mid = (b0 + a1) / 2
        lo = int(max(edges[-1] + 2, a0 + 1, min(b0, a1) - far))
        hi = int(min(b1 - 1, max(b0, a1) + far, W - 1))
        if hi <= lo:
            return None
        edges.append(min(range(lo, hi + 1), key=lambda x: (colsum[x], abs(x - mid))))
    edges.append(_blank_beside(colsum, int(math.ceil(at[-1][1])), 1, far))
    # boxes half a character off cut one character after the other in two: an ink that
    # stands by itself, less wide than the two that would share it
    halved = 0
    for (a0, b0), (a1, b1), x in zip(at, at[1:], edges[1:]):
        lo = hi = x
        while lo > 0 and colsum[lo - 1] > 0:
            lo -= 1
        while hi < W and colsum[hi] > 0:
            hi += 1
        halved += lo < x < hi and hi - lo < 0.75 * (b0 - a0 + b1 - a1)
    if halved > 0.25 * (j - i):
        return None
    out = {}
    for k, (a, b) in enumerate(zip(edges, edges[1:]), i):
        on = np.nonzero(colsum[a:b])[0]
        if not len(on):
            return None
        out[k] = float(a + on[0]), float(a + on[-1] + 1)
    return out if _even_digits(text[i:j], [b - a for a, b in out.values()]) else None


def _blank_beside(colsum: np.ndarray, x: int, step: int, far: int) -> int:
    """The first blank column from ``x`` outwards, or as far as that may be."""
    x = min(max(x, 0), len(colsum))
    for _ in range(far):
        y = x - 1 if step < 0 else x
        if not 0 <= y < len(colsum) or colsum[y] == 0:
            break
        x += step
    return x


def _even_digits(token: str, widths: list[float]) -> bool:
    """Digits but the 1 are about as wide in any face: half a hollow 0 is not one."""
    w = [v for c, v in zip(token, widths) if c.isdigit() and c != "1"]
    return not w or all(0.65 <= v / float(np.median(w)) <= 1.8 for v in w)  # (wider with a mark not read)


def _token_boxes(ink: np.ndarray, boxes, text: str, changed: list[int], band: tuple[int, int],
                 line_h: float) -> dict[int, tuple[float, float]] | None:
    """Per-character column extents, from the ink, for the tokens (runs of
    characters between spaces) that hold the changed characters. OCR boxes come
    from CTC frames and drift by up to half a character on Latin text (a
    phone number's 8 sat on its ')'), so each token's ink is cut into column
    runs and assigned left to right: the widest run is split at its thinnest
    column while there are fewer runs than characters, and the closest runs
    merged while there are more. None when a token cannot be segmented."""
    H, W = ink.shape
    clean = cv2.bitwise_and(ink, cv2.bitwise_not(inpaint.rules(ink, line_h)))[band[0]:band[1]] > 0
    colsum = clean.sum(axis=0)
    inked = _inked_boxes(colsum, boxes, text, line_h)
    out: dict[int, tuple[float, float]] = {}
    i = 0
    while i < len(text):
        if text[i].isspace():
            i += 1
            continue
        j = i
        while j < len(text) and not text[j].isspace():
            j += 1
        own = _own_boxes(inked, boxes, text, i, j, line_h, colsum) \
            if any(i <= k < j for k in changed) else None
        if own is not None:
            out.update(own)
        elif any(i <= k < j for k in changed):
            # the token's extent: from the blank gap before its first box to the one after its last
            gap = max(2, int(0.25 * line_h))
            lo, hi = int(boxes[i][0]), int(np.ceil(boxes[j - 1][2]))

            def blank_run_at(x: int, step: int) -> int:
                run = 0
                while 0 <= x < W:
                    run = run + 1 if colsum[x] == 0 else 0
                    if run >= gap:
                        return x - step * (run - 1)
                    x += step
                return max(0, min(W - 1, x - step))

            lo = blank_run_at(min(W - 1, max(0, lo + int(0.3 * line_h))), -1)
            hi = blank_run_at(min(W - 1, max(0, hi - int(0.3 * line_h))), 1)
            runs, start = [], None
            for x in range(lo, hi + 1):
                on = x < W and colsum[x] > 0
                if on and start is None:
                    start = x
                elif not on and start is not None:
                    runs.append([start, x])
                    start = None
            n = j - i
            if len(runs) > n:
                runs = _merge_broken(runs, boxes[i:j])
            if runs and len(runs) < n:  # glyphs touching: split the runs that hold several characters
                runs = _split_touching(runs, text[i:j], colsum,
                                       [(b[0] + b[2]) / 2 for b in boxes[i:j]], line_h)
                if runs is None:
                    return None
            if len(runs) != n:
                return None
            if any(abs((runs[k - i][0] + runs[k - i][1] - boxes[k][0] - boxes[k][2]) / 2) > FAR_FROM_READ * line_h
                   for k in changed if i <= k < j):
                return None  # another character than the one that was read there
            for k, (a, b) in enumerate(runs):
                out[i + k] = (float(a), float(b))
        i = j
    return out


def _slot_boxes(ink: np.ndarray, boxes, text: str, changed: list[int], band: tuple[int, int],
                line_h: float) -> dict[int, tuple[float, float]] | None:
    """``_token_boxes`` where a word cannot be cut into all its letters (they run together on
    a fax): the changed characters alone, when each one's own box is on its ink."""
    clean = cv2.bitwise_and(ink, cv2.bitwise_not(inpaint.rules(ink, line_h)))[band[0]:band[1]] > 0
    inked = _inked_boxes(clean.sum(axis=0), boxes, text, line_h)
    if any(k not in inked for k in changed):
        return None
    return {k: inked[k] for k in changed}


def _touching_points(ink: np.ndarray, boxes, text: str, changed: set[int], band: tuple[int, int], line_h: float):
    """Arguments for ``_ownership`` after ``ink``. A comma or point that goes
    away may touch a digit that stays: as one piece of ink it would be kept
    with the digit, so their columns are read from the ink."""
    points = [i for i in changed if text[i] in _NARROW]
    exact: dict[int, tuple[float, float]] = {}
    if points:
        seg = _token_boxes(ink, boxes, text, points, band, line_h) or {}
        near = {i for k in points for i in (k - 1, k, k + 1)}
        mid = lambda b: (b[0] + b[2]) / 2  # noqa: E731
        if all(abs((seg[k][0] + seg[k][1]) / 2 - mid(boxes[k])) < 0.35 * line_h for k in points if k in seg):
            exact = {i: v for i, v in seg.items() if i in near and _kind(text[i]) != "han"}
    boxes = [(exact[i][0], b[1], exact[i][1], b[3]) if i in exact else b for i, b in enumerate(boxes)]
    return boxes, text, changed, band, line_h, exact


def _han_ink_offsets(ink, line_region, geo: LineGeometry, text: str, drawn, p: RenderParams, o, off, line_h: float,
                     idx, about: dict[int, float], boxed: list[float]) -> dict[int, float]:
    """How far the ink of each Han character lies from where the fit draws that
    character, for those whose ink stands clear of the characters beside it.
    ``about`` (read with its neighbours) or its own box (``boxed``) must say
    nearly the same: after a wide blank ("第 10 頁") the neighbours do not."""
    ys = np.nonzero(line_region.any(axis=1))[0]
    if not len(ys):
        return {}
    clean = cv2.bitwise_and(ink, cv2.bitwise_not(inpaint.rules(ink, line_h)))[ys.min():ys.max() + 1] > 0
    W = clean.shape[1]
    mids = [(b[0] + b[2]) / 2 - off[0] for _, b, _ in geo.chars]
    out = {}
    for i in idx:
        lo = (mids[i - 1] + mids[i]) / 2 if i else mids[i] - 0.6 * line_h
        hi = (mids[i] + mids[i + 1]) / 2 if i + 1 < len(mids) else mids[i] + 0.6 * line_h
        blank = [x for x in range(max(0, int(lo - 0.2 * line_h)), min(W, int(hi + 0.2 * line_h) + 1))
                 if not clean[:, x].any()]
        before = [x for x in blank if abs(x - lo) <= 0.2 * line_h]
        after = [x for x in blank if abs(x - hi) <= 0.2 * line_h]
        if not before or not after:
            continue
        a, b = min(before, key=lambda x: abs(x - lo)), min(after, key=lambda x: abs(x - hi))
        cols = np.nonzero(clean[:, a:b].any(axis=0))[0]
        r = render(text[i], p)
        want = np.nonzero(_solid(r.coverage).any(axis=0))[0]
        if not len(cols) or not len(want) or not 0.75 < (cols[-1] - cols[0] + 1) / (want[-1] - want[0] + 1) < 1.33:
            continue  # part of a character, or two
        at = _pen(o, drawn.char_x[i], p.rotation_deg)[0] - r.origin[0] + (want[0] + want[-1] + 1) / 2
        d = a + (cols[0] + cols[-1] + 1) / 2 - at
        if min(abs(d - about.get(i, d)), abs(d - boxed[i])) < 0.3 * line_h:
            out[i] = float(d)
    return out


def _han_drift(text: str, offsets: list[float]) -> dict[int, float]:
    """How far each Han character's box is from its fitted place, read with its
    neighbours: one box is a few pixels off either way, the drift of a fit is
    steady along the line. Medians, so that a jump (the blank before the next
    table cell) among the neighbours does not count."""
    han = [i for i, c in enumerate(text) if _kind(c) == "han"]
    out = {}
    for i in han:
        near = sorted(han, key=lambda k: (abs(k - i), k))[:5]
        slopes = [(offsets[b] - offsets[a]) / (b - a) for a in near for b in near if a < b]
        slope = float(np.median(slopes)) if slopes else 0.0
        out[i] = float(np.median([offsets[k] + slope * (i - k) for k in near]))
    return out


def digit_aspect_error(crop: np.ndarray, text: str, chars, p: RenderParams) -> tuple[float, int]:
    """How well a fitted face's digit shapes match the line's reliable digits.

    The whole-line font fit can prefer a serif face because its Han glyphs fit
    slightly better, even when the printed digits are wide sans figures. Compare
    rendered digit aspect ratios with ink-separated source digits, ignoring OCR
    boxes whose ink segmentation captured only a fragment.
    """
    if len(chars) != len(text):
        return float("inf"), 0
    boxes = [tuple(b) for _ch, b in chars]
    heights = [float(b[3] - b[1]) for b in boxes if b[3] > b[1]]
    if not heights:
        return float("inf"), 0
    line_h = float(np.median(heights))
    ys = [v for b in boxes for v in (b[1], b[3])]
    band = (max(0, int(math.floor(min(ys)))), min(crop.shape[0], int(math.ceil(max(ys)))))
    if band[1] <= band[0]:
        return float("inf"), 0
    ink = _ink(crop)
    clean = cv2.bitwise_and(ink, cv2.bitwise_not(inpaint.rules(ink, line_h)))
    seg = _token_boxes(clean, boxes, text, list(range(len(text))), band, line_h)
    if seg is None:
        return float("inf"), 0

    errors = []
    for i, ch in enumerate(text):
        if not ch.isdigit() or i not in seg:
            continue
        a, b = seg[i]
        box_width = max(1.0, boxes[i][2] - boxes[i][0])
        if b - a < max(2.0, 0.4 * box_width):
            continue  # uncertain OCR/segmentation: not evidence about this face
        source = clean[band[0]:band[1], max(0, int(a)):min(clean.shape[1], int(math.ceil(b)))] > 0
        sr, sc = np.nonzero(source)
        if not len(sr) or not len(sc):
            continue
        source_aspect = (sc[-1] - sc[0] + 1) / (sr[-1] - sr[0] + 1)
        candidate = render(ch, p).coverage > 0.5
        cr, cc = np.nonzero(candidate)
        if not len(cr) or not len(cc):
            continue
        candidate_aspect = (cc[-1] - cc[0] + 1) / (cr[-1] - cr[0] + 1)
        errors.append(abs(math.log(max(candidate_aspect, 1e-6) / max(source_aspect, 1e-6))))
    return (float(np.median(errors)), len(errors)) if errors else (float("inf"), 0)


def _other_lines(ink: np.ndarray, band: tuple[int, int], line_h: float) -> np.ndarray:
    """The ink in the rows of a line (``band``) that is not the line's: on faxes the lines
    stand so close that the feet of one are in the box of the next. A piece that comes from
    outside and stays at the edge (not a dot, which may be the line's own), or a stretch of
    a rule there, too broken to be taken for one."""
    tall = band[1] - band[0]
    n, labels, stats, _ = cv2.connectedComponentsWithStats((ink > 0).astype(np.uint8), connectivity=8)
    theirs = np.zeros(n, bool)
    for k in range(1, n):
        _x, top, w, h, _area = stats[k]
        above, below = band[0] + 0.2 * tall - (top + h / 2), top + h / 2 - (band[1] - 0.2 * tall)
        if h >= 0.25 * line_h:
            theirs[k] = (above > 0 and top < band[0] and top + h < band[0] + 0.45 * tall
                         or below > 0 and top + h > band[1] and top > band[1] - 0.45 * tall)
        else:
            theirs[k] = max(above, below) > 0 and w >= 1.2 * line_h
    out = theirs[labels]
    # a letter of the next line that touches one of this: parted where the letters beside it end
    whole = [k for k in range(1, n) if stats[k][3] >= 0.4 * line_h
             and stats[k][1] >= band[0] and stats[k][1] + stats[k][3] <= band[1]]
    for k in range(1, n):
        x, top, w, h, _area = stats[k]
        over, under = band[0] - top, top + h - band[1]
        if theirs[k] or max(over, under) < 0.1 * line_h or len(whole) < 3:
            continue
        near = sorted(whole, key=lambda j: abs(stats[j][0] + stats[j][2] / 2 - x - w / 2))[:4]
        rows = np.zeros(len(ink), bool)
        if over >= 0.1 * line_h:
            rows[:min(stats[j][1] for j in near)] = True
        if under >= 0.1 * line_h:
            rows[max(stats[j][1] + stats[j][3] for j in near):] = True
        out |= (labels == k) & rows[:, None]
    return out


def _ownership(ink: np.ndarray, boxes, text: str, changed: set[int], band: tuple[int, int],
               line_h: float, exact=()) -> tuple[np.ndarray, np.ndarray]:
    """Which ink is the changed characters' (to erase) and which the others'
    (to keep). OCR boxes overlap at their edges, so ink is assigned by pieces:
    each connected piece goes to the character whose box centre is nearest; a
    piece reaching over several centres (glyphs blurred together) is split at
    the midpoints between them."""
    H, W = ink.shape
    clean = cv2.bitwise_and(ink, cv2.bitwise_not(inpaint.rules(ink, line_h)))
    others = _other_lines(clean, band, line_h)
    clean[:band[0]] = 0
    clean[band[1]:] = 0
    clean[others] = 0
    solid = [i for i in range(len(text)) if not text[i].isspace()]
    centres = np.array([(boxes[i][0] + boxes[i][2]) / 2 for i in solid], np.float32)
    owner_of_col = np.array([solid[int(np.argmin(np.abs(centres - x)))] for x in range(W)]) if solid else None
    for i in exact:  # columns read from the ink: a narrow neighbour (a point) must not claim into them
        if owner_of_col is not None:
            owner_of_col[max(0, int(boxes[i][0])):max(0, int(math.ceil(boxes[i][2])))] = i
    region = np.zeros((H, W), np.uint8)
    keep = np.where(others, 255, 0).astype(np.uint8)
    keep[:band[0]] = 0  # (the rest of them is only not to be erased: paper is copied from between them)
    keep[band[1]:] = 0
    if owner_of_col is None:
        return region, keep
    n, labels, stats, cent = cv2.connectedComponentsWithStats((clean > 0).astype(np.uint8), connectivity=8)
    changed_col = np.array([owner_of_col[x] in changed for x in range(W)])
    # Ink beside the line's first and last boxes is another line's (OCR reads
    # 「如」 and 「《…》」 as two lines): it is nobody's here, so it is kept. The
    # nearest box would claim it, and a glyph drawn off-centre in its cell (《)
    # puts its cell edge on the neighbour.
    line_x0 = min(boxes[i][0] for i in solid)
    line_x1 = max(boxes[i][2] for i in solid)
    for k in range(1, n):
        x, _, w, _, _ = stats[k]
        inside = [c for c in centres if x <= c < x + w]
        mask = labels == k
        if not inside and not line_x0 <= cent[k][0] <= line_x1:
            keep[mask] = 255
        elif len(inside) <= 1:
            mine = owner_of_col[int(np.clip(round(cent[k][0]), 0, W - 1))] in changed
            (region if mine else keep)[mask] = 255
        else:
            cols = np.broadcast_to(changed_col, (H, W))
            region[mask & cols] = 255
            keep[mask & ~cols] = 255
    region = cv2.dilate(region, _margin(3))
    region = cv2.bitwise_and(region, cv2.bitwise_not(keep))
    region[others] = 0
    return region, keep


def _apply_slots(pixels, crop, ink, line_region, geo: LineGeometry, old_text: str, new_text: str,
                 slots: list[int], p: RenderParams, o, off, bounds, line_h: float, use_bank: bool, dry_run: bool,
                 ink_threshold: float, ink_inverted: bool,
                 donors: dict | None = None, ignore_stamp: bool = False, digit_faces=None):
    x0, y0, x1, y1 = bounds
    boxes = [tuple(v - (off[k % 2]) for k, v in enumerate(b)) for _, b, _ in geo.chars]
    H, W = crop.shape[:2]
    ys = np.nonzero(line_region.any(axis=1))[0]
    band = (int(ys.min()), int(ys.max()) + 1) if len(ys) else (0, H)
    seg = _token_boxes(ink, boxes, old_text, slots, band, line_h) \
        or _slot_boxes(ink, boxes, old_text, slots, band, line_h)
    if seg is None:
        return None  # cannot tell the glyphs apart: the caller places by the fitted line instead
    if not _slot_segments_reliable(old_text, boxes, slots, seg):
        return None  # a fragment-sized slot cannot locate a digit; redraw the span instead
    boxes = [(seg[i][0], b[1], seg[i][1], b[3]) if i in seg else b for i, b in enumerate(boxes)]
    region, keep = _ownership(ink, boxes, old_text, set(slots), band, line_h, exact=seg)
    if not ignore_stamp and _under_stamp(crop, region | _cells(boxes, slots, band, crop.shape), _line_ink_color(crop, ink, line_region),
                    _paper(crop, ink, line_region)):
        return RasterOutcome("stamp", "the text to change lies under a stamp or seal"), None
    seed = zlib.crc32(f"{geo.quad}|{old_text}|{new_text}".encode())
    try:
        interrupt.check()
        cleaned = _erase_with_context(pixels, crop, region, ink, line_h, seed, keep, off,
                                      ink_threshold, ink_inverted)
    except inpaint.ComplexBackground as e:
        return RasterOutcome("complex_background", str(e)), None
    if dry_run:
        return RasterOutcome("ok", bbox=(x0, y0, x1, y1)), None
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    bg_lum = float(np.median(gray[(ink == 0) & (line_region > 0)])) if ((ink == 0) & (line_region > 0)).any() else 255.0
    printed = _printed_tones(crop, x0, y0)
    tones = cv2.cvtColor(printed, cv2.COLOR_BGR2GRAY)
    bank = _bank(crop, ink, geo, old_text, p, o, off, p.color, bg_lum) if use_bank else {}
    inked = ink  # rules and all: they are not part of the paper
    # glyph measurements must not see table rules or underlines running through the line
    ink = cv2.bitwise_and(ink, cv2.bitwise_not(cv2.dilate(inpaint.rules(ink, line_h), np.ones((3, 3), np.uint8))))
    # Measured here rather than taken from the fit: the fit is of the whole line
    # with what may be a substitute font, and on a short line its colour, blur
    # and angle drift to make up for the font. The old glyphs themselves say.
    q0 = geo.quad
    angle = math.degrees(math.atan2(-(q0[1][1] - q0[0][1]), q0[1][0] - q0[0][0]))
    rot = p.rotation_deg if abs(p.rotation_deg - angle) <= 0.5 else angle
    slot_ink = np.zeros((H, W), bool)
    for i in slots:
        b = boxes[i]
        slot_ink[band[0]:band[1], max(0, int(b[0])):min(W, int(np.ceil(b[2])))] = True
    slot_ink &= ink > 0
    level = _ink_level(bg_lum, ink_threshold, p.color)
    color_t, blur = p.color, p.blur_sigma
    if slot_ink.sum() >= 20:
        g = gray[slot_ink].astype(np.float32)
        dark = g <= np.percentile(g, 30) if bg_lum > g.mean() else g >= np.percentile(g, 70)
        color_t = tuple(int(v) for v in np.median(printed[slot_ink][dark], axis=0))
        blur = _local_blur(gray, slot_ink, abs(bg_lum - float(np.mean(color_t))))
    p = p.with_(color=color_t, blur_sigma=blur, rotation_deg=rot)
    tan = math.tan(math.radians(rot))
    inkpen = Ink(crop, ink, cv2.dilate(line_region, np.ones((int(line_h) | 1, int(line_h) | 1), np.uint8)), seed + 1,
                 blur=p.blur_sigma)
    # How the line's own glyphs compare with the fitted font, by kind: their ink
    # height and width over the rendering's. A substitute font (the original not
    # installed) has other proportions; the new glyphs take the line's.
    ratios: dict[str, tuple[list[float], list[float]]] = {}
    kind_h: dict[str, list[float]] = {}  # the line's own ink heights by kind
    for i, ch in enumerate(old_text):
        k = _kind(ch)
        if not k:
            continue
        b = boxes[i]
        bx0, bx1 = max(0, int(np.floor(b[0]))), min(W, int(np.ceil(b[2])))
        sub = ink[band[0]:band[1], bx0:bx1] > 0
        rr, cc = np.nonzero(sub.any(axis=1))[0], np.nonzero(sub.any(axis=0))[0]
        if len(rr):
            kind_h.setdefault(k, []).append(float(rr[-1] - rr[0] + 1))
        g = _solid(render(ch, p).coverage, level)
        gr, gc = np.nonzero(g.any(axis=1))[0], np.nonzero(g.any(axis=0))[0]
        if not (len(rr) and len(cc) and len(gr) and len(gc)):
            continue
        hs, ws = ratios.setdefault(k, ([], []))
        hs.append((rr[-1] - rr[0] + 1) / (gr[-1] - gr[0] + 1))
        if gc[-1] - gc[0] + 1 >= 0.35 * (gr[-1] - gr[0] + 1):  # not a stem (1, l): its width says little
            ws.append((cc[-1] - cc[0] + 1) / (gc[-1] - gc[0] + 1))

    def fit_is_off(k: str) -> bool:
        """The line's glyphs agree that the fitted size is more than 2x off:
        place new glyphs by the old glyphs' ink, not by the fit."""
        hs = ratios.get(k, ([], []))[0]
        if len(hs) < 3:
            return False
        ky = float(np.median(hs))
        return (np.percentile(hs, 75) - np.percentile(hs, 25)) <= CALIBRATION_SPREAD * ky and not 0.5 < ky < 2.0

    def calibrated(ch: str) -> RenderParams:
        hs, ws = ratios.get(_kind(ch), ([], []))
        if len(hs) < 2:
            return p
        ky = float(np.median(hs))
        kx = float(np.median(ws)) if len(ws) >= 2 else ky
        # a short line fitted with a substitute font can be far off; the glyphs
        # say. Beyond 2x either way only when they agree with each other: then
        # the fit is what is wrong (a tilted line between close neighbours can
        # fit at several times the size), not the measurement.
        agree = len(hs) >= 3 and (np.percentile(hs, 75) - np.percentile(hs, 25)) <= CALIBRATION_SPREAD * ky
        limit = (CALIBRATION_FAR, 1 / CALIBRATION_FAR) if agree else (2.0, 0.5)
        if not (limit[1] < ky < limit[0] and limit[1] < kx < limit[0]):
            return p
        return p.with_(size_px=p.size_px * ky, h_scale=p.h_scale * kx / ky)
    # Include the old glyphs being replaced: they are direct evidence of the
    # print weight, even when a short line has no two unchanged characters.
    rendered_old = composite(np.zeros(crop.shape, np.uint8), render(old_text, p),
                             p.with_(color=(255, 255, 255)), o)[:, :, 0]
    weights = {}
    for kind in ("digit", "han"):
        if not any(_kind(c) == kind for c in old_text):
            continue
        area = _kind_region(crop.shape, line_region, boxes, old_text, kind, band, line_h)
        ratio = _ink_weight(gray, area, ink, bg_lum, float(np.mean(color_t)), rendered_old, line_h)
        if (abs(ratio[0] - 1.0) > WEIGHT_TOLERANCE
                or abs(ratio[1] - 1.0) > WEIGHT_TOLERANCE / 2):
            weights[kind] = ratio
    gains: list[float] = []

    def digit_gain() -> float:
        """How much darker the line's own digits are than the same digits drawn
        the way a new one is: at screen resolution a thin outline face comes
        out paler than the bitmap print beside it. Small differences are left."""
        if not gains:
            contrast = abs(bg_lum - float(np.mean(p.color)))
            found = []
            for k, (a_, b_) in seg.items():
                if not old_text[k].isdigit() or contrast < 40:
                    continue
                own = cv2.dilate(ink[band[0]:band[1], int(a_):int(math.ceil(b_))], np.ones((3, 3), np.uint8)) > 0
                cell = gray[band[0]:band[1], int(a_):int(math.ceil(b_))].astype(np.float32)
                mass = float((np.clip(abs(bg_lum - cell) / contrast, 0, 1) * own).sum())
                cov = render(old_text[k], calibrated(old_text[k])).coverage
                if weights.get("digit") is not None:
                    cov = _match_weight(cov, *weights["digit"])
                drawn_mass = float(cov.sum())
                if mass > 0 and drawn_mass > 0:
                    found.append(mass / drawn_mass)
            g = float(np.clip(np.median(found), 1.0, DIGIT_GAIN_MAX)) if len(found) >= 3 else 1.0
            gains.append(g if g > 1.1 else 1.0)
        return gains[0]

    out = cleaned
    banked = 0

    def ink_bottom(r) -> float:  # ink bottom of a rendering, relative to its baseline
        rows = np.nonzero(_solid(r.coverage, level).any(axis=1))[0]
        return (rows[-1] + 1 if len(rows) else r.coverage.shape[0]) - r.origin[1]

    def ink_cx(r) -> float:  # ink centre of a rendering, relative to its pen origin
        cols = np.nonzero(_solid(r.coverage, level).any(axis=0))[0]
        return ((cols[0] + cols[-1] + 1) / 2 if len(cols) else r.coverage.shape[1] / 2) - r.origin[0]

    bottoms = {}  # the lowest ink row of each digit the ink told apart
    for k, (a_, b_) in seg.items():
        rows_ = np.nonzero(ink[band[0]:band[1], int(a_):int(math.ceil(b_))].any(axis=1))[0]
        if old_text[k].isdigit() and len(rows_):
            bottoms[k] = (a_ + b_) / 2, band[0] + rows_[-1]
    slope = 0.0
    if len(bottoms) >= 3 and np.ptp([y for _, y in bottoms.values()]) > 1:
        slope = float(np.polyfit(*zip(*bottoms.values()), 1)[0])

    even = _clean_paper(crop, inked, line_region)
    # JPEG noise around small print: its digits can be copied, less what is not stroke
    smooth = even or _clean_paper(crop, inked, line_region, MOVE_PAPER_STD)

    lines: list = []

    def figures():
        """How this line sets its digits, learnt by drawing the ones it has: the
        face, size, width, softness and darkness whose rendering comes closest
        to their pixels, their common baseline and its tilt. One digit's own
        rows say where it stands only to a pixel, and a whole-line fit chooses
        its face by the Han characters. Returns (render a digit, baseline at a
        column), or None when the digits are too few or do not agree."""
        if lines:
            return lines[0]
        lines.append(None)
        contrast = abs(bg_lum - float(np.mean(p.color)))
        if contrast < 40:
            return None
        found = []  # index, source coverage, where it counts, left column, centre, top, bottom, width
        for k, (a_, b_) in seg.items():
            if not old_text[k].isdigit():
                continue
            c0, c1 = max(0, int(a_) - 1), min(W, int(math.ceil(b_)) + 1)
            strokes_ = np.zeros((band[1] - band[0], c1 - c0), np.uint8)
            inner = slice(int(a_) - c0, int(math.ceil(b_)) - c0)
            strokes_[:, inner] = ink[band[0]:band[1], int(a_):int(math.ceil(b_))]
            own = cv2.dilate(strokes_, np.ones((3, 3), np.uint8)) > 0
            cover = np.abs(bg_lum - gray[band[0]:band[1], c0:c1].astype(np.float32)) / contrast * own
            counts = own | (inked[band[0]:band[1], c0:c1] == 0)  # not a neighbour's ink, nor a rule
            e, w_ = _extent(cover), _extent(cover.T)
            if e is not None and w_ is not None:
                # its own width only where blank columns part it from both neighbours
                apart = not any(0 <= x < W and (ink[band[0]:band[1], x] > 0).any()
                                for x in (int(a_) - 1, int(math.ceil(b_))))
                found.append((k, cover, counts, c0, c0 + (w_[0] + w_[1]) / 2, band[0] + e[0], band[0] + e[1],
                              w_[1] - w_[0] if apart else None))
        if len(found) < 3:
            return None
        # a 7 or a 1 ends in a stem or a flag paler than its bar: the others say where the rows are
        sure = [n for n, f in enumerate(found) if old_text[f[0]] not in "17"]
        if len(sure) < 3:
            sure = list(range(len(found)))
        xs = np.array([f[4] for f in found])
        mids = np.array([(f[5] + f[6]) / 2 for f in found])
        lean = -tan
        if len(found) >= 4 and np.ptp(xs) > 2 * line_h:
            # the digits themselves: the OCR box of a short line tilts by itself
            lean = float(np.median([(mids[v] - mids[u]) / (xs[v] - xs[u])
                                    for u in range(len(xs)) for v in range(u + 1, len(xs)) if xs[v] != xs[u]]))
        tilt = -math.degrees(math.atan(lean))

        def as_fitted(cov: np.ndarray) -> np.ndarray:
            if weights.get("digit") is not None:
                cov = _match_weight(cov, *weights["digit"])
            return np.clip(cov * digit_gain(), 0, 1)

        def attempt(face: FaceRef):
            """(error, params, baseline offset, finish) of the best rendering in one face."""
            own_face = face == p.face
            q_ = calibrated("0") if own_face else p.with_(face=face, variations=(), skew_deg=0.0)
            q_ = q_.with_(rotation_deg=tilt)
            for _ in range(2):
                drawn_ = [render(old_text[f[0]], q_) for f in found]
                es = [(_extent(r_.coverage), _extent(r_.coverage.T)) for r_ in drawn_]
                if any(e is None or w_ is None for e, w_ in es):
                    return None
                sy = float(np.median([(found[n][6] - found[n][5]) / max(es[n][0][1] - es[n][0][0], 1.0) for n in sure]))
                wide = [f[7] / max(w_[1] - w_[0], 0.5) for f, (_, w_) in zip(found, es)
                        if f[7] is not None and old_text[f[0]] != "1"]
                if len(wide) < 2 and not own_face:
                    return None  # nothing says how wide another face's digits should be
                sx = float(np.median(wide)) if len(wide) >= 2 else 1.0
                if not (0.5 < sy < 2 and 0.5 < sx / sy < 1.8):
                    return None
                if own_face:
                    sx = 1.0 if 0.9 < sx < 1.1 else sx  # the fit has the widths already, but for a rounding
                q_ = q_.with_(size_px=q_.size_px * sy, h_scale=q_.h_scale * sx / sy)
            sharp = [render(old_text[f[0]], q_.with_(blur_sigma=0.0)) for f in found]
            es = [(_extent(r_.coverage), _extent(r_.coverage.T)) for r_ in sharp]
            if any(e is None or w_ is None for e, w_ in es):
                return None
            soft = [render(old_text[f[0]], q_) for f in found]  # as soft as the print, to compare rows with
            offs = np.array([(found[n][5] + found[n][6]) / 2 - lean * found[n][4]
                             - (sum(_extent(soft[n].coverage) or (0, 0)) / 2 - soft[n].origin[1]) for n in sure])
            at0_ = float(np.median(offs))
            if float(np.median(np.abs(offs - at0_))) > 0.05 * line_h:
                return None

            def placed(blur_: float, nudge: float = 0.0):
                for f, r_, (_, w_) in zip(found, sharp, es):
                    cov = r_.coverage
                    if blur_ > 0.05:
                        pad_ = int(3 * blur_ + 2)
                        cov = cv2.GaussianBlur(cv2.copyMakeBorder(cov, pad_, pad_, pad_, pad_, cv2.BORDER_CONSTANT),
                                               (0, 0), blur_)
                    else:
                        pad_ = 0
                    dx = f[4] - f[3] - (w_[0] + w_[1]) / 2 - pad_
                    dy = at0_ + nudge + lean * f[4] - band[0] - r_.origin[1] - pad_
                    yield f, cv2.warpAffine(cov, np.float32([[1, 0, dx], [0, 1, dy]]), f[1].shape[::-1])

            total = sum(float((f[1][f[2]] ** 2).sum()) for f in found) or 1.0
            # the pixels have the last word on where the line stands
            most = round(p.blur_sigma, 2)  # the steepest edges: the print is no softer than this

            def misfit(nudge: float) -> float:
                return sum(float(((f[1][f[2]] - as_fitted(cov)[f[2]]) ** 2).sum()) for f, cov in placed(most, nudge))

            at0_ += min((0.0, -0.25, 0.25, -0.5, 0.5, -0.75, 0.75, -1.0, 1.0), key=misfit)
            trials = []
            for blur_ in sorted({most, *(v for v in (0.0, 0.35, 0.6, 0.9) if v < most)}):
                pairs = [(f[1][f[2]], cov[f[2]], as_fitted(cov)[f[2]] if own_face else None) for f, cov in placed(blur_)]
                if own_face and blur_ == most:
                    # the recipe measured from the whole line keeps a head start
                    trials.append((0.92 * sum(float(((v - g_) ** 2).sum()) for v, _, g_ in pairs) / total,
                                   blur_, as_fitted))
                num = sum(float((v * u).sum()) for v, u, _ in pairs)
                gain = float(np.clip(num / max(sum(float((u * u).sum()) for _, u, _ in pairs), 1e-6), 0.5, 2.5))
                trials.append((sum(float(((v - np.clip(u * gain, 0, 1)) ** 2).sum()) for v, u, _ in pairs) / total,
                               blur_, lambda cov, gain=gain: np.clip(cov * gain, 0, 1)))
            err, blur_, finish = min(trials, key=lambda t: t[0])
            return err, q_.with_(blur_sigma=blur_), at0_, finish

        best = attempt(p.face)
        for face in digit_faces or ():
            if face != p.face:
                other = attempt(face)
                if other is not None and (best is None or other[0] < 0.9 * best[0]):
                    best = other
        if best is None or best[0] > DIGIT_MISFIT_MAX:
            return None
        _, q_, at0, finish = best

        def drawn(ch: str):
            r_ = render(ch, q_)
            return replace(r_, coverage=finish(r_.coverage))

        # print set on the pixel grid (a screenshot) has every digit at the same
        # fraction of a pixel; off it, the same digit comes out different from
        # place to place, and in small print a 5 can look like a 6
        turn = np.exp(2j * np.pi * xs).mean()
        phase = float(np.angle(turn) / (2 * np.pi)) if abs(turn) > 0.5 else None

        def on_grid(x: float) -> float:
            return x if phase is None else round(x - phase) + phase

        lines[0] = drawn, (lambda x: at0 + lean * x), q_, on_grid
        return lines[0]

    def own_copy(out: np.ndarray, i: int, at_x: float, want: float | None,
                 lean: float | None = None) -> np.ndarray | None:
        """The new digit copied from where this line already has it: its own
        pixels, moved along the line, whatever font was fitted. ``lean``: the
        line's own fall, where its digits do not tell."""
        have = [k for k in bottoms if old_text[k] == new_text[i]]
        if not smooth or not have or i not in bottoms or len(bottoms) < 3:
            return None
        k = min(have, key=lambda k_: abs(k_ - i))
        widths = [b_ - a_ for j, (a_, b_) in seg.items() if j in bottoms and old_text[j] != "1"]
        if new_text[i] != "1" and widths and not 0.7 <= (seg[k][1] - seg[k][0]) / np.median(widths) <= 1.4:
            return None  # these columns are not one digit
        c0, c1 = _cell_window(seg, k, line_h, W)
        r0, r1 = max(0, band[0] - 2), min(H, band[1] + 2)
        cell = _ink_gray(crop[r0:r1, c0:c1]).astype(np.float32)
        dark = float(np.percentile(cell, 0.5))  # near the darkest: higher flattens the strokes' cores
        if bg_lum - dark < 40:
            return None
        alpha = np.clip((bg_lum - cell) / (bg_lum - dark), 0, 1)
        alpha[alpha < 0.04] = 0
        if not even:
            alpha[cv2.dilate(ink[r0:r1, c0:c1], np.ones((3, 3), np.uint8)) == 0] = 0
        # only the digit's own rows (and their soft edge): a rule or underline
        # close below is not part of it, and would make it look too tall
        own_rows = np.nonzero(ink[band[0]:band[1], int(seg[k][0]):int(math.ceil(seg[k][1]))].any(axis=1))[0]
        if len(own_rows):
            alpha[:max(0, band[0] + int(own_rows[0]) - 1 - r0)] = 0
            alpha[band[0] + int(own_rows[-1]) + 2 - r0:] = 0
        color = tuple(int(v) for v in np.median(crop[r0:r1, c0:c1][cell <= max(dark, cell.min()) + 2], axis=0))
        cols_ = np.nonzero((alpha > 0.3).any(axis=0))[0]
        if not len(cols_) or not _right_size(alpha > 0.3, want, line_h):
            return None
        ax = int(round(at_x - (cols_[0] + cols_[-1] + 1) / 2))
        ay = r0 + int(round((slope if lean is None else lean) * (bottoms[i][0] - bottoms[k][0])))
        return inkpen.draw_alpha(out, alpha, ax, ay, color, copied=True)

    letters: list = []
    figures_: list = []  # the heights of its digits against the fitted font's, measured as the letters' are
    looks: list = []  # (stroke width, how wide against the fitted font) of the line's letters

    def by_letters():
        """(scale, baseline at x = 0): how the line's own letters and digits stand
        against the fitted font. The line's box is no measure of them: on a fax it
        may hold the feet of the line above, and a letter lent by another line came
        out a third too small. None when they are too few or do not agree."""
        if letters:
            return letters[0]
        letters.append(None)
        clean = ink[band[0]:band[1]] > 0
        cells = []
        for k, (a_, b_) in {**_inked_boxes(clean.sum(axis=0), boxes, old_text, line_h), **seg}.items():
            if _latin(old_text[k]):
                at = slice(int(a_), int(math.ceil(b_)))
                r_ = render(old_text[k], p)
                cells.append((k, a_, b_, clean[:, at] & (line_region[band[0]:band[1], at] > 0), r_, _drawn_height(r_.coverage)))

        def agreed(broken: bool):
            """(how many letters agree, scale, baseline, digits, looks), strokes in pieces
            taken together (a pale print) or not (a pattern of dashes behind the line)."""
            found, digits, look = [], [], []
            for k, a_, b_, cell, r_, tall in cells:
                own = _body_rows(cell, int(round(0.1 * line_h)) if broken else 0)
                if own is None or not tall:
                    continue
                found.append(((own[1] - own[0]) / tall, (a_ + b_) / 2, band[0] + own[1], ink_bottom(r_)))
                if old_text[k].isdigit():
                    digits.append(found[-1][0])
                wide = _drawn_height(r_.coverage.T)
                if wide >= 0.35 * tall:
                    look.append((_stroke_width(cell[own[0]:own[1]]), (b_ - a_) / wide))
            if len(found) < 4:
                return None
            # the size most of them have: of a letter in broken strokes only a piece was measured
            ratio = np.array([f[0] for f in found])

            def like(v: float) -> np.ndarray:
                return np.abs(ratio - v) <= 0.12 * v

            most = max(ratio, key=lambda v: (int(like(v).sum()), -v))
            scale = max((float(np.median(ratio)), float(np.median(ratio[like(most)]))), key=lambda v: int(like(v).sum()))
            close = [f for f, near in zip(found, like(scale)) if near]
            # (a size fitted more than twice too large is believed only when nearly all say so)
            far = 1.0 if len(close) < 0.75 * len(found) else 1.5
            if len(close) < 4 or len(close) < 0.6 * len(found) or not 0.5 / far < scale < 2.0 * far:
                return None
            at0 = np.array([y + x * tan - scale * down for _, x, y, down in close])
            if float(np.median(np.abs(at0 - np.median(at0)))) > 0.06 * line_h:
                return None
            return len(close), scale, float(np.median(at0)), digits, look

        one, other = agreed(False), agreed(True)
        best = other if one is None or (other is not None and other[0] > 1.5 * one[0]) else one
        if best is not None:
            _n, scale, at0, digits, look = best
            figures_.extend(digits)
            looks.extend(look)
            letters[0] = scale, at0
        return letters[0]

    for i in slots:
        ch = new_text[i]
        b = boxes[i]
        # the old glyph's ink centre in the image; its pen origin is that minus
        # where the fitted font puts the ink of that character
        bx0, bx1 = max(0, int(np.floor(b[0]))), min(W, int(np.ceil(b[2])))
        cols = np.nonzero(ink[band[0]:band[1], bx0:bx1].any(axis=0))[0]
        old_cx = bx0 + (cols[0] + cols[-1] + 1) / 2 if len(cols) else (b[0] + b[2]) / 2
        old_r = render(old_text[i], p)
        pen_x = old_cx - ink_cx(old_r)
        centre = None
        if (i in seg and i - 1 in seg and i + 1 in seg and _kind(ch) == "digit" and _kind(old_text[i]) == "digit"
                and old_text[i - 1].isdigit() and old_text[i + 1].isdigit()):  # punctuation beside: gaps are not cells
            # a digit between neighbours: centred in its cell (from the gaps on
            # each side), as tabular figures are; a substitute font's own
            # offsets (a narrow 1) would leave uneven gaps
            centre = ((seg[i - 1][1] + seg[i][0]) / 2 + (seg[i][1] + seg[i + 1][0]) / 2) / 2
        cx = (b[0] + b[2]) / 2
        base_y = o[1] - (cx - o[0]) * tan  # the fitted baseline under this slot
        rows = np.nonzero(ink[band[0]:band[1], bx0:bx1].any(axis=1))[0]
        if len(rows) and _kind(old_text[i]):  # digits and Han: the old glyph's ink bottom says where the baseline is
            from_ink = band[0] + rows[-1] + 1 - ink_bottom(old_r)
            line_ = by_letters() if _latin(ch) and _latin(old_text[i]) else None
            even_y = line_[1] - old_cx * tan if line_ is not None else None
            if abs(from_ink - base_y) <= 0.25 * line_h:  # else the ink is not that glyph's: keep the fitted line
                base_y = from_ink
                # ... nor when all the others stand elsewhere (the heads of the line below)
                if even_y is not None and from_ink - even_y > 0.08 * line_h:
                    base_y = even_y
            elif even_y is not None and abs(base_y - even_y) > 0.12 * line_h:
                # the fit is what is off: the line's box took in the rule printed below it
                base_y = from_ink if abs(from_ink - even_y) <= 0.08 * line_h else even_y
        # how tall the new glyph must come out: as the one it replaces, in the
        # fitted font's proportion between the two. Whatever its source, a
        # glyph that would not is not drawn.
        want, by_line = None, False
        if _kind(ch) == "digit" and _kind(old_text[i]) == "digit":  # one solid body, one common height
            # inside the line's own outline: on close or tilted lines the rows
            # of the box also hold the neighbours' ink
            own_ink = (ink[band[0]:band[1], bx0:bx1] > 0) & (line_region[band[0]:band[1], bx0:bx1] > 0)
            old_h = float(_body_height(own_ink, line_h))
            hs = kind_h.get(_kind(ch), [])
            if len(hs) >= 3 and not 0.8 <= old_h / np.median(hs) <= ONE_HEIGHT:
                old_h = float(np.median(hs))  # the box caught a part of the old glyph, or a pattern behind it
            was, will = (_drawn_height(render(c, p).coverage) for c in (old_text[i], ch))
            if 0.3 * line_h <= old_h <= line_h and was and will:  # else not a measure of one glyph
                want = old_h * will / was
            # digits that are not one height have something else in their boxes (the pattern
            # behind a form): the letters of the line say how large it is printed
            if hs and will and by_letters() is not None:
                even = by_letters()[0] * will
                # ... or the pattern, a rule below, is in all of them
                all_ = float(np.median(hs)) > ONE_HEIGHT * even and np.median(figures_ or [9.0]) <= ONE_HEIGHT * by_letters()[0]
                if not all_ and max(hs) <= ONE_HEIGHT * min(hs):
                    pass
                elif want is None or not 1 / ONE_HEIGHT <= want / even <= ONE_HEIGHT:
                    want, by_line = even, True
                    base_y = by_letters()[1] - old_cx * tan
        stands = by_letters() if _latin(ch) and not ch.isdigit() else None
        if stands is not None:
            scale, at0 = stands
            want = scale * _drawn_height(render(ch, p).coverage)
            base_y = at0 - old_cx * tan
        copy = own_copy(out, i, centre if centre is not None else old_cx, want,
                        -tan if by_line else None) if ch.isdigit() else None
        if copy is not None:
            out = copy
            banked += 1
            continue
        if ch in bank and _right_size(bank[ch][0] > 0.3, want, line_h):
            alpha, dx, dy = bank[ch]
            h, w = alpha.shape
            ax, ay = int(round(pen_x + dx)), int(round(base_y + dy))
            if 0 <= ax and 0 <= ay and ax + w <= out.shape[1] and ay + h <= out.shape[0]:
                out = inkpen.draw_alpha(out, alpha, ax, ay, p.color, copied=True)
                banked += 1
                continue
        hs = kind_h.get(_kind(ch))
        ink_h = None
        if donors and ch in donors:
            # from another line of this page, at this line's height for its kind
            ink_h = float(np.median(hs)) if hs else donors[ch]["ink_h"] * line_h / donors[ch]["line_h"]
            if stands is not None and want:
                ink_h = want
        borrowed = None
        if ink_h is not None and donors[ch]["ink_h"] >= DONOR_MIN_SCALE * ink_h:
            borrowed = _donor_alpha(donors[ch], ink_h)
        if borrowed is not None and _right_size(borrowed[0] > 0.3, want, line_h):
            alpha, l_, t_, r_, b_ = borrowed
            cx = centre if centre is not None else old_cx
            bottom = base_y + (stands[0] if stands is not None else 1.0) * ink_bottom(render(ch, p))
            ax, ay = int(round(cx - (l_ + r_) / 2)), int(round(bottom - b_))
            if donors[ch].get("same"):
                ax, ay = _on_grid(cx - (l_ + r_) / 2, off[0]), _on_grid(bottom - b_, off[1])
            out = inkpen.draw_alpha(out, alpha, ax, ay, _lent_color(tones, boxes, old_text, band, inkpen.paper, p.color),
                                    copied=True)
            banked += 1
            continue
        q = calibrated(ch)
        r = render(ch, q)
        # same pen origin; a glyph scaled to the line's proportions keeps its ink centred where it was
        at = pen_x if q is p else pen_x + ink_cx(render(ch, p)) - ink_cx(r)
        if centre is not None:
            at = centre - ink_cx(r)
        if fit_is_off(_kind(ch)) and _kind(old_text[i]) == _kind(ch) and len(rows):
            # the fit's pen and baseline are as far off as its size: put the
            # new glyph's ink where the old glyph's ink was (centre, bottom)
            at = (centre if centre is not None else old_cx) - ink_cx(r)
            base_y = band[0] + rows[-1] + 1 - ink_bottom(r)
        drawn = _drawn_height(r.coverage)
        if want is not None and drawn and abs(drawn - want) > max(2.0, SIZE_TOLERANCE * want) \
                and (0.5 < want / drawn < 2.0 or stands is not None or by_line):
            # the font too: scaled to the height wanted, standing where the old glyph stood
            q = q.with_(size_px=q.size_px * want / drawn)
            r = render(ch, q)
            at = (centre if centre is not None else old_cx) - ink_cx(r)
            if len(rows) and stands is None and not by_line:
                base_y = band[0] + rows[-1] + 1 - ink_bottom(r)
        row = figures() if _kind(ch) == "digit" and _kind(old_text[i]) == "digit" and not by_line else None
        if row is not None:
            drawn_digit, baseline, q, on_grid = row
            r = drawn_digit(ch)
            x_ = on_grid(centre if centre is not None else old_cx)
            w_ = _extent(r.coverage.T)
            at = x_ - ((w_[0] + w_[1]) / 2 - r.origin[0] if w_ is not None else ink_cx(r))
            out = inkpen.draw(out, r, q, (at, baseline(x_)))
            continue
        weight = weights.get(_kind(old_text[i])) if not by_line else None
        if by_line and len(looks) >= 3:  # the digits do not tell how they are printed: as the letters are
            stroke, wide = (float(np.median(v)) for v in zip(*looks))
            q = q.with_(h_scale=q.h_scale * float(np.clip(wide * p.size_px / q.size_px, 0.6, 1.6)))
            r = render(ch, q)
            r = replace(r, coverage=_with_stroke(r.coverage, stroke))
            at = (centre if centre is not None else old_cx) - ink_cx(r)
        if weight is not None:
            # thin or light print: the new glyph takes the line's stroke width and density
            # (the rendering already carries the print's blur: a second one
            # washes out thin strokes at screen resolution)
            r = replace(r, coverage=_match_weight(r.coverage, *weight))
        if _kind(ch) == "digit":
            r = replace(r, coverage=np.clip(r.coverage * digit_gain(), 0, 1))
        if weight is not None:
            ax, ay = int(round(at - r.origin[0])), int(round(base_y - r.origin[1]))
            out = inkpen.draw_alpha(out, r.coverage, ax, ay, p.color)
            continue
        out = inkpen.draw(out, r, q, (at, base_y))
    result = pixels.copy()
    result[y0:y1, x0:x1] = out
    return RasterOutcome("ok", bbox=(x0, y0, x1, y1), banked=banked), result


def _latin(ch: str) -> bool:
    return ch.isascii() and ch.isalnum()


def _body_rows(cell: np.ndarray, gap: int = 0) -> tuple[int, int] | None:
    """First row and end of a letter's ink in its columns, less specks and
    what the lines above and below leave there (parted from it by more than ``gap`` blank rows)."""
    rows = cell.sum(axis=1)
    runs: list[list[int]] = []
    for y in np.flatnonzero(rows):
        if runs and y - runs[-1][1] <= gap:
            runs[-1][1] = int(y) + 1
        else:
            runs.append([int(y), int(y) + 1])
    if not runs:
        return None
    top, end = max(runs, key=lambda r: int(rows[r[0]:r[1]].sum()))
    return top, end


def _figure(ch: str) -> bool:
    return (ch.isascii() and ch.isdigit()) or ch in ".,"


def _relay(pixels, crop, ink, line_region, geo: LineGeometry, old_text: str, new_text: str, p: RenderParams,
           origin, mode: str, off, line_h: float, free_left: float, free_right: float, allow_overflow: bool,
           use_bank: bool, dry_run: bool, ink_threshold: float, ink_inverted: bool, donors, ignore_stamp: bool,
           digit_faces=None):
    """A number that gains or loses characters, with the rest of the line moved
    and not redrawn. Lays the line's own pixels out for the new text: what is
    before and after the change is shifted whole, and each new place gets a copy
    of that digit from the line, or of another one that the slot editor then
    replaces. None when the change is not in a number or the spacing cannot be
    read from the ink: the caller redraws by the fitted line instead."""
    if len(geo.chars) != len(old_text) or mode == "fit_box":
        return None
    a, c = _shared(old_text, new_text)
    end = len(old_text) - c  # old_text[a:end] goes, new_text[a:len - c] comes
    middle = new_text[a:len(new_text) - c]
    if not all(map(_figure, middle + old_text[a:end])):
        return None
    H, W = crop.shape[:2]
    ys = np.nonzero(line_region.any(axis=1))[0]
    band = (int(ys.min()), int(ys.max()) + 1) if len(ys) else (0, H)
    boxes = [tuple(v - off[k % 2] for k, v in enumerate(b)) for _, b, _ in geo.chars]
    near = [i for i in range(max(0, a - 1), min(len(old_text), end + 1)) if not old_text[i].isspace()]
    seg = _token_boxes(ink, boxes, old_text, near, band, line_h)
    if not seg:
        return None
    mid = {k: (l_ + r_) / 2 for k, (l_, r_) in seg.items()}

    # the line's own spacing: a digit's advance, and each mark's advance and
    # where its ink sits in it
    def digit(k: int) -> bool:
        return k in mid and old_text[k].isascii() and old_text[k].isdigit()

    steps = [mid[k + 1] - mid[k] for k in seg if digit(k) and digit(k + 1)]
    if not steps:
        return None
    drift = np.array([mid[k] - (boxes[k][0] + boxes[k][2]) / 2 for k in seg])
    if np.abs(drift - np.median(drift)).max() > _box_spread(steps) * line_h:
        return None
    even = _box_spread(steps) > SPLIT_BOX_SPREAD
    pitch = float(np.median(steps))
    if not 0.2 * line_h < pitch < line_h or max(abs(v - pitch) for v in steps) > 0.3 * pitch:
        return None
    marks = {old_text[k]: (mid[k + 1] - mid[k - 1] - pitch, mid[k] - (mid[k - 1] + mid[k + 1]) / 2)
             for k in seg if old_text[k] in ".," and digit(k - 1) and digit(k + 1)}
    figure = render("0", p).advance

    def metrics(ch: str) -> tuple[float, float]:
        if ch.isdigit():
            return pitch, 0.0
        if ch in marks or marks:
            return marks.get(ch) or next(iter(marks.values()))
        r = render(ch, p)
        cols = np.nonzero(_solid(r.coverage).any(axis=0))[0]
        k = pitch / max(figure, 1.0)
        return r.advance * k, ((cols[0] + cols[-1] + 1) / 2 - r.origin[0] - r.advance / 2) * k if len(cols) else 0.0

    def edge(i: int) -> float | None:
        """Where the cell of character ``i`` starts."""
        if i - 1 in mid and _figure(old_text[i - 1]):
            w, d = metrics(old_text[i - 1])
            return mid[i - 1] - d + w / 2
        if i in mid and _figure(old_text[i]):
            w, d = metrics(old_text[i])
            return mid[i] - d - w / 2
        return None

    start, stop = edge(a), edge(end)
    if start is None or stop is None:
        return None
    grow = start + sum(metrics(ch)[0] for ch in middle) - stop
    back = {"align_right": grow, "align_center": grow / 2}.get(mode, 0.0)
    if mode == "align_decimal":
        dot = old_text.rfind(".")
        back = grow if dot < 0 or dot >= end else 0.0
    before, after = -int(round(back)), int(round(grow - back))
    over = max(after - free_right, -before - free_left) if c else max(grow - back - free_right, -before - free_left)
    if over > 0.5 and not allow_overflow:
        return RasterOutcome("overflow", f"the new text needs {over:.0f} px more than the free space", float(over)), None

    q = geo.quad
    # the fit's tilt (``_level``), not the OCR box's: a box leans when a
    # character at one end hangs below the line, as an @ does
    slope = -math.tan(math.radians(p.rotation_deg))
    rules = cv2.dilate(inpaint.rules(ink, line_h), np.ones((3, 3), np.uint8))
    text = cv2.bitwise_and(cv2.bitwise_and(ink, line_region), cv2.bitwise_not(rules))
    # hairlines too pale for the ink mask (the top stroke of a small 元) move along
    tone = _ink_gray(crop).astype(np.float32)
    ground = tone[(cv2.dilate(ink, np.ones((5, 5), np.uint8)) == 0)]
    pale = np.zeros_like(text)
    if len(ground):
        level = float(np.median(ground))
        grain = float(np.median(np.abs(ground - level)))  # the pale strokes are in there too: no plain deviation
        pale[(tone < level - max(24.0, 6 * grain)) & (line_region > 0) & (rules == 0)] = 255

    def cut(i: int) -> int:
        """The column between characters ``i - 1`` and ``i``."""
        if i <= 0:
            return 0
        if i >= len(old_text):
            return W
        if i - 1 in seg and i in seg:
            return int(round((seg[i - 1][1] + seg[i][0]) / 2))
        return int(math.floor(seg[i][0])) - 1 if i in seg else int(math.ceil(seg[i - 1][1])) + 1

    def parts(i: int) -> bool:
        """Whether the line can be cut before character ``i``: at a blank, or
        where only a comma or point touches. Digits that run into each other
        would be cut through, unless they are evenly spaced, which says where
        one ends, and only a thin bridge joins them."""
        if i <= 0 or i >= len(old_text) or old_text[i] in ".," or old_text[i - 1] in ".,":
            return True
        x_ = cut(i)
        across = (text[:, max(0, x_ - 1):x_ + 2] > 0).sum(axis=0)
        bridge = 0.3 * float(np.median([_extent_rows(text, seg[k]) for k in seg if digit(k)])) if even else 0.0
        return len(across) > 0 and float(across.min()) <= bridge

    sure = _sure_marks(old_text, [conf for _, _, conf in geo.chars])
    shown: dict[str, int] = {}  # a place in the line to copy each figure from
    for k in seg:
        ch, conf = old_text[k], geo.chars[k][2]
        if ch in ".," and k not in sure:
            continue  # a comma is easily read as a point: not one to copy
        # the one read with the most certainty
        if _figure(ch) and parts(k) and parts(k + 1) and (ch not in shown or conf > geo.chars[shown[ch]][2]):
            shown[ch] = k
    if not parts(a) or not parts(end) or (middle and not any(ch.isdigit() for ch in shown)):
        return None

    left, right = cut(a), cut(end)
    text = cv2.bitwise_or(text, pale)
    if (text[:, left:right] > 0).any() and not ignore_stamp:
        hit = np.zeros((H, W), np.uint8)
        hit[band[0]:band[1], left:right] = 255
        if _under_stamp(crop, hit, _line_ink_color(crop, ink, line_region), _paper(crop, ink, line_region)):
            return RasterOutcome("stamp", "the text to change lies under a stamp or seal"), None
    gone = np.zeros((H, W), np.uint8)
    if before:
        gone[:, :left] = text[:, :left]
    gone[:, left:right] = text[:, left:right]
    if after:
        gone[:, right:] = text[:, right:]
    if _enlarged.get() > 1:
        # the tail of a comma hangs out of the line's box: follow the stroke there
        beyond = cv2.bitwise_and(cv2.bitwise_and(ink, cv2.bitwise_not(rules)), cv2.bitwise_not(line_region))
        for _ in range(int(0.15 * line_h)):
            gone = cv2.bitwise_or(gone, cv2.bitwise_and(cv2.dilate(gone, np.ones((3, 3), np.uint8)), beyond))
    soft = _margin(5)  # strokes with their soft edges
    keep = cv2.bitwise_and(ink, cv2.bitwise_not(gone))
    region = cv2.bitwise_and(cv2.dilate(gone, soft), cv2.bitwise_not(keep))
    if not after and c:
        region[:, right:] = 0
    if not before and a:
        region[:, :left] = 0
    seed = zlib.crc32(f"{geo.quad}|{old_text}|{new_text}".encode())
    out = _erase_with_context(pixels, crop, region, cv2.bitwise_or(ink, gone), line_h, seed, keep, off, ink_threshold,
                              ink_inverted)
    out = out.astype(np.float32)
    paper = np.maximum(np.asarray(_paper(crop, ink, line_region), np.float32), 1.0)
    veil = np.ones((H, W, 3), np.float32)  # how much light each text pixel lets through
    body = cv2.bitwise_and(cv2.dilate(text, soft), cv2.bitwise_not(rules)) > 0
    veil[body] = np.clip(crop[body].astype(np.float32) / paper, 0, 1)

    def put(c0: int, c1: int, dx: int) -> None:
        dy = int(round(slope * dx))
        c0, c1 = max(c0, 0, -dx), min(c1, W, W - dx)
        r0, r1 = max(0, -dy), min(H, H - dy)
        if c1 > c0:
            out[r0 + dy:r1 + dy, c0 + dx:c1 + dx] *= veil[r0:r1, c0:c1]

    if before:
        put(0, left, before)
    if after and c:
        put(right, W, after)
    chars = [(ch, (b[0] + before, b[1], b[2] + before, b[3]), conf) for ch, b, conf in geo.chars[:a]]
    laid, x = list(old_text[:a]), start + before
    for ch in middle:
        w, d = metrics(ch)
        k = shown.get(ch)
        if k is None:  # another of its kind, for the slot editor to replace
            k = next((k_ for c_, k_ in shown.items() if c_.isdigit() == ch.isdigit()), next(iter(shown.values())))
        dx = int(round(x + w / 2 + d - mid[k]))
        put(cut(k), cut(k + 1), dx)
        y = geo.chars[k][1]
        chars.append((old_text[k], (seg[k][0] + dx + off[0], y[1], seg[k][1] + dx + off[0], y[3]), 0.99))
        laid.append(old_text[k])
        x += w
    chars += [(ch, (b[0] + after, b[1], b[2] + after, b[3]), conf) for ch, b, conf in geo.chars[end:]]
    laid += list(old_text[end:])
    last = after if c else int(round(grow - back))
    quad = tuple((qx + dx, qy + slope * dx) for (qx, qy), dx in zip(q, (before, last, last, before)))
    moved = pixels.copy()
    moved[off[1]:off[1] + H, off[0]:off[0] + W] = np.clip(np.round(out), 0, 255).astype(np.uint8)
    box = (off[0], off[1], off[0] + W, off[1] + H)
    if "".join(laid) == new_text:
        return RasterOutcome("ok", overflow_px=max(0.0, float(over)), bbox=box, banked=len(middle),
                             ends=(before, last)), None if dry_run else moved
    o, res = _apply(moved, LineGeometry(quad, tuple(chars)), "".join(laid), new_text, p,
                    (origin[0] + before, origin[1] + slope * before), "align_left", True, use_bank, dry_run, True,
                    donors, ignore_stamp, digit_faces)
    if o.status != "ok":
        return None
    if o.bbox:
        box = (min(box[0], o.bbox[0]), min(box[1], o.bbox[1]), max(box[2], o.bbox[2]), max(box[3], o.bbox[3]))
    return replace(o, bbox=box, overflow_px=max(0.0, float(over)), ends=(before, last)), res


def _han_copies(crop, ink, line_region, geo: LineGeometry, old_text: str, new_text: str, redraw: set[int], off,
                bg_lum: float, line_h: float) -> dict[int, tuple]:
    """New Han characters that this line shows elsewhere: their own pixels, put
    where the replaced character's ink is centred (Han characters fill equal
    cells). Maps the index in the new text to (alpha, x, y, colour). Needs the
    blank column between characters on both sides, so a cell holds one glyph."""
    H, W = ink.shape
    ys = np.nonzero(line_region.any(axis=1))[0]
    if not len(ys):
        return {}
    band = (int(ys.min()), int(ys.max()) + 1)
    clean = cv2.bitwise_and(ink, cv2.bitwise_not(inpaint.rules(ink, line_h)))[band[0]:band[1]] > 0
    boxes = [(b[0] - off[0], b[2] - off[0]) for _, b, _ in geo.chars]

    def cell(k: int) -> tuple[int, int, np.ndarray] | None:
        left = (boxes[k - 1][1] + boxes[k][0]) / 2 if k else boxes[k][0]
        right = (boxes[k][1] + boxes[k + 1][0]) / 2 if k + 1 < len(boxes) else boxes[k][1]
        c0, c1 = max(0, int(math.floor(left))), min(W, int(math.ceil(right)))
        cols = np.nonzero(clean[:, c0:c1].any(axis=0))[0]
        if not len(cols):
            return None
        return c0, c1, cols

    q = geo.quad
    slope = (q[1][1] - q[0][1]) / ((q[1][0] - q[0][0]) or 1.0)
    out = {}
    for i in sorted(redraw):
        ch = new_text[i]
        if _kind(ch) != "han" or _kind(old_text[i]) != "han" or ch not in old_text:
            continue
        k = min((k for k, c in enumerate(old_text) if c == ch), key=lambda k_: abs(k_ - i))
        src, dst = cell(k), cell(i)
        if src is None or dst is None:
            continue
        c0, c1, cols = src
        gap = lambda x: 0 <= x < W and clean[:, x].mean() < 0.1  # noqa: E731
        if not (any(map(gap, range(c0 - 1, c0 + 2))) and any(map(gap, range(c1 - 2, c1 + 1)))):
            continue  # touching its neighbour: the cut would take some of it
        r0, r1 = max(0, band[0] - 1), min(H, band[1] + 1)
        gray = _ink_gray(crop[r0:r1, c0:c1]).astype(np.float32)
        dark = float(np.percentile(gray, 0.5))
        if bg_lum - dark < 40:
            continue
        alpha = np.clip((bg_lum - gray) / (bg_lum - dark), 0, 1)
        alpha[alpha < 0.04] = 0
        rows = np.nonzero(clean[:, c0:c1].any(axis=1))[0]
        alpha[:max(0, band[0] + int(rows[0]) - 1 - r0)] = 0  # not a rule above or below
        alpha[band[0] + int(rows[-1]) + 2 - r0:] = 0
        color = tuple(int(v) for v in np.median(crop[r0:r1, c0:c1][gray <= max(dark, gray.min()) + 2], axis=0))
        dx = (dst[0] + (dst[2][0] + dst[2][-1] + 1) / 2) - (c0 + (cols[0] + cols[-1] + 1) / 2)
        out[i] = (alpha, int(round(c0 + dx)), r0 + int(round(slope * dx)), color)
    return out


def erase_line(pixels: np.ndarray, geo: LineGeometry, old_text: str, ignore_stamp: bool = False,
               inverted: bool = False, dry_run: bool = False) -> tuple[RasterOutcome, np.ndarray | None]:
    """Remove a whole line (its new text is empty): the line's area is repaired from
    the paper around it, as the characters an edit replaces are. Refused, as an
    edit is, on a seal's own text, under a stamp, or where the ground cannot be
    rebuilt."""
    q = np.array(geo.quad, np.float32)
    if seal_content(pixels, tuple(q.mean(axis=0)), q):  # judged on the colours as they are
        # LOCKED: a seal\'s own text, no way round it (also not ``force``); why: render/locked.py
        return RasterOutcome("seal_text", "this text is part of a seal; seals are not edited"), None
    work = 255 - pixels if inverted else pixels
    line_h = float(max(np.linalg.norm(q[0] - q[3]), np.linalg.norm(q[1] - q[2])))
    H, W = work.shape[:2]
    x0, x1 = int(max(0, q[:, 0].min() - 2 * line_h)), int(min(W, q[:, 0].max() + 2 * line_h))
    y0, y1 = int(max(0, q[:, 1].min() - 2 * line_h)), int(min(H, q[:, 1].max() + 2 * line_h))
    crop = work[y0:y1, x0:x1].copy()
    off = (x0, y0)
    inner = slice(int(max(0, q[:, 1].min() - line_h - y0)), int(min(y1, q[:, 1].max() + line_h) - y0))
    ink_threshold, ink_inverted = _ink_params(crop, inner)
    ink = _ink(crop, inner, ink_threshold, ink_inverted)
    line_region = np.zeros(crop.shape[:2], np.uint8)
    cv2.fillPoly(line_region, [np.round(q - off).astype(np.int32)], 255)
    region = cv2.dilate(line_region, _margin(3))
    if not ignore_stamp and _under_stamp(crop, line_region, _line_ink_color(crop, ink, line_region),
                                         _paper(crop, ink, line_region)):
        return RasterOutcome("stamp", "the text to change lies under a stamp or seal"), None
    seed = zlib.crc32(f"{geo.quad}|{old_text}|".encode())
    try:
        cleaned = _erase_with_context(work, crop, region, ink, line_h, seed, None, off, ink_threshold, ink_inverted)
    except inpaint.ComplexBackground as e:
        return RasterOutcome("complex_background", str(e)), None
    ys, xs = np.nonzero(region)
    bbox = (x0 + int(xs.min()), y0 + int(ys.min()), x0 + int(xs.max()) + 1, y0 + int(ys.max()) + 1)
    if dry_run:
        return RasterOutcome("ok", bbox=bbox), None
    out = work.copy()
    out[y0:y1, x0:x1] = cleaned
    return RasterOutcome("ok", bbox=bbox), (255 - out if inverted else out)


def _ink_box(pixels: np.ndarray, box) -> tuple[int, int, int, int] | None:
    """The character framed by ``box`` (x0, y0, x1, y1, pixels), as a tight box: the
    pieces of ink whose middle lies in the box's inner part, so that the edge of a
    neighbour the box also caught is left out (a fax's letter may be in several
    pieces, which all count). None without ink."""
    H, W = pixels.shape[:2]
    x0, y0 = int(max(0, round(min(box[0], box[2])))), int(max(0, round(min(box[1], box[3]))))
    x1, y1 = int(min(W, round(max(box[0], box[2])))), int(min(H, round(max(box[1], box[3]))))
    if x1 - x0 < 2 or y1 - y0 < 2:
        return None
    # a margin around the box, so that pieces cut by its edge are seen whole
    mx, my = (x1 - x0) // 2 + 2, (y1 - y0) // 4 + 2
    ax0, ay0, ax1, ay1 = max(0, x0 - mx), max(0, y0 - my), min(W, x1 + mx), min(H, y1 + my)
    gray = _ink_gray(pixels[ay0:ay1, ax0:ax1]).astype(np.float32)
    paper, dark = float(np.percentile(gray, 90)), float(np.percentile(gray, 2))
    if paper - dark < 40:
        return None
    on = (gray < paper - 0.4 * (paper - dark)).astype(np.uint8)
    n, _lab, stats, cents = cv2.connectedComponentsWithStats(on, connectivity=8)
    # leave out what only an edge caught: a margin of a fraction of a letter, also
    # when the box holds several letters or a line
    edge = min(0.15 * (x1 - x0), 0.25 * (y1 - y0))
    ix0, ix1 = x0 - ax0 + edge, x1 - ax0 - edge
    iy0, iy1 = y0 - ay0, y1 - ay0
    kept = [i for i in range(1, n) if ix0 <= cents[i][0] <= ix1 and iy0 <= cents[i][1] <= iy1
            and stats[i][cv2.CC_STAT_AREA] >= 2]
    if not kept:
        return None
    bx0 = min(stats[i][cv2.CC_STAT_LEFT] for i in kept)
    by0 = min(stats[i][cv2.CC_STAT_TOP] for i in kept)
    bx1 = max(stats[i][cv2.CC_STAT_LEFT] + stats[i][cv2.CC_STAT_WIDTH] for i in kept)
    by1 = max(stats[i][cv2.CC_STAT_TOP] + stats[i][cv2.CC_STAT_HEIGHT] for i in kept)
    # letters that touch (bold print) are one piece: not wider than the box was drawn
    bx0, bx1 = max(bx0, x0 - ax0 - 1), min(bx1, x1 - ax0 + 1)
    return ax0 + int(bx0), ay0 + int(by0), ax0 + int(bx1), ay0 + int(by1)


def _erase_box(out: np.ndarray, box, seed: int, ink_only: bool, keep=()) -> None:
    """Fill ``box`` (or only the ink in it) like the paper around it, in place.
    ``keep``: boxes (x0, y0, x1, y1) whose pixels must not change, such as the
    letters beside it that the erasing's soft edge would touch."""
    H, W = out.shape[:2]
    x0, y0, x1, y1 = (int(v) for v in box)
    h = float(max(y1 - y0, 8))
    m = int(math.ceil(2 * h))
    cx0, cy0, cx1, cy1 = max(0, x0 - m), max(0, y0 - m), min(W, x1 + m), min(H, y1 + m)
    crop = out[cy0:cy1, cx0:cx1].copy()
    ink_threshold, ink_inverted = _ink_params(crop)
    ink = _ink(crop, None, ink_threshold, ink_inverted)
    region = np.zeros(crop.shape[:2], np.uint8)
    region[y0 - cy0:y1 - cy0, x0 - cx0:x1 - cx0] = 255
    if ink_only:
        region = cv2.bitwise_and(region, cv2.dilate(ink, np.ones((3, 3), np.uint8)))
    kept = None
    for k in keep:
        kx0, ky0 = max(cx0, int(k[0])), max(cy0, int(k[1]))
        kx1, ky1 = min(cx1, int(k[2])), min(cy1, int(k[3]))
        if kx1 > kx0 and ky1 > ky0:
            if kept is None:
                kept = np.zeros(crop.shape[:2], np.uint8)
            kept[ky0 - cy0:ky1 - cy0, kx0 - cx0:kx1 - cx0] = 255
    cleaned = _erase_with_context(out, crop, cv2.dilate(region, _margin(3)), ink, h, seed, kept,
                                  (cx0, cy0), ink_threshold, ink_inverted)
    out[cy0:cy1, cx0:cx1] = cleaned


def paste_clip(pixels: np.ndarray, src, dst, cut: bool = False, replace: bool = False,
               dry_run: bool = False, align: str = "center",
               shift=(0.0, 0.0), erase: bool = False, upper: bool = False,
               force: bool = False) -> tuple[RasterOutcome, np.ndarray | None]:
    """Copy a part of a picture (``src``: x0, y0, x1, y1 in pixels) to another place,
    the way copy and paste would: what was there shows through the copy's paper
    (darker wins: ink over paper), so no box edge is seen on a page of dark print
    on light paper. ``dst``: where its top-left goes (x, y), or a box (x0, y0, x1, y1).

    ``replace``: characters for others, one at least (a letter, a word, a line):
    ``src`` and ``dst`` are snapped to the ink they hold; the ink in ``dst`` is
    repaired from the paper around it, and the copy, at the old ink's height, is set
    on its bottom (the line's baseline), ``align``-ed to it (left, center, right),
    then moved by ``shift`` (pixels) as the user nudged it. ``cut``: the part's own
    place is repaired too. ``erase``: only that, nothing is pasted (a part cut and
    not pasted, or taken off the page: several lines, a cell, a stamp); ``dst`` is
    not used. ``upper``: only the coloured ink in the part is taken off (a stamp, a
    coloured mark), the black print under it stays (``render.lift``)."""
    H, W = pixels.shape[:2]
    if upper:
        from . import lift

        try:
            out, bbox = lift.lift(pixels, src, zlib.crc32(f"upper|{[int(v) for v in src]}".encode()), force)
        except lift.MostlyColour as e:
            return RasterOutcome("complex_background", str(e)), None
        except lift.NoColour as e:
            return RasterOutcome("no_colour", str(e)), None
        return RasterOutcome("ok", bbox=bbox), (None if dry_run else out)
    if erase:
        x0, y0 = int(max(0, round(min(src[0], src[2])))), int(max(0, round(min(src[1], src[3]))))
        x1, y1 = int(min(W, round(max(src[0], src[2])))), int(min(H, round(max(src[1], src[3]))))
        if x1 - x0 < 2 or y1 - y0 < 2:
            raise ValueError("the part to erase is empty")
        out = pixels.copy()
        try:
            _erase_box(out, (x0, y0, x1, y1), zlib.crc32(f"erase|{x0},{y0},{x1},{y1}".encode()), ink_only=False)
        except inpaint.ComplexBackground as e:
            return RasterOutcome("complex_background", str(e)), None
        return RasterOutcome("ok", bbox=(x0, y0, x1, y1)), (None if dry_run else out)
    if replace:
        s_ink = _ink_box(pixels, src)
        d_ink = _ink_box(pixels, dst) if len(dst) == 4 else None
        if s_ink is None:
            raise ValueError("there is no character in the box to copy")
        if d_ink is None:  # an empty place: the character alone, on the same line as in its own box
            if len(dst) != 4:
                raise ValueError("there is no character in the box to replace")
            ox, oy = min(dst[0], dst[2]) - min(src[0], src[2]), max(dst[1], dst[3]) - max(src[1], src[3])
            w = s_ink[2] - s_ink[0]
            cx = (min(dst[0], dst[2]) + max(dst[0], dst[2])) / 2
            d_ink = (cx - w / 2, s_ink[1] + oy, cx + w / 2, s_ink[3] + oy)
            placing = True
        else:
            placing = False
        pad = 2
        x0, y0 = max(0, s_ink[0] - pad), max(0, s_ink[1] - pad)
        x1, y1 = min(W, s_ink[2] + pad), min(H, s_ink[3] + pad)
        # the same letter at the size of the one it replaces (its ink height)
        k = 1.0 if placing else (d_ink[3] - d_ink[1]) / max(1, s_ink[3] - s_ink[1])
        if not 0.4 <= k <= 2.5:
            raise ValueError("the two characters are too different in size")
    else:
        x0, y0 = int(max(0, round(min(src[0], src[2])))), int(max(0, round(min(src[1], src[3]))))
        x1, y1 = int(min(W, round(max(src[0], src[2])))), int(min(H, round(max(src[1], src[3]))))
        dx, dy = int(round(min(dst[0], dst[2]) if len(dst) == 4 else dst[0])), \
            int(round(min(dst[1], dst[3]) if len(dst) == 4 else dst[1]))
    if x1 - x0 < 2 or y1 - y0 < 2:
        raise ValueError("the part to copy is empty")
    piece = pixels[y0:y1, x0:x1].copy()
    source = (x0, y0, x1, y1)  # where it is cut from, at its own size
    if replace:
        if abs(k - 1) > 0.04:
            size = max(2, int(round(piece.shape[1] * k))), max(2, int(round(piece.shape[0] * k)))
            paper = np.percentile(piece.reshape(-1, piece.shape[2]), 90, axis=0).astype(np.uint8)
            piece = cv2.resize(piece, size, interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_CUBIC)
            piece = np.minimum(piece, paper)  # no ringing lighter than the paper around it
        ink_l, ink_b = (s_ink[0] - x0) * k, (s_ink[3] - y0) * k  # the ink's left and bottom in the piece
        ink_w = (s_ink[2] - s_ink[0]) * k
        if align == "left":
            at = d_ink[0]
        elif align == "right":
            at = d_ink[2] - ink_w
        else:
            at = (d_ink[0] + d_ink[2]) / 2 - ink_w / 2
        dx = int(round(at - ink_l + shift[0]))
        dy = int(round(d_ink[3] - ink_b + shift[1]))
        x1, y1 = x0 + piece.shape[1], y0 + piece.shape[0]  # the piece's size from here on
    out = pixels.copy()
    boxes = []
    seed = zlib.crc32(f"clip|{x0},{y0},{x1},{y1}|{dx},{dy}".encode())
    try:
        if cut:
            _erase_box(out, source, seed, ink_only=False)
            boxes.append(source)
        if replace and not placing:  # the whole of the old character: a fax's grey edges escape an ink mask
            gone = (max(0, d_ink[0] - 1), max(0, d_ink[1] - 1), min(W, d_ink[2] + 1), min(H, d_ink[3] + 1))
            _erase_box(out, gone, seed + 1, ink_only=False)
            boxes.append(gone)
    except inpaint.ComplexBackground as e:
        return RasterOutcome("complex_background", str(e)), None
    # where the copy lands, clipped to the picture
    px0, py0 = max(0, dx), max(0, dy)
    px1, py1 = min(W, dx + (x1 - x0)), min(H, dy + (y1 - y0))
    if px1 - px0 < 1 or py1 - py0 < 1:
        raise ValueError("the place to paste is outside the picture")
    part = piece[py0 - dy:py1 - dy, px0 - dx:px1 - dx]
    out[py0:py1, px0:px1] = np.minimum(out[py0:py1, px0:px1], part)
    boxes.append((px0, py0, px1, py1))
    bbox = (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))
    return RasterOutcome("ok", bbox=bbox), (None if dry_run else out)


def paste_piece(pixels: np.ndarray, piece: np.ndarray, at, dry_run: bool = False) -> tuple[RasterOutcome, np.ndarray | None]:
    """A part of another page (``session.clipboard``) pasted with its top-left at ``at``
    (pixels), as a copy on its own page is: darker wins, so its paper does not show
    as a box."""
    H, W = pixels.shape[:2]
    dx, dy = int(round(at[0])), int(round(at[1]))
    h, w = piece.shape[:2]
    x0, y0, x1, y1 = max(0, dx), max(0, dy), min(W, dx + w), min(H, dy + h)
    if x1 - x0 < 1 or y1 - y0 < 1:
        raise ValueError("the place to paste is outside the picture")
    if dry_run:
        return RasterOutcome("ok", bbox=(x0, y0, x1, y1)), None
    out = pixels.copy()
    part = piece[y0 - dy:y1 - dy, x0 - dx:x1 - dx]
    if part.ndim == 3 and out.ndim == 3 and part.shape[2] != out.shape[2]:
        part = part[:, :, :out.shape[2]]
    out[y0:y1, x0:x1] = np.minimum(out[y0:y1, x0:x1], part)
    return RasterOutcome("ok", bbox=(x0, y0, x1, y1)), out


def apply(pixels: np.ndarray, geo: LineGeometry, old_text: str, new_text: str, p: RenderParams,
          origin: tuple[float, float], mode: str, allow_overflow: bool = False, use_bank: bool = True,
          dry_run: bool = False, span: bool = False,
          donors: dict | None = None, ignore_stamp: bool = False,
          inverted: bool = False, digit_faces=None, fine: bool = False,
          unread=None) -> tuple[RasterOutcome, np.ndarray | None]:
    """Edit ``pixels`` (BGR, whole page image). Returns the outcome and, unless
    ``dry_run``, the new pixels (a copy; the input is not modified). ``span``:
    touch only the characters that change or move (see the module notes).
    ``inverted``: the text is lighter than what is around it (a white or
    coloured logo on a dark band). The editor reads ink as darker than paper,
    so it works on the negative, and the result is turned back; ``p`` and
    ``donors`` are then of the negative too (``inverse.light_text``).
    ``digit_faces``: other faces (``FaceRef``) new digits may be drawn in when
    one of them reproduces the line's own digits better than ``p``'s.
    ``fine``: small print is edited enlarged (``_apply_enlarged``); edits
    recorded before that replay without it.
    ``unread``: the print the reading of the line left out (``unread.find``);
    None: look for it here. Edits recorded before that replay with ()."""
    from . import unread as left_out  # (it edits by this module)

    if unread is None:
        unread = left_out.find(255 - pixels if inverted else pixels, geo.quad, geo.chars, p) \
            if span and new_text.strip() and len(geo.chars) == len(old_text) else ()
    if not new_text.strip():  # the line deleted
        return erase_line(pixels, geo, old_text, ignore_stamp, inverted, dry_run)
    if fine and not dry_run and _line_height(geo) < WEIGHT_MIN_LINE_PX:
        return _apply_enlarged(pixels, geo, old_text, new_text, p, origin, mode, allow_overflow, use_bank, span,
                               donors, ignore_stamp, inverted, digit_faces, unread)
    if len(unread):
        return left_out.edit(pixels, geo, old_text, new_text, p, origin, mode, unread, allow_overflow, dry_run,
                             donors, ignore_stamp, inverted, use_bank=use_bank, span=span, digit_faces=digit_faces)
    if not inverted:
        return _apply(pixels, geo, old_text, new_text, p, origin, mode, allow_overflow, use_bank, dry_run, span,
                      donors, ignore_stamp, digit_faces)
    q = np.array(geo.quad, np.float32)
    if seal_content(pixels, tuple(q.mean(axis=0)), q):  # judged on the colours as they are
        # LOCKED: a seal\'s own text, no way round it (also not ``force``); why: render/locked.py
        return RasterOutcome("seal_text", "this text is part of a seal; seals are not edited"), None
    o, pix = _apply(255 - pixels, geo, old_text, new_text, p, origin, mode, allow_overflow, use_bank, dry_run,
                    span, donors, ignore_stamp, digit_faces)
    return o, (255 - pix if pix is not None else None)


def _line_height(geo: LineGeometry) -> float:
    q = np.array(geo.quad, np.float32)
    return float(max(np.linalg.norm(q[0] - q[3]), np.linalg.norm(q[1] - q[2])))


ENLARGE = 3  # odd: the middle of every pixel is then the middle of a pixel of the enlarged picture


def _apply_enlarged(pixels: np.ndarray, geo: LineGeometry, old_text: str, new_text: str, p: RenderParams, origin,
                    mode: str, allow_overflow: bool, use_bank: bool, span: bool, donors, ignore_stamp: bool,
                    inverted: bool, digit_faces, unread=()) -> tuple[RasterOutcome, np.ndarray | None]:
    """Small print: a stroke is one or two pixels wide there, too few to tell
    characters apart, to measure their weight or to erase them cleanly. The
    rows around the line are enlarged with a filter that keeps every pixel's
    value at its middle, edited as larger print is, and read back at those
    middles; what the edit did not touch keeps its exact pixels."""
    from . import unread as left_out

    q = np.array(geo.quad, np.float32)
    if seal_content(pixels, tuple(q.mean(axis=0)), q):  # judged with the whole picture around it
        # LOCKED: a seal\'s own text, no way round it (also not ``force``); why: render/locked.py
        return RasterOutcome("seal_text", "this text is part of a seal; seals are not edited"), None
    k, h = ENLARGE, _line_height(geo)
    top = max(0, int(q[:, 1].min() - 8 * h))
    end = min(pixels.shape[0], int(math.ceil(q[:, 1].max() + 8 * h)))
    src = pixels[top:end]
    big = cv2.resize(src, None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC)

    def up(x: float, y: float) -> tuple[float, float]:
        return x * k, (y - top) * k

    chars = tuple((c, (*up(b[0], b[1]), *up(b[2], b[3])), conf) for c, b, conf in geo.chars)
    lent = {c: _donor_enlarged(d, k) for c, d in donors.items()} if donors else donors
    token = _enlarged.set(k)
    try:
        with ground.scope(zoom=k), in_cell.enlarged(k, top):
            o, done = apply(big, LineGeometry(tuple(up(*c) for c in geo.quad), chars), old_text, new_text,
                            p.with_(size_px=p.size_px * k, tracking_px=p.tracking_px * k,
                                    blur_sigma=math.hypot(p.blur_sigma, PIXEL_BLUR) * k),
                            up(*origin), mode, allow_overflow, use_bank, False, span, lent, ignore_stamp, inverted,
                            digit_faces, unread=[replace(u, x0=u.x0 * k, x1=u.x1 * k) for u in left_out.pieces(unread)])
    finally:
        _enlarged.reset(token)
    if o.status not in ("ok", "overflow", "stamp") and o.detail != ground.REMAINS:
        # the soft edges of enlarged print can pass for a patchy ground
        return apply(pixels, geo, old_text, new_text, p, origin, mode, allow_overflow, use_bank, False, span, donors,
                     ignore_stamp, inverted, digit_faces, unread=unread)
    box = o.bbox and (int(o.bbox[0] // k), int(o.bbox[1] // k) + top, int(-(-o.bbox[2] // k)), int(-(-o.bbox[3] // k)) + top)
    parts = o.parts and [(at, a, b, tuple((c, (v[0] / k, v[1] / k + top, v[2] / k, v[3] / k + top), conf)
                                          for c, v, conf in part), (ends[0] / k, ends[1] / k))
                         for at, a, b, part, ends in o.parts]
    o = replace(o, overflow_px=o.overflow_px / k, bbox=box, ends=o.ends and (o.ends[0] / k, o.ends[1] / k), parts=parts)
    if done is None:
        return o, None
    mid = (slice(k // 2, None, k), slice(k // 2, None, k))
    change = done[mid].astype(np.int16) - big[mid].astype(np.int16)
    out = pixels.copy()
    out[top:end] = np.clip(src.astype(np.int16) + change, 0, 255).astype(np.uint8)
    return o, out


def _donor_enlarged(d: dict, k: int) -> dict:
    """A glyph borrowed from another line, as it is in the enlarged picture."""
    import base64

    a = cv2.imdecode(np.frombuffer(base64.b64decode(d["png"]), np.uint8), cv2.IMREAD_GRAYSCALE)
    a = cv2.resize(a, None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC)
    _, png = cv2.imencode(".png", a)
    return dict(d, png=base64.b64encode(png.tobytes()).decode(), line_h=d["line_h"] * k, ink_h=d["ink_h"] * k,
                **({"drop": d["drop"] * k} if "drop" in d else {}))


PIXEL_BLUR = 0.35  # softness (pixels) that enlarging adds to an edge one pixel sharp


def _ink_start(ink: np.ndarray, boxes, text: str, i: int, band: tuple[int, int], line_h: float) -> float | None:
    """The column where the ink of character ``i`` begins, when blank columns
    part it from what is before it."""
    if i >= len(text) or text[i].isspace():
        return None
    clean = cv2.bitwise_and(ink, cv2.bitwise_not(cv2.dilate(inpaint.rules(ink, line_h), np.ones((3, 3), np.uint8))))
    on = (clean[band[0]:band[1]] > 0).any(axis=0)
    b = boxes[i]
    x = int(np.clip((b[0] + b[2]) / 2, 0, len(on) - 1))
    near = [c for c in range(max(0, x - int(0.4 * line_h)), min(len(on), x + int(0.4 * line_h) + 1)) if on[c]]
    if not near:
        return None
    x = min(near, key=lambda c: abs(c - x))
    while x > 0 and on[x - 1]:
        x -= 1
    # further off than a character: it runs into the ones before it
    return float(x) if abs(x - b[0]) <= 0.5 * line_h else None


def _clear_of_kept(keep: np.ndarray, boxes, redraw_old: set[int], new_text: str, new, p: RenderParams, x: float,
                   redraw_new: set[int], line_h: float, starts_at: float | None = None) -> float:
    """How far to move redrawn text, its pen starting at ``x``, so that it does
    not lie on the kept character before it (or, where the start of the line is
    redrawn, the one after it)."""
    if not redraw_old or not redraw_new:
        return 0.0
    cols = np.nonzero(keep.any(axis=0))[0]
    gap = max(1.0, 0.06 * line_h)

    def ink(i: int) -> tuple[float, float] | None:
        r = render(new_text[i], p)
        on = np.nonzero((r.coverage > 0.25).any(axis=0))[0]
        if not len(on):
            return None
        left = _pen((x, 0.0), new.char_x[i], p.rotation_deg)[0] - r.origin[0]
        return left + on[0], left + on[-1] + 1

    first, last = min(redraw_new), max(redraw_new)
    if starts_at is not None and (at := ink(first)):
        # the start stays: where the old text's ink began (lining up the middles
        # of a long number and a short one would carry the short one off)
        x += starts_at - at[0]
        moved = starts_at - at[0]
    else:
        moved = 0.0
    if first > 0:
        b = boxes[min(redraw_old)]
        before, at = cols[cols < (b[0] + b[2]) / 2], ink(first)
        return moved + (max(0.0, float(before.max()) + 1 + gap - at[0]) if len(before) and at else 0.0)
    if last < len(new_text) - 1:
        b = boxes[max(redraw_old)]
        after, at = cols[cols > (b[0] + b[2]) / 2], ink(last)
        return moved + (min(0.0, float(after.min()) - gap - at[1]) if len(after) and at else 0.0)
    return moved


def _apply(pixels: np.ndarray, geo: LineGeometry, old_text: str, new_text: str, p: RenderParams,
           origin: tuple[float, float], mode: str, allow_overflow: bool = False, use_bank: bool = True,
           dry_run: bool = False, span: bool = False,
           donors: dict | None = None, ignore_stamp: bool = False,
           digit_faces=None) -> tuple[RasterOutcome, np.ndarray | None]:
    q = np.array(geo.quad, np.float32)
    line_h = float(max(np.linalg.norm(q[0] - q[3]), np.linalg.norm(q[1] - q[2])))
    # a seal's own text is never edited (``ignore_stamp`` is about text under one)
    if seal_content(pixels, tuple(q.mean(axis=0)), q):
        # LOCKED: a seal\'s own text, no way round it (also not ``force``); why: render/locked.py
        return RasterOutcome("seal_text", "this text is part of a seal; seals are not edited"), None
    # characters this line already has, cut from it by ink: used where the
    # fitted glyph bank cannot place them (a substitute font, a character
    # read with less certainty), and ahead of other lines' glyphs
    if len(geo.chars) == len(old_text) and line_h >= WEIGHT_MIN_LINE_PX:  # small text: cuts too coarse
        same = {c for c in new_text if not c.isspace()} & {c for c in old_text if not c.isspace()}
        own = donor_glyphs(pixels, [(geo.quad, geo.chars)], same, LINE_DONOR_MIN_CONF) if same else {}
        # a capital or digit cut much taller than the line's others has a piece of the line
        # above or below with it (a fax, lines close together)
        usual = [g["ink_h"] for c, g in own.items() if c.isascii() and (c.isupper() or c.isdigit())]
        if len(usual) >= 4:
            most = ONE_HEIGHT * float(np.median(usual))
            own = {c: g for c, g in own.items() if g["ink_h"] <= most or not c.isascii() or not (c.isupper() or c.isdigit())}
        if own:  # ahead of other lines' glyphs, not of those the user picked
            donors = {**(donors or {}), **{c: g for c, g in own.items() if not (donors or {}).get(c, {}).get("picked")}}
    if span:
        p, origin = _level(pixels, geo, p, origin)
    old = render(old_text, p)
    old_w = old.advance
    new_w = render(new_text, p).advance
    grow = max(0.0, new_w - old_w) + line_h
    H, W = pixels.shape[:2]
    x0 = int(max(0, q[:, 0].min() - grow - line_h))
    x1 = int(min(W, q[:, 0].max() + grow + line_h))
    # Preserve the calibrated crop and threshold; extra source context is
    # added only after PatchMatch specifically reports that it has no sources.
    y0 = int(max(0, q[:, 1].min() - 2 * line_h))
    y1 = int(min(H, q[:, 1].max() + 2 * line_h))
    crop = pixels[y0:y1, x0:x1].copy()
    off = (x0, y0)
    inner = slice(int(max(0, q[:, 1].min() - line_h - y0)), int(min(y1, q[:, 1].max() + line_h) - y0))
    ink_threshold, ink_inverted = _ink_params(crop, inner)
    ink = _ink(crop, inner, ink_threshold, ink_inverted)
    qc = q - off
    line_region = np.zeros(crop.shape[:2], np.uint8)
    cv2.fillPoly(line_region, [np.round(qc).astype(np.int32)], 255)
    # free space on the line: nearest ink left and right of the old line (same rows, rules excluded)
    rows = slice(int(max(0, q[:, 1].min() - y0)), int(min(crop.shape[0], q[:, 1].max() - y0)))
    others = cv2.bitwise_and(ink, cv2.bitwise_not(cv2.dilate(line_region, np.ones((5, 5), np.uint8))))
    others = cv2.bitwise_and(others, cv2.bitwise_not(inpaint.rules(ink, line_h)))
    cols = np.nonzero(others[rows].any(axis=0))[0]
    lx, rx = q[:, 0].min() - x0, q[:, 0].max() - x0
    right_cols, left_cols = cols[cols > rx], cols[cols < lx]
    free_right = float(right_cols.min() - rx - 0.15 * line_h) if len(right_cols) else float(W - x0 - rx)
    free_left = float(lx - left_cols.max() - 0.15 * line_h) if len(left_cols) else float(lx + x0)
    free_left, free_right = in_cell.room(free_left, free_right, (*q.min(axis=0), *q.max(axis=0)))
    o = (origin[0] - x0, origin[1] - y0)
    slots = _slots(old_text, new_text, geo) if span else None
    # a number changed into digits the line shows: those pixels are better than
    # any fit, however close (a close font still draws another 1, and moves the
    # characters after it by its own widths)
    own_digits = slots and all(old_text[i].isdigit() and new_text[i].isdigit()
                               and (new_text[i] in old_text or new_text[i] in (donors or {}))
                               for i in slots) and any(new_text[i] in old_text for i in slots) \
        and _clean_paper(crop, ink, line_region)
    if slots and not own_digits and _fit_matches(ink, line_region, geo, old_text, slots, p, o, off, line_h):
        slots = None  # the fitted font reproduces these glyphs: its pen positions are exact
    if slots:
        res = _apply_slots(pixels, crop, ink, line_region, geo, old_text, new_text, slots, p, o, off,
                           (x0, y0, x1, y1), line_h, use_bank, dry_run,
                           ink_threshold, ink_inverted, donors, ignore_stamp, digit_faces)
        if res is not None:
            return res
        if _blotched(ink, line_region, line_h) and not _clean_paper(crop, ink, line_region):
            # the characters could not be told apart because the ink is not all
            # theirs: redrawing by the fitted line would only smear the ground
            return RasterOutcome("complex_background", inpaint.DARK_GROUND), None
    if span and len(old_text) != len(new_text) and _clean_paper(crop, ink, line_region, MOVE_PAPER_STD):
        try:
            res = _relay(pixels, crop, ink, line_region, geo, old_text, new_text, p, origin, mode, off, line_h,
                         max(0.0, free_left), max(0.0, free_right), allow_overflow, use_bank, dry_run,
                         ink_threshold, ink_inverted, donors, ignore_stamp, digit_faces)
        except inpaint.ComplexBackground as e:
            return RasterOutcome("complex_background", str(e)), None
        if res is not None:
            return res
    pl = place(old_text, new_text, p, o, mode, max(0.0, free_left), max(0.0, free_right))
    if pl.overflow_px > 0.5 and not allow_overflow:
        return RasterOutcome("overflow", f"the new text needs {pl.overflow_px:.0f} px more than the free space",
                             pl.overflow_px), None
    q2 = pl.params
    new = render(new_text, q2)
    # which characters are erased and redrawn
    redraw_old, redraw_new = set(range(len(old_text))), set(range(len(new_text)))
    shift = 0.0
    shifts: dict[int, float] = {}
    if span:
        same = q2 == p and abs(pl.origin[1] - o[1]) < 1e-6
        a, c = _shared(old_text, new_text)
        pairs = [(i, i) for i in range(a)] + [(len(old_text) - c + k, len(new_text) - c + k) for k in range(c)]
        if len(old_text) == len(new_text):
            # Han fill equal cells: nothing between them moves when only Han change,
            # not a mark or a number either. Latin text between other changes may have.
            han = all(_kind(x) == _kind(y) == "han" for x, y in zip(old_text, new_text) if x != y)
            pairs += [(i, i) for i in range(a, len(old_text) - c)
                      if old_text[i] == new_text[i] and (han or _kind(old_text[i]) == "han")]
        for i, j in pairs:
            if same and abs((pl.origin[0] + new.char_x[j]) - (o[0] + old.char_x[i])) < 0.5:
                redraw_old.discard(i)
                redraw_new.discard(j)
        if not redraw_old and not redraw_new:
            return RasterOutcome("ok", bbox=None), (None if dry_run else pixels.copy())
        # The fitted line places characters by the OCR text; when OCR missed or
        # added a character earlier in the line, the rest is off by a cell. The
        # OCR boxes (snapped to the ink) say where the changed characters are.
        if len(geo.chars) == len(old_text) and redraw_old:
            d = []
            for i in sorted(redraw_old):
                b = geo.chars[i][1]
                c0, c1 = _body(old_text, old, i, p)
                d.append((b[0] + b[2]) / 2 - x0 - (o[0] + (c0 + c1) / 2 * math.cos(math.radians(p.rotation_deg))))
            med = float(np.median(d))
            if abs(med) > 0.25 * line_h:
                shift = med
            # A fit whose pitch differs from the print (two table cells read as
            # one line) drifts along it: no single shift suits every character,
            # and the median can even be small. Han characters fill their cells,
            # so the boxes around each one say where it goes.
            if (all(_kind(old_text[i]) == "han" for i in redraw_old)
                    and all(_kind(new_text[j]) == "han" for j in redraw_new)):
                offsets = [(b[0] + b[2]) / 2 - x0 - (o[0] + sum(_body(old_text, old, i, p)) / 2
                                                     * math.cos(math.radians(p.rotation_deg)))
                           for i, (_, b, _) in enumerate(geo.chars)]
                local = _han_drift(old_text, offsets)
                # better than any box: where the old glyph's ink is, against
                # where the fitted font would put that same character's
                local.update(_han_ink_offsets(ink, line_region, geo, old_text, old, p, o, off, line_h,
                                              sorted(redraw_old), local, offsets))
                if max(abs(local[i]) for i in redraw_old) > HAN_DRIFT * line_h:
                    shifts = {i: local[i] for i in redraw_old}
    # the area to erase: the redrawn characters' cells across the line's height
    region = np.zeros(crop.shape[:2], np.uint8)
    if span:
        span_x = float(qc[1][0] - qc[0][0]) or 1.0
        for i in redraw_old:
            c0, c1 = _body(old_text, old, i, p)
            # as much of the letter spacing on either side: all of a wide one, on
            # the right, would reach into what stands after the line
            room = min(max(0.0, p.tracking_px) / 2, SPACING_ERASED * line_h)
            c0, c1 = c0 - room, c1 + min(0.0, p.tracking_px) + room
            # pen extent -> fraction along the quad's top and bottom edges
            u0 = (_pen(o, c0, p.rotation_deg)[0] + shifts.get(i, shift) - qc[0][0]) / span_x
            u1 = (_pen(o, c1, p.rotation_deg)[0] + shifts.get(i, shift) - qc[0][0]) / span_x
            top0, top1 = qc[0] + (qc[1] - qc[0]) * u0, qc[0] + (qc[1] - qc[0]) * u1
            bot0, bot1 = qc[3] + (qc[2] - qc[3]) * u0, qc[3] + (qc[2] - qc[3]) * u1
            cv2.fillPoly(region, [np.round(np.array([top0, top1, bot1, bot0])).astype(np.int32)], 255)
    else:
        region = line_region
    region = cv2.dilate(region, _margin(3))
    if not ignore_stamp and _under_stamp(crop, region if span else line_region, _line_ink_color(crop, ink, line_region),
                    _paper(crop, ink, line_region)):
        return RasterOutcome("stamp", "the text to change lies under a stamp or seal"), None
    keep, push = None, 0.0
    if span and len(geo.chars) == len(old_text):
        # the unchanged characters' ink (by pieces) is never erased, even where
        # the fitted cells reach into it
        ys_ = np.nonzero(line_region.any(axis=1))[0]
        band = (int(ys_.min()), int(ys_.max()) + 1) if len(ys_) else (0, crop.shape[0])
        boxes_ = [tuple(v - (off[k % 2]) for k, v in enumerate(b)) for _, b, _ in geo.chars]
        own, keep = _ownership(ink, *_touching_points(ink, boxes_, old_text, redraw_old, band, line_h))
        # a changed glyph wider than its fitted cell is erased whole
        region = cv2.bitwise_or(region, own)
        # ... nor their soft edges, which the ink mask leaves out
        soft = cv2.bitwise_and(cv2.dilate(keep, np.ones((3, 3), np.uint8)), cv2.bitwise_not(own))
        keep = cv2.bitwise_or(keep, soft)
        region = cv2.bitwise_and(region, cv2.bitwise_not(keep))
        if not shifts and len(old_text) != len(new_text):
            # the shift lines up the middles of the old and the fitted text: a
            # fit wider than the print would start on the character before it
            push = _clear_of_kept(keep, boxes_, redraw_old, new_text, new, q2, pl.origin[0] + shift, redraw_new,
                                  line_h, _ink_start(ink, boxes_, old_text, min(redraw_old, default=0), band, line_h)
                                  if mode == "align_left" else None)
            over = pl.origin[0] + shift + push + pl.width - rx - max(0.0, free_right)
            if push > 0.5 and over > 0.5 and not allow_overflow:
                return RasterOutcome("overflow", f"the new text needs {over:.0f} px more than the free space",
                                     float(over)), None
    # (kept at one end, the text only grows or shrinks at the other)
    ends = (0.0 if mode == "align_left" else pl.origin[0] - o[0] + push,
            0.0 if mode == "align_right" else pl.origin[0] - o[0] + push + pl.width - old_w)
    seed = zlib.crc32(f"{geo.quad}|{old_text}|{new_text}".encode())
    try:
        interrupt.check()
        cleaned = _erase_with_context(pixels, crop, region, ink, line_h, seed, keep, off,
                                      ink_threshold, ink_inverted)
    except inpaint.ComplexBackground as e:
        return RasterOutcome("complex_background", str(e)), None
    if dry_run:
        return RasterOutcome("ok", overflow_px=pl.overflow_px, bbox=(x0, y0, x1, y1), ends=ends), None
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    bg_lum = float(np.median(gray[(ink == 0) & (line_region > 0)])) if ((ink == 0) & (line_region > 0)).any() else 255.0
    printed = _printed_tones(crop, x0, y0)
    tones = cv2.cvtColor(printed, cv2.COLOR_BGR2GRAY)
    ys_weight = np.nonzero(line_region.any(axis=1))[0]
    band_weight = ((int(ys_weight.min()), int(ys_weight.max()) + 1) if len(ys_weight)
                   else (0, crop.shape[0]))
    weight_boxes = [tuple(v - off[k % 2] for k, v in enumerate(b)) for _, b, _ in geo.chars]
    rule = cv2.dilate(inpaint.rules(ink, line_h), np.ones((3, 3), np.uint8))
    weight_ink = cv2.bitwise_and(ink, cv2.bitwise_not(rule))
    # a line in more than one colour is measured by the characters printed like
    # those that change: by all of it, a new character in a link comes out in
    # the black of the brackets around it, as pale as the link is
    other_ink, like_region, like_text = {}, line_region, old_text
    if span and len(geo.chars) == len(old_text):
        a, c = _shared(old_text, new_text)
        at = ([i for i in range(len(old_text)) if old_text[i] != new_text[i]] if len(old_text) == len(new_text)
              else list(range(a, len(old_text) - c)))
        if old_text == new_text:  # (made larger, or moved)
            at = range(len(old_text))
        elif not at:  # put in between two: like the one of its own kind
            beside = [i for i in (a - 1, a) if 0 <= i < len(old_text)]
            at = sorted(beside, key=lambda i: _kind(old_text[i]) != _kind(new_text[a]))
        other_ink = _other_inks(_char_inks(printed, tones, (weight_ink > 0) & (line_region > 0), weight_boxes,
                                           band_weight, bg_lum), at, bg_lum)
    if other_ink:
        like_region = cv2.bitwise_and(line_region, cv2.bitwise_not(
            _cells(weight_boxes, other_ink, band_weight, crop.shape)))
        like_text = "".join(" " if i in other_ink else ch for i, ch in enumerate(old_text))
    # the ink no lighter than the line's own strokes: a fit with a substitute
    # font makes up for its shapes with a lighter colour, and a line redrawn
    # with that colour comes out faded beside the ones left alone
    own = _stroke_color(printed, tones, ink, like_region, line_h, bg_lum)
    if own is not None and other_ink:  # (the fit's colour is a mix of the line's)
        p, q2 = p.with_(color=own), q2.with_(color=own)
    elif own is not None and abs(bg_lum - float(np.mean(own))) > abs(bg_lum - float(np.mean(p.color))):
        p, q2 = p.with_(color=own), q2.with_(color=own)
    bank = _bank(crop, ink, geo, old_text, p, o, off, p.color, bg_lum) if use_bank else {}
    out = cleaned
    banked = 0
    # new glyphs are no blurrier than the line's own edges: a fit with a
    # substitute font can drift to more blur to make up for its shapes
    strokes = (weight_ink > 0) & (like_region > 0)
    seen = _local_blur(gray, strokes, abs(bg_lum - float(np.mean(p.color))))
    qd = q2.with_(blur_sigma=seen) if 0 < seen < q2.blur_sigma else q2
    inkpen = Ink(crop, ink, cv2.dilate(line_region, np.ones((int(line_h) | 1, int(line_h) | 1), np.uint8)), seed + 1,
                 blur=qd.blur_sigma)
    start = (pl.origin[0] + shift + push, pl.origin[1])
    # against the old text drawn as the new will be: with the fit's blur (more,
    # for a substitute font) its strokes measure wider, and the new ones,
    # thinned to match, come out faint
    pw = p.with_(blur_sigma=qd.blur_sigma)
    rendered_old = composite(np.zeros(crop.shape, np.uint8), render(old_text, pw),
                             pw.with_(color=(255, 255, 255)), o)[:, :, 0]
    han_blur, han_color = _han_blur(qd.blur_sigma), p.color
    if any(_kind(new_text[i]) == "han" for i in redraw_new):
        plain = p.with_(blur_sigma=0.0, color=(255, 255, 255))
        sharp = composite(np.zeros(crop.shape, np.uint8), render(old_text, plain), plain, o)[:, :, 0]
        seen_ink = _han_ink(gray, (like_region > 0) & (rule == 0), sharp.astype(np.float32) / 255, bg_lum)
        if seen_ink is not None:
            han_blur, han_color = _han_blur(seen_ink[0]), _toned(p.color, inkpen.paper, seen_ink[1])
    lent = _lent_color(tones, weight_boxes, like_text, band_weight, inkpen.paper, p.color)

    def ink_at(i: int, color):
        """``color`` (of the characters that change) for the new character ``i``, or
        where the line has another ink that of the character it was, or replaces."""
        a, c = _shared(old_text, new_text)
        k = (i if i < a or len(old_text) == len(new_text)
             else i - len(new_text) + len(old_text) if i >= len(new_text) - c else None)
        if k not in other_ink:
            return color
        full = [float(np.mean(inkpen.paper)) - float(np.mean(v)) for v in (color, p.color, other_ink[k])]
        return _toned(other_ink[k], inkpen.paper, full[2] * full[0] / max(full[1], 1.0))

    weights = {}
    for kind in ("digit", "han"):
        if not any(_kind(c) == kind for c in old_text):
            continue
        area = _kind_region(crop.shape, like_region, weight_boxes, old_text, kind,
                            band_weight, line_h)
        # (Han compared as soft as it will be drawn: at another blur its strokes are of another width and tone)
        ratio = (_han_ink_weight(gray, weight_ink, weight_boxes, like_text, band_weight, p.with_(blur_sigma=han_blur),
                                 bg_lum, float(np.mean(han_color)), line_h)
                 if kind == "han" else None)
        if ratio is None:
            ratio = _ink_weight(gray, area, weight_ink, bg_lum, float(np.mean(p.color)), rendered_old, line_h)
        if (abs(ratio[0] - 1.0) > WEIGHT_TOLERANCE
                or abs(ratio[1] - 1.0) > WEIGHT_TOLERANCE / 2):
            weights[kind] = ratio
    copies = {}
    if span and len(old_text) == len(new_text) == len(geo.chars) and q2 == p and _clean_paper(crop, ink, line_region):
        copies = _han_copies(crop, ink, line_region, geo, old_text, new_text, redraw_new, off, bg_lum, line_h)
    feet = {k: _foot(pixels, geo.quad, geo.chars, k)
            for k in {_kind(c) for c, d in (donors or {}).items() if "drop" in d} if len(geo.chars) == len(old_text)}
    currency_alignment = None
    old_currency = next((i for i, ch in enumerate(old_text)
                         if any(_currency_equivalent(ch, candidate) for candidate in ("¥", "￥"))), None)
    new_currency = next((i for i, ch in enumerate(new_text)
                         if any(_currency_equivalent(ch, candidate) for candidate in ("¥", "￥"))), None)
    if (old_currency is not None and new_currency is not None and old_currency in redraw_old
            and new_currency in redraw_new and old_currency < len(geo.chars)):
        b = geo.chars[old_currency][1]
        bx0 = max(0, int(np.floor(b[0] - off[0])))
        bx1 = min(crop.shape[1], int(np.ceil(b[2] - off[0])))
        cols = np.nonzero(ink[band_weight[0]:band_weight[1], bx0:bx1].any(axis=0))[0] if bx1 > bx0 else []
        if len(cols):
            currency_alignment = (new_currency, bx0 + (cols[0] + cols[-1] + 1) / 2)
    for i, ch in enumerate(new_text):
        interrupt.check()
        if ch.isspace() or i not in redraw_new:
            continue
        cx, cy = _pen(start, new.char_x[i], q2.rotation_deg)
        if shifts:
            cx += shifts[min(shifts, key=lambda k_: abs(k_ - i))] - shift
        if ch in bank and abs(q2.h_scale - p.h_scale) < 1e-6 and abs(q2.size_px - p.size_px) < 1e-6:
            alpha, dx, dy = bank[ch]
            ax, ay = int(round(cx + dx)), int(round(cy + dy))
            h, w = alpha.shape
            if 0 <= ax and 0 <= ay and ax + w <= out.shape[1] and ay + h <= out.shape[0]:
                out = inkpen.draw_alpha(out, alpha, ax, ay, ink_at(i, p.color), copied=True)
                banked += 1
                continue
        if i in copies:
            alpha, ax, ay, color = copies[i]
            if other_ink:  # (cut from a character that may be in another ink)
                color = ink_at(i, lent)
            out = inkpen.draw_alpha(out, alpha, ax, ay, color, copied=True)
            banked += 1
            continue
        han = _kind(ch) == "han"
        draw_params = qd.with_(blur_sigma=han_blur, color=han_color) if han else qd
        draw_params = draw_params.with_(color=ink_at(i, draw_params.color))
        r = render(ch, draw_params)
        if currency_alignment is not None and currency_alignment[0] == i:
            cols = np.nonzero(_solid(r.coverage).any(axis=0))[0]
            if len(cols):
                # ASCII yen and fullwidth yen have different font advances.
                # Keep the replacement centred on the source symbol so the
                # narrower spelling cannot drift into a nearby table rule.
                cx = currency_alignment[1] - ((cols[0] + cols[-1] + 1) / 2 - r.origin[0])
        if donors and ch in donors:
            # the page's own glyph (another line), in the place and at the
            # ink height the fitted rendering gives this character
            on = _solid(r.coverage)
            rows, cols = np.nonzero(on.any(axis=1))[0], np.nonzero(on.any(axis=0))[0]
            if len(rows) and len(cols) and donors[ch]["ink_h"] >= DONOR_MIN_SCALE * (rows[-1] - rows[0] + 1):
                d = donors[ch]
                alpha, l_, t_, r_, b_ = _donor_alpha(d, float(rows[-1] - rows[0] + 1))
                stand = feet.get(_kind(ch)) if "drop" in d else None
                if ch.isdigit() and stand is None and not _right_size(alpha > 0.3, _drawn_height(r.coverage), line_h):
                    out = inkpen.draw(out, r, draw_params, (cx, cy))
                    continue
                gx = cx - r.origin[0] + (cols[0] + cols[-1] + 1) / 2
                gb = cy - r.origin[1] + rows[-1] + 1
                ax, ay = int(round(gx - (l_ + r_) / 2)), int(round(gb - b_))
                if d.get("same"):
                    if stand is not None:
                        gb = stand + _slope(geo.quad) * (gx + off[0]) + d["drop"] - off[1]
                    ax, ay = _on_grid(gx - (l_ + r_) / 2, off[0]), _on_grid(gb - b_, off[1])
                out = inkpen.draw_alpha(out, alpha, ax, ay, ink_at(i, lent), copied=True)
                banked += 1
                continue
        weight = weights.get(_kind(ch))
        if weight is not None:
            r = replace(r, coverage=_match_weight(r.coverage, *weight, match_width=not han))
        if han:
            # A fractional warp at image resolution washes out the thin strokes
            # in printed Han: placed at an integer pixel origin.
            ax, ay = int(round(cx - r.origin[0])), int(round(cy - r.origin[1]))
            out = inkpen.draw_alpha(out, r.coverage * draw_params.opacity, ax, ay, draw_params.color)
            continue
        out = inkpen.draw(out, r, draw_params, (cx, cy))
    result = pixels.copy()
    result[y0:y1, x0:x1] = out
    return RasterOutcome("ok", overflow_px=pl.overflow_px, bbox=(x0, y0, x1, y1), banked=banked, ends=ends), result
