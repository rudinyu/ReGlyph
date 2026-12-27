"""Changing text in a picture by copying the page's own letters, one character cell at
a time, instead of drawing them with a font.

Small print on a fax or a 150 dpi scan is a typewriter's or a printer's: no installed
font drawn that small matches its shapes, weight and grey, so redrawn digits looked
thinner and fainter than the ones beside them. Here every character that changes is
the pixels of the same character elsewhere: on the line itself first, else one the
user framed, else on another line of the page of about the same height, else, when
the user keeps one, from the glyph library (``render.glyph_library``: letters of other
pages printed the same way, carried in the edit as pictures).

Where a character's cell is: a typewriter's line (and a fax printer's) is monospaced,
characters on cells one pitch apart, and OCR's boxes are rough, so such a line's cells
are an even grid fitted to its ink. Other lines are not even (printed receipts that set
full-width Han beside half-width digits, proportional print) or so tight that a
pitch-wide cell takes in the edges of its neighbours (a 19-digit account number 6 px a
digit): there each character's cell is its own ink, the line split between characters
where it has least ink; only that ink is erased, the letters beside it are kept from the
erasing's soft edge, and the new letter is set on the middle of the old one's ink.
Numbers are anchored on the right, text on the left; only cells added or taken away are
placed one pitch from their neighbours.

``plan`` measures the line and picks the sources; ``apply_ops`` replays the result
(copies the pieces first, then erases, then lays them on, darker wins), so a commit
and every later replay give the same pixels.
"""

from __future__ import annotations

import math
import statistics
import unicodedata

import cv2
import numpy as np

from .raster_edit import RasterOutcome, _erase_box, _ink_box, _ink_gray, inpaint, line_print, same_ink

DIGITISH = set("0123456789,.-+$¥￥€£%")
DESCENDERS = set("gjpqyQ")
MARKS = set(".,'-")
EVEN_RESIDUAL = 0.25  # the most an even line's ink may stray from its grid, in pitches


class MissingGlyphs(ValueError):
    def __init__(self, chars: str):
        super().__init__(f"the page has no {chars} to copy: frame one with Take from the page")
        self.chars = chars

    def library_hint(self) -> str:
        """The message when the user keeps no glyph library: turning it on may find them later."""
        chars = self.chars
        return f"the page has no {chars} to copy: frame one with Take from the page, or turn on the glyph library in Plugins"


def _b64(a: bytes) -> str:
    import base64

    return base64.b64encode(a).decode("ascii")


def _centre(box) -> float:
    return (box[0] + box[2]) / 2


def _wide(c: str) -> bool:
    """A full-width character (Han, kana, full-width signs): a square of its own."""
    return unicodedata.east_asian_width(c) in "WF"


def _baseline(pixels, lchars, centres, pitch, lt, lb) -> float | None:
    """The line's baseline: the median bottom of the ink of its letters and digits."""
    bottoms = []
    for (c, _b, _f), cx in zip(lchars, centres):
        if c.isalnum() and c not in "gjpqy":
            box = _ink_box(pixels, (cx - pitch / 2, lt - 1, cx + pitch / 2, lb + 1))
            if box is not None:
                bottoms.append(box[3])
        if len(bottoms) >= 9:
            break
    return float(statistics.median(bottoms)) if bottoms else None


def _grid(pixels, chars, centres, pitch, top, bottom) -> tuple[list[float], bool]:
    """The cells' centres on an even grid fitted to the ink of the characters: OCR's
    boxes are approximate, typewriter cells are not. A wide gap (two columns read as
    one line) starts another grid. Also whether the line is even: every part with ink
    enough to tell fits a grid, its ink at most ``EVEN_RESIDUAL`` pitch off it."""
    groups, start = [], 0
    for i in range(1, len(centres) + 1):
        if i == len(centres) or centres[i] - centres[i - 1] > 1.6 * pitch:
            groups.append((start, i))
            start = i
    out, even = list(centres), True
    for a, b in groups:
        pts = []
        for i in range(a, b):
            if not chars[i][0].strip():
                continue
            box = _ink_box(pixels, (centres[i] - pitch / 2, top - 1, centres[i] + pitch / 2, bottom + 1))
            if box is not None and chars[i][0] not in MARKS:  # marks do not fill their cell's middle
                pts.append((i - a, (box[0] + box[2]) / 2))
        if len(pts) >= 2:
            xs = np.array([k for k, _ in pts], np.float64)
            ys = np.array([c for _, c in pts], np.float64)
            step, first = np.polyfit(xs, ys, 1)
            if 0.6 * pitch < step < 1.5 * pitch:
                out[a:b] = [float(first + k * step) for k in range(b - a)]
                if np.abs(ys - (first + xs * step)).max() > EVEN_RESIDUAL * pitch:
                    even = False
            else:
                even = False
    return out, even


