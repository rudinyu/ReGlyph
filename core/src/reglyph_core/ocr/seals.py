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
are never changed. Image edits under a seal are refused unless the user
judges there is none (``render.raster_edit._under_stamp``, ADR 0004);
a seal's own content is never edited (``seal_content``).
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


def _hue_mask(hsv: np.ndarray, ranges, least: int = MIN_SAT) -> np.ndarray:
    h, s, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    m = np.zeros(h.shape, bool)
    for lo, hi in ranges:
        m |= (h >= lo) & (h <= hi)
    return m & (s >= least) & (v >= MIN_VAL)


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


# ---------------------------------------------------------------- is this the seal itself?

PALE_SAT = 35  # HSV saturation of thin strokes in seal ink
TEXT_SHARE = 0.6  # of a line's ink in a seal colour: the line is printed in that ink
FRAME_LENGTH = 1.8  # in line heights (a detected box is roomy): a frame or ring stroke is at least this long
DEFAULT_LINE_PX = 24.0  # where nothing was read under the point
FRAME_FILL = 0.35  # share of its box a frame fills, with the characters that touch it
REACH = 8.0  # line heights around the text in which its frame is looked for
PIECE_LENGTH = 1.2  # ... and each piece of a worn one this long: longer than a character
NEAR_PX = 8
BLACK_DARKER = 60  # gray levels under the paper, with little colour: black print
BLACK_MAX_SAT = 50
BLACK_MIN_PX = 20
BOX_SIDE = 0.7  # a level box: straight sides along this share of its width and height
BOX_ASPECT = 1.5  # ... and clearly wider than tall (or taller than wide): a form's box, not a chop
FORM_LINES = 5.5  # line heights: a box this tall may be a table or a list
PAGE_LINES = 9.0  # ... and this tall it is no chop, whatever is in it
RAGGED = 1.0  # line heights the ends of the lines in a list differ by; a chop's are centred
MAX_TILT = 3.0  # degrees a page may be scanned askew: a table or a list is told as one up to this
SCAN_TILT = 1.5  # ... and a plain oblong box up to this: a stamp is seldom that straight
BEYOND = 0.3  # share of a frame that is not part of the line of text itself
DIRECTIONS = 36
PART = 0.18  # ... and at least one piece of a worn one
AROUND_WORN = 0.6  # ... all pieces of a worn one together
BOTH = 0.3  # ... above the line and below it alike, where the line hides the rest
AROUND = 0.55  # share of the directions in which a frame stands around the text it belongs to


def _rules(m: np.ndarray, length: int) -> int:
    """Straight level lines across most of a box (its own two sides too)."""
    k = max(3, int(BOX_SIDE * length))
    runs = cv2.erode(m.astype(np.uint8), np.ones((1, k), np.uint8), borderType=cv2.BORDER_CONSTANT, borderValue=0)
    rows = np.flatnonzero(cv2.dilate(runs.any(axis=1).astype(np.uint8)[:, None], np.ones((7, 1), np.uint8)))
    return 0 if not len(rows) else 1 + int((np.diff(rows) > 1).sum())


def _list(ink: np.ndarray, lh: float) -> bool:
    """Whether the lines of text in a box start together and end apart, as in a list or a notice.
    (``ink``: what is printed in the box in its colour.)"""
    edge = max(4, int(0.35 * lh))
    inner = ink[edge:-edge, edge:-edge]
    if min(inner.shape, default=0) < lh:
        return False
    rows = cv2.morphologyEx((inner.sum(axis=1) > 1).astype(np.uint8)[:, None], cv2.MORPH_CLOSE, np.ones((3, 1), np.uint8))
    n, _, stats, _ = cv2.connectedComponentsWithStats(rows, connectivity=8)
    ends = []
    for i in range(1, n):
        y, h = stats[i][1], stats[i][3]
        if h >= 0.35 * lh:
            xs = np.flatnonzero(inner[y:y + h].any(axis=0))
            ends.append((xs[0], xs[-1]))
    if len(ends) < 3:
        return False
    starts, stops = np.array(ends, float).T
    return float(np.ptp(starts)) < 0.4 * lh and float(np.ptp(stops)) > RAGGED * lh


