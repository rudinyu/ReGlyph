"""A font file made from one style of the glyph library (personal data plan B2).

The letters of a style (one fax machine, one typeface at one size; see
``glyph_library``) are drawn again as outlines: for each character the samples
are scaled to one cap height, laid on each other by their ink boxes and their
median taken (noise and stray pixels of one sample go), the shape is traced
(OpenCV contours) and turned into TrueType quadratic curves, keeping the corners.
Only digits, Latin letters and common punctuation are made: Han characters
would only be those the user's pages happened to hold.

The font is written to ``fonts/personal/`` in ReGlyph's data folder, which the
font index reads like any other font folder, so font matching can choose it for
text printed the same way. It is for the user's own use, on this computer: it
is never bundled or uploaded (it may copy a commercial typeface).
"""

from __future__ import annotations

import re
import statistics
import string
from pathlib import Path

import cv2
import numpy as np

UPM = 1000
CAP = 700  # cap height (and digits) in font units
WORK = 240  # cap height in pixels while the median is taken and traced
FONT_CHARS = string.digits + string.ascii_uppercase + string.ascii_lowercase + ".,:;-_/\\()[]&%$#@+*=!?'\"<>~"
MIN_CHARS = 16  # a style needs this many of FONT_CHARS before a font is worth making
CORNER_DEG = 50  # a turn sharper than this is a corner (an on-curve point); gentler turns are smoothed
FAMILY = "ReGlyph Personal"


def personal_dir(data_folder: Path) -> Path:
    """Where personal fonts are kept: ``<data folder>/fonts/personal``."""
    return Path(data_folder) / "fonts" / "personal"


def font_chars(chars: str) -> str:
    """The characters of ``chars`` a font can be made of, in FONT_CHARS order."""
    have = set(chars)
    return "".join(c for c in FONT_CHARS if c in have)


def readiness(chars: str) -> dict:
    """How far a style is from a font: its font characters, digits, capitals and
    lower-case letters, and whether there are enough (``MIN_CHARS``)."""
    fc = font_chars(chars)
    return {"chars": fc, "digits": sum(c.isdigit() for c in fc), "upper": sum(c.isupper() for c in fc),
            "lower": sum(c.islower() for c in fc), "ready": len(fc) >= MIN_CHARS}


def _ink_crop(alpha: np.ndarray) -> np.ndarray | None:
    on = alpha > 0.5  # where the outline is traced: a blurred edge does not make letters wider
    rows, cols = np.nonzero(on.any(axis=1))[0], np.nonzero(on.any(axis=0))[0]
    if not len(rows):
        return None
    return alpha[rows[0]:rows[-1] + 1, cols[0]:cols[-1] + 1]


def _alike(samples: list[tuple[np.ndarray, dict]]) -> list[tuple[np.ndarray, dict]]:
    """The samples that are the same letter as the surest one: about as wide for
    their height and alike in shape. A wrong cut (a neighbour's ink, a misread
    letter) would otherwise spoil the median when a character has few samples."""
    from .glyph_library import SHAPE_MIN, similarity

    crops = [(c, a, e) for a, e in samples if (c := _ink_crop(a)) is not None]
    if len(crops) < 2:
        return [(a, e) for _c, a, e in crops]
    best_c, best_a, _ = max(crops, key=lambda t: t[2].get("conf", 0))
    aspect = best_c.shape[1] / best_c.shape[0]
    keep = []
    for c, a, e in crops:
        if abs(c.shape[1] / c.shape[0] - aspect) > 0.25 * max(aspect, 0.2):
            continue
        if a is not best_a and similarity(best_a, a) < SHAPE_MIN:
            continue
        keep.append((a, e))
    return keep