def _cuts(prof: np.ndarray, start: int, end: int, aims: list[float], h: float) -> list[int]:
    """Where a line's characters begin and end: n + 1 cuts (``aims``: OCR's, from the
    first character's left to the last one's right) that go through the least ink, give
    every character some ink and widths like OCR's, leave out little ink (a bracket OCR
    did not read) and, all else equal, lie nearest OCR's: its boxes drift, on a
    receipt's 5 px digits by a whole digit. ``prof``: ink per column; a cut at x splits
    columns x - 1 and x; ``start``/``end``: the line's first and past its last inked
    column."""
    n = len(aims) - 1
    W = len(prof)
    xs = np.arange(W + 1)
    filled = np.concatenate([[0], np.cumsum(prof)])
    columns = np.concatenate([[0], np.cumsum(prof > 0)])
    left = np.concatenate([[0], prof])  # ink of the column before each cut
    right = np.concatenate([prof, [0]])
    through = np.minimum(left, right).astype(np.float64)
    hollow = 4.0 * h  # a character given no ink at all
    skip = 0.5  # per inked column given to no character
    pull, size = 0.1, 0.3  # per pixel off OCR's place, off OCR's width
    big = 1e18
    outside = (xs < start) | (xs > end)
    cost = skip * (columns - columns[start]) + through + pull * np.abs(xs - aims[0])
    cost[outside] = big
    back = []
    for k in range(n):
        want = aims[k + 1] - aims[k]
        best, arg = np.full(W + 1, big), np.zeros(W + 1, np.int64)
        for w in range(1, min(int(max(3 * want, 1.6 * h)) + 2, W) + 1):
            c = np.full(W + 1, big)
            c[w:] = cost[:-w] + size * abs(w - want) + hollow * ((filled[w:] - filled[:-w]) <= 0)
            better = c < best
            best[better], arg[better] = c[better], xs[better] - w
        cost = best + through + pull * np.abs(xs - aims[k + 1])
        cost[outside] = big
        back.append(arg)
    total = cost + skip * (columns[end] - columns)
    x = int(np.argmin(total))
    cuts = [x]
    for arg in reversed(back):
        x = int(arg[x])
        cuts.append(x)
    return cuts[::-1]