def _upright(m: np.ndarray, ink: np.ndarray | None) -> tuple[np.ndarray, np.ndarray | None, float]:
    """A box turned a little, as on a page scanned askew, set upright; and by how much (degrees)."""
    ys, xs = np.nonzero(m)
    (cx, cy), (bw, bh), angle = cv2.minAreaRect(np.column_stack([xs, ys]).astype(np.float32))
    angle = (angle + 45) % 90 - 45
    if not 0.15 < abs(angle) <= MAX_TILT:
        return m, ink, 0.0
    h, w = m.shape
    turn = cv2.getRotationMatrix2D((cx, cy), angle, 1.0)

    def turned(a: np.ndarray) -> np.ndarray:
        big = cv2.warpAffine(a.astype(np.uint8) * 255, turn, (w, h), flags=cv2.INTER_LINEAR) > 90
        ys, xs = np.nonzero(big_m) if a is not m else np.nonzero(big)
        return big[ys.min():ys.max() + 1, xs.min():xs.max() + 1]

    big_m = cv2.warpAffine(m.astype(np.uint8) * 255, turn, (w, h), flags=cv2.INTER_LINEAR) > 90
    if not big_m.any():
        return m, ink, 0.0
    return turned(m), None if ink is None else turned(ink), float(angle)


def _form_box(m: np.ndarray, lh: float, ink: np.ndarray | None = None) -> bool:
    """A level box of a form: a table, a list, a notice, the border of a page. Turned frames, rings,
    ovals and level square chops are not. (``m``: the shape; ``ink``: all ink of its colour there.)"""
    if _wide_level_box(m):
        return True
    m, ink, tilt = _upright(m, ink)
    if 0 < abs(tilt) <= SCAN_TILT and _wide_level_box(m):
        return True
    h, w = m.shape
    across, down = _rules(m, w), _rules(m.T, h)
    if across < 2 or down < 2:
        return False
    if min(h, w) >= PAGE_LINES * lh or min(h, w) >= FORM_LINES * lh and across > 2 and down > 2:
        return True
    return ink is not None and _list(ink, lh)


def _surrounds(shape: np.ndarray, at: tuple[int, int], q: np.ndarray | None, point: tuple[float, float],
               lh: float, page: tuple[int, int]) -> np.ndarray:
    """In which directions from the middle of the line (or from the point clicked) a shape stands:
    all of them for a frame around it, less than half for a seal beside it. ``at``: where the mask
    ``shape`` is. None of them for the line itself, run together with its underline."""
    seen = np.zeros(DIRECTIONS, bool)
    size = int(shape.sum())
    if q is not None:
        line = np.zeros(shape.shape, np.uint8)
        cv2.fillPoly(line, [np.round(q - np.float32(at)).astype(np.int32)], 1)
        k = 2 * max(1, int(0.2 * lh)) + 1
        shape = shape & (cv2.dilate(line, np.ones((k, k), np.uint8)) == 0)
        point = q.mean(axis=0)
    ys, xs = np.nonzero(shape)
    if not len(xs) or len(xs) < BEYOND * size:
        return seen
    dx, dy = xs + at[0] - float(point[0]), ys + at[1] - float(point[1])
    seen[(np.arctan2(dy, dx) / (2 * np.pi) * DIRECTIONS).astype(int) % DIRECTIONS] = True
    for k in (1, 2):  # over short gaps, where the ink is worn
        seen = seen | (np.roll(seen, k) & np.roll(seen, k - 3))
    way = (np.arange(DIRECTIONS) + 0.5) * 2 * np.pi / DIRECTIONS
    ways = np.column_stack([np.cos(way), np.sin(way)])
    far = float(np.percentile(np.hypot(dx, dy), 90))
    if q is not None:
        # a line as wide as its seal hides the frame at its ends; the frame shows above and below then
        along, down = (q[1] + q[2] - q[0] - q[3]) / 4, (q[2] + q[3] - q[0] - q[1]) / 4
        u, v = ways @ along / max(1.0, float(along @ along)), ways @ down / max(1.0, float(down @ down))
        above, below = v < -1e-9, v > 1e-9
        if min(seen[above].mean(), seen[below].mean()) >= BOTH:
            seen = seen | (np.maximum(np.abs(u), np.abs(v)) * far < 1.0)
    h, w = shape.shape
    if at[0] > 2 and at[1] > 2 and at[0] + w < page[1] - 2 and at[1] + h < page[0] - 2:
        return seen
    # a frame cut off by the edge of the picture
    ends = np.float32(point) + far * ways
    return seen | (ends < 0).any(axis=1) | (ends[:, 0] >= page[1]) | (ends[:, 1] >= page[0])