def median_shape(samples: list[tuple[np.ndarray, dict]]) -> tuple[np.ndarray, float] | None:
    """One character's samples (alpha 0..1, its index entry with ``ref_h`` and
    ``drop``) as one binary image at ``WORK`` pixels to the cap height, and where
    its ink's bottom is (in cap heights, below the baseline > 0)."""
    samples = _alike(samples)
    crops, sizes, drops = [], [], []
    for a, e in samples:
        c = _ink_crop(a)
        if c is None or e.get("ref_h", 0) <= 0:
            continue
        k = WORK / e["ref_h"]
        crops.append(c)
        sizes.append((c.shape[1] * k, c.shape[0] * k))
        drops.append(e["drop"])
    if not crops:
        return None
    w = max(1, int(round(statistics.median(s[0] for s in sizes))))
    h = max(1, int(round(statistics.median(s[1] for s in sizes))))
    pad = max(4, WORK // 40)
    stack = []
    for c in crops:
        r = cv2.resize(c.astype(np.float32), (w, h), interpolation=cv2.INTER_CUBIC)
        stack.append(np.pad(np.clip(r, 0, 1), pad))
    img = np.median(np.stack(stack), axis=0) if len(stack) > 1 else stack[0]
    img = cv2.GaussianBlur(img, (0, 0), WORK / 160)
    return (img > 0.5).astype(np.uint8), float(statistics.median(drops))


def _turn(prev, pt, nxt) -> float:
    a = np.subtract(pt, prev, dtype=float)
    b = np.subtract(nxt, pt, dtype=float)
    na, nb = np.linalg.norm(a), np.linalg.norm(b)
    if na == 0 or nb == 0:
        return 0.0
    return float(np.degrees(np.arccos(np.clip(np.dot(a, b) / (na * nb), -1, 1))))


def _signed_area(pts) -> float:
    x, y = np.asarray(pts, float).T
    return 0.5 * float(np.dot(x, np.roll(y, -1)) - np.dot(np.roll(x, -1), y))


def outlines(binary: np.ndarray) -> list[tuple[list[tuple[float, float]], bool]]:
    """The contours of a binary image (y down), simplified: (closed list of points,
    is a hole)."""
    found, hier = cv2.findContours(binary, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
    out = []
    for i, c in enumerate(found):
        if cv2.contourArea(c) < (WORK / 60) ** 2:
            continue  # a speck
        poly = cv2.approxPolyDP(c, WORK / 220, True).reshape(-1, 2)
        if len(poly) >= 3:
            out.append(([(float(x), float(y)) for x, y in poly], bool(hier[0][i][3] >= 0)))
    return out


def ink_width(binary: np.ndarray) -> int:
    """The ink's width in font units."""
    cols = np.nonzero((binary > 0).any(axis=0))[0]
    return int(round((cols[-1] + 1 - cols[0]) * CAP / WORK)) if len(cols) else 0


def _draw(pen, contour: list[tuple[int, int]]) -> None:
    """One closed contour (font units, y up) into a TrueType pen: corners are
    on-curve points, the points between them off-curve, so curves stay smooth and
    corners sharp."""
    n = len(contour)
    corner = [_turn(contour[i - 1], contour[i], contour[(i + 1) % n]) > CORNER_DEG for i in range(n)]
    if not any(corner):
        pen.qCurveTo(*contour, None)
        pen.closePath()
        return
    start = corner.index(True)
    pts = contour[start:] + contour[:start]
    on = corner[start:] + corner[:start]
    pen.moveTo(pts[0])
    offs: list = []
    for p, is_on in zip(pts[1:], on[1:]):
        if is_on:
            pen.qCurveTo(*offs, p) if offs else pen.lineTo(p)
            offs = []
        else:
            offs.append(p)
    if offs:
        pen.qCurveTo(*offs, pts[0])
    pen.closePath()


def glyph_outline(binary: np.ndarray, drop: float, lsb: int):
    """A TrueType glyph of ``binary`` (``median_shape``), its ink's left edge at
    ``lsb`` and its bottom ``drop`` cap heights below the baseline."""
    from fontTools.pens.ttGlyphPen import TTGlyphPen

    u = CAP / WORK  # font units per pixel
    on = binary > 0
    rows, cols = np.nonzero(on.any(axis=1))[0], np.nonzero(on.any(axis=0))[0]
    x0, y1 = cols[0], rows[-1] + 1  # the ink's left and bottom in the image
    bottom = -drop * CAP
    pen = TTGlyphPen(None)
    for poly, hole in outlines(binary):
        pts = [(int(round(lsb + (x - x0) * u)), int(round(bottom + (y1 - y) * u))) for x, y in poly]
        pts = [p for i, p in enumerate(pts) if p != pts[i - 1]]
        if len(pts) < 3:
            continue
        # TrueType: outer contours clockwise (y up), holes counter-clockwise
        if (_signed_area(pts) > 0) != hole:
            pts.reverse()
        _draw(pen, pts)
    return pen.glyph()


def _name(c: str) -> str:
    return f"uni{ord(c):04X}"


def build_font(lib, gid: str, out_dir: Path) -> dict:
    """Make ``<out_dir>/ReGlyphPersonal-<gid>.ttf`` from the glyph library ``lib``'s
    style ``gid``. Returns {"path", "family", "chars"}. Raises ValueError when the
    style has too few characters (``MIN_CHARS``) or is not in the library."""
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.ttGlyphPen import TTGlyphPen

    entries = lib.samples_of(gid)
    if entries is None:
        raise ValueError(f"no style {gid} in the glyph library")
    style = entries["style"]
    if not re.fullmatch(r"[0-9a-f]{4,32}", gid):
        raise ValueError(f"not a style id: {gid}")
    shapes = {}
    for c in font_chars("".join(entries["chars"])):
        got = median_shape(entries["chars"][c])
        if got is not None and got[0].any():
            shapes[c] = got
    if len(shapes) < MIN_CHARS:
        raise ValueError(f"style {gid} has {len(shapes)} characters a font can be made of; {MIN_CHARS} are needed")

    ref_h = statistics.median(e["ref_h"] for v in entries["chars"].values() for _a, e in v if e.get("ref_h"))
    stroke_u = style["stroke"] * CAP / ref_h if ref_h else 70
    side = int(round(max(30, 0.6 * stroke_u)))  # side bearing of a proportional face
    pitch = style["pitch"] * CAP / ref_h if style.get("pitch") and ref_h else None  # monospaced: one advance

    if pitch and max(ink_width(b) for b, _d in shapes.values()) > 1.15 * pitch:
        pitch = None  # evenly spaced digits (tabular figures) of a proportional face: W or M is wider
    glyphs, metrics, cmap = {}, {}, {}
    glyphs[".notdef"] = TTGlyphPen(None).glyph()
    glyphs["space"] = TTGlyphPen(None).glyph()
    for c, (binary, drop) in shapes.items():
        w = ink_width(binary)
        adv = max(int(round(pitch)), w) if pitch else w + 2 * side
        lsb = (adv - w) // 2 if pitch else side
        glyphs[_name(c)] = glyph_outline(binary, drop, lsb)
        metrics[_name(c)] = adv
        cmap[ord(c)] = _name(c)
    space = int(round(pitch)) if pitch else int(round(0.25 * UPM))
    metrics[".notdef"], metrics["space"] = space, space
    cmap[32] = "space"
    order = [".notdef", "space"] + [_name(c) for c in shapes]

    ps = f"ReGlyphPersonal-{gid}"
    family = f"{FAMILY} {gid}"
    fb = FontBuilder(UPM, isTTF=True)
    fb.setupGlyphOrder(order)
    fb.setupCharacterMap(cmap)
    fb.setupGlyf(glyphs)
    glyf = fb.font["glyf"]
    hmtx = {}
    tops, bottoms = [CAP], [0]
    for n in order:
        g = glyf[n]
        g.recalcBounds(glyf)
        xmin = getattr(g, "xMin", 0) if g.numberOfContours else 0
        hmtx[n] = (metrics[n], xmin)
        if g.numberOfContours:
            tops.append(g.yMax)
            bottoms.append(g.yMin)
    fb.setupHorizontalMetrics(hmtx)
    asc, desc = max(int(UPM * 0.8), max(tops) + 20), min(-int(UPM * 0.2), min(bottoms) - 20)
    fb.setupHorizontalHeader(ascent=asc, descent=desc)
    x_tops = [glyf[_name(c)].yMax for c in "xzvwuon" if c in shapes]
    fb.setupNameTable({"familyName": family, "styleName": "Regular", "uniqueFontIdentifier": f"{ps};personal",
                       "fullName": family, "psName": ps, "version": "Version 1.000",
                       "description": "Made by ReGlyph from the user's own scans, for their own use on this "
                                      "computer only (personal data plan B2)."})
    fb.setupOS2(sTypoAscender=asc, sTypoDescender=desc, sTypoLineGap=0, usWinAscent=asc, usWinDescent=-desc,
                sxHeight=int(statistics.median(x_tops)) if x_tops else int(CAP * 0.72), sCapHeight=CAP,
                fsType=0, achVendID="RGLY")
    fb.setupPost(isFixedPitch=int(bool(pitch)))
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{ps}.ttf"
    tmp = path.with_suffix(".tmp")
    fb.save(str(tmp))
    tmp.replace(path)
    return {"path": str(path), "family": family, "chars": "".join(shapes), "group": gid}


def personal_fonts(out_dir: Path) -> list[dict]:
    """The personal fonts made so far: {"path", "family", "group", "chars"}."""
    from fontTools.ttLib import TTFont

    out = []
    for p in sorted(Path(out_dir).glob("ReGlyphPersonal-*.ttf")) if Path(out_dir).is_dir() else ():
        try:
            f = TTFont(str(p), lazy=True)
            chars = "".join(chr(u) for u in sorted(f.getBestCmap()) if u != 32)
            family = f["name"].getDebugName(1) or p.stem
            f.close()
        except Exception:  # noqa: BLE001 - a damaged file is listed by name only
            chars, family = "", p.stem
        out.append({"path": str(p), "family": family, "group": p.stem.split("-", 1)[1], "chars": chars})
    return out