def _cells(pixels, chars, top: float, bottom: float, left: float, right: float) -> list:
    """Each character's own ink, measured rather than assumed one pitch wide: the ink of
    the line (pieces whose middle is on it; table rules left out), split between the
    characters by ``_cuts``. Gives per character (ink box, (x0, x1) of the columns that
    are its) or None (a space, no ink)."""
    H, W = pixels.shape[:2]
    out: list = [None] * len(chars)
    idx = [i for i, (c, _b, _f) in enumerate(chars) if c.strip()]
    h = max(1.0, bottom - top)
    if not idx:
        return out
    ax0 = int(max(0, math.floor(min(left, min(chars[i][1][0] for i in idx)) - 2)))
    ax1 = int(min(W, math.ceil(max(right, max(chars[i][1][2] for i in idx)) + 2)))
    my = int(h) + 2
    ay0, ay1 = int(max(0, math.floor(top) - my)), int(min(H, math.ceil(bottom) + my))
    if ax1 - ax0 < 2 or ay1 - ay0 < 2:
        return out
    gray = _ink_gray(pixels[ay0:ay1, ax0:ax1]).astype(np.float32)
    line = gray[max(0, int(top) - ay0):max(1, int(math.ceil(bottom)) - ay0)]
    paper, dark = float(np.percentile(line, 90)), float(np.percentile(line, 2))
    if paper - dark < 40:
        return out
    on = (gray < paper - 0.4 * (paper - dark)).astype(np.uint8)
    # a table's rules: long straight runs of ink, not letters
    n = max(15, int(3 * h))
    ruled = cv2.morphologyEx(on, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (n, 1)))
    ruled |= cv2.morphologyEx(on, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(15, int(2 * h)))))
    on[cv2.dilate(ruled, np.ones((3, 3), np.uint8)) > 0] = 0
    count, lab, stats, cents = cv2.connectedComponentsWithStats(on, connectivity=8)
    mine = np.zeros(count, bool)
    for k in range(1, count):
        w, hh = stats[k][cv2.CC_STAT_WIDTH], stats[k][cv2.CC_STAT_HEIGHT]
        if stats[k][cv2.CC_STAT_AREA] < 2 or not top - 1 <= cents[k][1] + ay0 <= bottom + 1:
            continue
        if hh > 1.6 * h and w < 0.25 * h:
            continue  # what is left of a rule
        mine[k] = True
    ink = mine[lab]
    # a letter's rows: the line's, and a little over (accents, descenders)
    ry0, ry1 = max(0, int(top - 0.3 * h) - ay0), min(ay1 - ay0, int(math.ceil(bottom + 0.3 * h)) - ay0)
    ink[:ry0] = False
    ink[ry1:] = False
    prof = ink.sum(axis=0)
    lo = int(max(0, math.floor(left) - 2 - ax0))
    hi = int(min(len(prof), math.ceil(right) + 2 - ax0))
    cols = np.flatnonzero(prof[lo:hi]) + lo
    if len(cols) == 0:
        return out
    start, end = int(cols[0]), int(cols[-1]) + 1
    cs = [_centre(chars[i][1]) - ax0 for i in idx]
    if len(idx) > 1:
        mids = [(a + b) / 2 for a, b in zip(cs, cs[1:])]
        aims = [2 * cs[0] - mids[0]] + mids + [2 * cs[-1] - mids[-1]]
        edges = _cuts(prof, start, end, aims, h)
    else:
        edges = [start, end]
    for k, i in enumerate(idx):
        x0, x1 = edges[k], max(edges[k], edges[k + 1])
        ys, xs = np.nonzero(ink[:, x0:x1])
        if len(xs) == 0:
            continue
        box = (ax0 + x0 + int(xs.min()), ay0 + int(ys.min()), ax0 + x0 + int(xs.max()) + 1, ay0 + int(ys.max()) + 1)
        out[i] = (box, (ax0 + x0, ax0 + x1))
    return out


def _bases(chars, cells) -> tuple[float | None, float | None]:
    """The line's baselines from its cells: the median bottom of its letters and digits
    (no descenders), and of its full-width characters, which go lower."""
    half, wide = [], []
    for (c, _b, _f), cell in zip(chars, cells):
        if cell is None or not c.isalnum():
            continue
        if _wide(c):
            wide.append(cell[0][3])
        elif _sits(c):
            half.append(cell[0][3])
    med = lambda v: float(statistics.median(v)) if v else None  # noqa: E731
    return med(half), med(wide)


def _sits(c: str) -> bool:
    """A half-width letter or digit whose ink ends on the baseline."""
    return c.isalnum() and not _wide(c) and c not in DESCENDERS


def _base_for(c: str, bases, fallback: float) -> float:
    half, wide = bases
    first, second = (wide, half) if _wide(c) else (half, wide)
    return first if first is not None else second if second is not None else fallback


def _whole(chars, cells) -> list:
    """The cells fit to copy from: a cell much wider than the line's other letters of
    its kind (half- or full-width) has more than its character in it, such as a
    bracket OCR did not read."""
    widths: dict[bool, list[int]] = {False: [], True: []}
    for (c, _b, _f), cell in zip(chars, cells):
        if cell is not None and c.isalnum():
            widths[_wide(c)].append(cell[0][2] - cell[0][0])
    usual = {k: statistics.median(v) for k, v in widths.items() if len(v) >= 2}
    return [cell if cell is not None and (_wide(c) not in usual or cell[0][2] - cell[0][0] <= 1.5 * usual[_wide(c)])
            else None for (c, _b, _f), cell in zip(chars, cells)]


def _clip(box, cols, pad: int = 1) -> list[float]:
    """``box`` widened by ``pad``, but not past the columns that are its character's."""
    return [max(box[0] - pad, cols[0]), box[1] - pad, min(box[2] + pad, cols[1]), box[3] + pad]