def _wide_level_box(m: np.ndarray) -> bool:
    """A level, oblong rectangle: what tables and forms draw in colour. Turned
    frames, rings, ovals and square chops are not."""
    h, w = m.shape
    if max(h, w) <= BOX_ASPECT * min(h, w):
        return False

    def side(a: np.ndarray, length: int) -> bool:  # a long run along rows, near either end
        k = max(3, int(BOX_SIDE * length))
        runs = cv2.erode(a.astype(np.uint8), np.ones((1, k), np.uint8), borderType=cv2.BORDER_CONSTANT,
                         borderValue=0)
        edge = max(1, a.shape[0] // 5)
        return bool(runs[:edge].any() or runs[-edge:].any())

    return side(m, w) and side(m.T, h)


def _has_frame(m: np.ndarray, lh: float, q: np.ndarray | None, point: tuple[float, float]) -> bool:
    """A large, mostly empty shape (a frame corner, a ring) in the seal-colour
    mask around the text: what a stamp has. A single rule (an underline) is not
    enough, nor the box of a form, nor a seal beside the text."""
    joined = cv2.morphologyEx(m.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    n, lab, stats, _ = cv2.connectedComponentsWithStats(joined, connectivity=8)
    r = REACH * lh
    near = (stats[:, 0] < point[0] + r) & (stats[:, 0] + stats[:, 2] > point[0] - r) \
        & (stats[:, 1] < point[1] + r) & (stats[:, 1] + stats[:, 3] > point[1] - r) \
        & (stats[:, 2:4].max(axis=1) >= PIECE_LENGTH * lh)
    frame, seen = False, np.zeros(DIRECTIONS, bool)
    for i in np.flatnonzero(near[1:]) + 1:
        x, y, w, h, area = stats[i]
        shape = lab[y:y + h, x:x + w] == i
        ways = _surrounds(shape, (x, y), q, point, lh, m.shape)
        if (area < 0.5 * w * h or min(w, h) < 0.4 * lh) and max(w, h) < 2 * r:
            seen |= ways
        if max(w, h) < FRAME_LENGTH * lh or not ways.any() or _form_box(shape, lh, m[y:y + h, x:x + w]):
            continue
        ys, xs = np.nonzero(shape)
        (_, _), (a, b), _ = cv2.minAreaRect(np.column_stack([xs, ys]).astype(np.float32))
        if min(a, b) >= 0.8 * lh and area < FRAME_FILL * a * b:
            if ways.mean() >= AROUND:
                return True  # a corner, ring or frame: large and mostly empty
            frame |= bool(ways.mean() >= PART)
    return frame and bool(seen.mean() >= AROUND_WORN)  # a worn frame is in pieces


def seal_content(img: np.ndarray, point: tuple[float, float], quad: np.ndarray | None = None) -> bool:
    """Whether what stands at ``point`` (pixels) is a seal's own content: the
    line read there (``quad``) is printed in red or blue ink, or nothing was
    read and the point is on such ink, and that ink belongs to a framed stamp.
    Black text under a seal is not seal content."""
    if img.ndim != 3:
        return False
    H, W = img.shape[:2]
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    px, py = point
    lh, q = DEFAULT_LINE_PX, None
    if quad is not None:
        q = np.asarray(quad, np.float32)
        lh = max(8.0, min(float(np.linalg.norm(q[3] - q[0])), float(np.linalg.norm(q[1] - q[0]))))
    for ranges in (RED_HUES, BLUE_HUES):
        ink = _hue_mask(hsv, ranges)
        if quad is not None:
            inside = np.zeros((H, W), np.uint8)
            cv2.fillPoly(inside, [np.round(q).astype(np.int32)], 1)
            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            area = inside > 0
            if not area.any():
                continue
            paper = float(np.percentile(gray[area], 85))
            marks = area & ((gray < paper - 30) | ink)
            # small print in a compressed picture has lost much of its colour
            if marks.sum() < 10 or _hue_mask(hsv, ranges, PALE_SAT)[marks].mean() < TEXT_SHARE:
                continue
        else:
            near = (slice(max(0, int(py) - NEAR_PX), int(py) + NEAR_PX + 1),
                    slice(max(0, int(px) - NEAR_PX), int(px) + NEAR_PX + 1))
            if not ink[near].any():
                continue
            # a click on black print that a stamp runs across is not on the stamp
            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            black = (gray[near] < float(np.percentile(gray, 85)) - BLACK_DARKER) & (hsv[..., 1][near] < BLACK_MAX_SAT)
            if black.sum() >= BLACK_MIN_PX:
                continue
        for s, m in find(img):
            x0, y0, x1, y1 = s.box
            if x0 <= px < x1 and y0 <= py < y1 and not _form_box(m[y0:y1, x0:x1], lh, ink[y0:y1, x0:x1]) \
                    and _surrounds(m[y0:y1, x0:x1], (x0, y0), q, point, lh, (H, W)).mean() >= AROUND:
                return True
        # thin rules in a compressed picture are pale in places: whole, they show what they belong to
        if _has_frame(_hue_mask(hsv, ranges, PALE_SAT), lh, q, point):
            return True
    return False