def _held(pixels, chars, centres, pitch, top, bottom, cells) -> bool:
    """Whether the even grid's cells hold their characters: every cell finds all of its
    character's ink, and its erasing stays off the ink of the characters beside it. That
    reaches past the ink by the pixel its box is padded by, the pixel its region is
    widened by and the soft edge ``inpaint.erase`` takes along (2 px or more), so a line
    whose characters are that close (a 19-digit account number set 1 px apart) does not
    hold."""
    found = [(i, cell[0]) for i, cell in enumerate(cells) if cell is not None]
    for k, (i, own) in enumerate(found):
        box = _ink_box(pixels, (centres[i] - pitch / 2, top - 1, centres[i] + pitch / 2, bottom + 1))
        if box is None:
            if chars[i][0] in MARKS:  # too thin for it to find: as it always was
                continue
            return False
        if box[0] > own[0] + 1 or box[2] < own[2] - 1:
            return False
        reach = 2 + max(2, int(round(0.06 * max(box[3] - box[1] + 2, 8))))
        e = (box[0] - reach, box[1] - reach, box[2] + reach, box[3] + reach)
        for _j, n in found[max(0, k - 1):k] + found[k + 1:k + 2]:
            if e[0] < n[2] and n[0] < e[2] and e[1] < n[3] and n[1] < e[3]:
                return False
    return True


def plan(pixels: np.ndarray, quad, chars, old_text: str, new_text: str, anchor: str | None = None,
         picked: dict | None = None, page_lines=(), library=None) -> dict:
    """``quad``/``chars``: the line in the picture's pixels (chars as (char, box, conf));
    ``picked``: char -> box the user framed; ``page_lines``: other lines as (quad, chars);
    ``library``: (chars, Style, line glyphs) -> char -> sample, the glyph library's ``lookup``, asked
    last. Gives the operations, or raises MissingGlyphs naming the characters found nowhere."""
    if len(chars) != len(old_text) or len(chars) < 2:
        raise ValueError("the line's characters were not read one by one: change it as text instead")
    q = np.array(quad, np.float32)
    top, bottom = float(q[:, 1].min()), float(q[:, 1].max())
    left, right = float(q[:, 0].min()), float(q[:, 0].max())
    centres = [_centre(b) for _c, b, _f in chars]
    steps = [b - a for a, b in zip(centres, centres[1:]) if b > a]
    pitch = statistics.median(steps) if steps else (bottom - top) * 0.6
    grid, even = _grid(pixels, chars, centres, pitch, top, bottom)
    cells = _cells(pixels, chars, top, bottom, left, right)
    # an even line whose grid cells keep off their neighbours: as a typewriter's
    gridded = even and _held(pixels, chars, grid, pitch, top, bottom, cells)
    if gridded:
        centres = grid
        base = _baseline(pixels, chars, centres, pitch, top, bottom) or bottom
        bases = (base, base)
    else:
        centres = [_centre(cell[0]) if cell is not None else cx for cell, cx in zip(cells, centres)]
        inked = [(i, cx) for i, cx in enumerate(centres) if cells[i] is not None]
        half = [b - a for (i, a), (j, b) in zip(inked, inked[1:])
                if j == i + 1 and b > a and not _wide(chars[i][0]) and not _wide(chars[j][0])]
        if half:  # the pitch of cells added or taken away: the half-width characters'
            pitch = statistics.median(half)
        bases = _bases(chars, cells)
        base = _base_for("0", bases, bottom)
        whole = _whole(chars, cells)
    if anchor not in ("left", "right"):
        changed = {c for c in new_text} ^ {c for c in old_text}
        anchor = "right" if changed and changed <= DIGITISH | {" "} else "left"
    shift = len(new_text) - len(old_text)

    def old_index(j: int) -> int:  # the old cell under new character j
        return j - shift if anchor == "right" else j

    def centre_of(j: int) -> float:
        i = old_index(j)
        if 0 <= i < len(centres):
            return centres[i]
        return centres[0] + i * pitch if i < 0 else centres[-1] + (i - len(centres) + 1) * pitch

    def frame(cx: float, b_top: float = top, b_bottom: float = bottom):
        return (cx - pitch / 2, b_top - 1, cx + pitch / 2, b_bottom + 1)

    # cells that change: an old character with another (or none) over it
    keep = {old_index(j) for j, c in enumerate(new_text) if 0 <= old_index(j) < len(old_text)
            and old_text[old_index(j)] == c}
    erase, kept = [], []
    for i, (c, b, _f) in enumerate(chars):
        if not c.strip():
            continue
        if gridded:
            if i in keep:
                continue
            box = _ink_box(pixels, frame(centres[i]))
            if box is not None:
                erase.append([box[0] - 1, box[1] - 1, box[2] + 1, box[3] + 1])
        elif cells[i] is not None:
            (kept if i in keep else erase).append(_clip(*cells[i]))

    # where each character to draw comes from: (ink box, the part to copy, its line's baselines)
    def own(c: str):
        for i, (oc, b, f) in enumerate(chars):
            if oc == c and f >= 0.5:
                if gridded:
                    box = _ink_box(pixels, frame(centres[i]))
                    if box is not None:
                        return box, [box[0] - 1, box[1] - 1, box[2] + 1, box[3] + 1], bases
                elif whole[i] is not None:
                    return whole[i][0], _clip(*whole[i]), bases
        return None

    mine: list = []  # how this line is printed, measured when first needed

    def other_ink(lq, lchars) -> bool:
        """A letter copied from a coloured stamp keeps its colour. An ink that cannot be
        measured counts as another."""
        if not mine:
            mine.append(line_print(pixels, q, chars, unsure=True))
        theirs = line_print(pixels, lq, lchars)
        return mine[0] is None or theirs is None or not same_ink(mine[0], theirs)

    def elsewhere(c: str):
        h = bottom - top
        for lq, lchars in page_lines:
            lq = np.array(lq, np.float32)
            lt, lb = float(lq[:, 1].min()), float(lq[:, 1].max())
            if abs((lb - lt) - h) > 0.3 * h:
                continue
            if not any(oc == c and f >= 0.8 for oc, _b, f in lchars) or other_ink(lq, lchars):
                continue
            if gridded:
                lc = [_centre(b) for _c, b, _f in lchars]
                ls = [b - a for a, b in zip(lc, lc[1:]) if b > a]
                lp = statistics.median(ls) if ls else pitch
                for (oc, b, f), cx in zip(lchars, lc):
                    if oc == c and f >= 0.8:
                        box = _ink_box(pixels, (cx - lp / 2, lt - 1, cx + lp / 2, lb + 1))
                        if box is not None:
                            lbase = _baseline(pixels, lchars, lc, lp, lt, lb) or lb
                            return box, [box[0] - 1, box[1] - 1, box[2] + 1, box[3] + 1], (lbase, lbase)
            else:
                lcells = _cells(pixels, lchars, lt, lb, float(lq[:, 0].min()), float(lq[:, 0].max()))
                for (oc, b, f), cell in zip(lchars, _whole(lchars, lcells)):
                    if oc == c and f >= 0.8 and cell is not None:
                        lbases = _bases(lchars, lcells)
                        return cell[0], _clip(*cell), lbases if any(v is not None for v in lbases) else (lb, lb)
        return None

    sources, missing = {}, []
    for c in dict.fromkeys(ch for j, ch in enumerate(new_text) if ch.strip() and old_index(j) not in keep):
        found = None
        if picked and c in picked:
            box = _ink_box(pixels, picked[c][:4])
            if box is not None:  # a letter or digit sits on its baseline: its own ink's bottom
                bt = box[3] if c.isalnum() else max(picked[c][1], picked[c][3])
                found = (box, [box[0] - 1, box[1] - 1, box[2] + 1, box[3] + 1], (bt, bt))
        found = found or own(c) or elsewhere(c)
        if found is None:
            missing.append(c)
        else:
            sources[c] = found
    lib = {}
    if missing and library is not None:
        from .glyph_library import line_glyphs, line_ink, line_style

        style = line_style(pixels, quad, chars)
        glyphs = line_glyphs(pixels, quad, chars)
        if style is not None and glyphs:
            lib = library("".join(missing), style, glyphs)
        missing = [c for c in missing if c not in lib]
    if missing:
        raise MissingGlyphs("".join(missing))
    ink = line_ink(pixels, quad) if lib else None

    pastes = []
    for j, c in enumerate(new_text):
        if not c.strip() or old_index(j) in keep:
            continue
        if c in lib:  # a letter of another page: its picture, at this line's size, on this line's baseline
            import cv2

            from .glyph_library import scaled_piece

            a, (ix0, _iy0, ix1, iy1) = scaled_piece(lib[c])  # as big as this line's letters
            ok, buf = cv2.imencode(".png", np.round(a * 255).astype(np.uint8))
            if not ok:
                raise MissingGlyphs(c)
            x = centre_of(j) - (ix0 + ix1) / 2
            y = lib[c]["bottom"] - iy1  # on this line's baseline
            pastes.append({"png": _b64(buf.tobytes()), "to": [round(x, 2), round(y, 2)], "ink": ink})
            continue
        (x0, y0, x1, y1), src, src_bases = sources[c]
        cx = centre_of(j)
        dx = cx - (x0 + x1) / 2
        dy = _base_for(c, bases, base) - _base_for(c, src_bases, base)
        i = old_index(j)
        if not gridded and 0 <= i < len(chars) and cells[i] is not None and _sits(chars[i][0]) and _sits(c):
            dy = cells[i][0][3] - y1  # on the old one's own bottom: a skewed fax's line is not level
        pastes.append({"src": src, "to": [round(src[0] + dx, 2), round(src[1] + dy, 2)]})
    ops = {"erase": erase, "paste": pastes, "anchor": anchor, "pitch": round(pitch, 3)}
    if kept:  # the letters beside the erased ones: the erasing's soft edge leaves them be
        ops["keep"] = kept
    if lib:
        ops["library"] = "".join(lib)
    return ops


def apply_ops(pixels: np.ndarray, ops: dict, dry_run: bool = False) -> tuple[RasterOutcome, np.ndarray | None]:
    """Copy the pieces, erase the old characters, lay the pieces on (darker wins)."""
    import zlib

    H, W = pixels.shape[:2]
    pieces = []
    for p in ops["paste"]:
        if "png" in p:  # from the glyph library: alpha laid on in the line's ink
            import base64

            import cv2

            a = cv2.imdecode(np.frombuffer(base64.b64decode(p["png"]), np.uint8), cv2.IMREAD_GRAYSCALE)
            if a is None:
                continue
            a = a.astype(np.float32)[..., None] / 255.0
            ink = np.array(p.get("ink") or [0, 0, 0], np.float32)
            piece = np.clip(np.round(255.0 - a * (255.0 - ink)), 0, 255).astype(np.uint8)
            if pixels.ndim == 2:
                piece = piece[..., 0]
            pieces.append((piece, int(round(p["to"][0])), int(round(p["to"][1]))))
            continue
        x0, y0, x1, y1 = (int(round(v)) for v in p["src"])
        x0, y0, x1, y1 = max(0, x0), max(0, y0), min(W, x1), min(H, y1)
        if x1 - x0 >= 1 and y1 - y0 >= 1:
            pieces.append((pixels[y0:y1, x0:x1].copy(), int(round(p["to"][0])), int(round(p["to"][1]))))
    out = pixels.copy()
    boxes = []
    keep = [tuple(int(round(v)) for v in k) for k in ops.get("keep", ())]
    try:
        for k, b in enumerate(ops["erase"]):
            box = (max(0, int(b[0])), max(0, int(b[1])), min(W, int(b[2])), min(H, int(b[3])))
            _erase_box(out, box, zlib.crc32(f"glyphs|{k}|{box}".encode()), ink_only=False, keep=keep)
            boxes.append(box)
    except inpaint.ComplexBackground as e:
        return RasterOutcome("complex_background", str(e)), None
    for piece, dx, dy in pieces:
        px0, py0 = max(0, dx), max(0, dy)
        px1, py1 = min(W, dx + piece.shape[1]), min(H, dy + piece.shape[0])
        if px1 <= px0 or py1 <= py0:
            continue
        part = piece[py0 - dy:py1 - dy, px0 - dx:px1 - dx]
        out[py0:py1, px0:px1] = np.minimum(out[py0:py1, px0:px1], part)
        boxes.append((px0, py0, px1, py1))
    if not boxes:
        return RasterOutcome("ok", bbox=None), (None if dry_run else out)
    bbox = (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))
    return RasterOutcome("ok", bbox=bbox), (None if dry_run else out)
