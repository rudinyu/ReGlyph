"""A small font of a word's own letters, for when some of them have no shape by themselves.

One shape of a subset font can stand for several letters: the ligature "fi", or letters that
touched when a page was scanned and its print was traced ("CH"). When one of them is changed the
others must be written alone, and the font may have no such shape. Another font would change the
look of the whole word, so the letters are cut out of the shape and put, with the others of the
word, into a font of their own. Everything in it comes from the document itself.
"""

from __future__ import annotations

import hashlib
import io
import re

from .index import FontFace
from .shape import Contour, bounds

STEPS = 40  # places tried for a cut
REACH = 0.25  # how far from where a letter should end a cut may be, as a part of the narrower letter beside it
MADE = "made:"  # how the path of such a face starts: it is kept here, not in a file
LAP = 10  # 1/1000 em each side of a cut keeps of the other, so that no white line shows where both stand together
KEPT = 256
_made: dict[str, bytes] = {}


def _ink(contours: list[Contour], x: float) -> float:
    """How much of the vertical line at ``x`` is inside the shape."""
    ys = []
    for c in contours:
        for (x0, y0), (x1, y1) in zip(c, c[1:] + c[:1]):
            if (x0 <= x) != (x1 <= x):
                ys.append(y0 + (y1 - y0) * (x - x0) / (x1 - x0))
    ys.sort()
    return sum(b - a for a, b in zip(ys[::2], ys[1::2]))


def _side(contour: Contour, x: float, left: bool) -> Contour:
    """The part of a contour on one side of the vertical line at ``x``."""
    out: Contour = []
    for (x0, y0), (x1, y1) in zip(contour, contour[1:] + contour[:1]):
        a, b = (x0 <= x, x1 <= x) if left else (x0 >= x, x1 >= x)
        if a:
            out.append((x0, y0))
        if a != b and x0 != x1:
            out.append((x, y0 + (y1 - y0) * (x - x0) / (x1 - x0)))
    return out


def _weight(ch: str) -> float:
    """About how wide a letter is, a capital being 1."""
    return 0.35 if ch in ".,:;'`!|·’" else 0.75 if ch.islower() else 1.0


def split(contours: list[Contour], width: float, text: str) -> list[tuple[list[Contour], float]] | None:
    """A shape (1/1000 em, ``width`` wide) cut into the letters of ``text`` side by side, each with
    its width: near where its share of the ink ends, at the place with the least ink. None without ink."""
    box, count = bounds(contours), len(text)
    if box is None or box[2] <= box[0] or not text:
        return None
    wide = [_weight(c) for c in text]
    unit = (box[2] - box[0]) / sum(wide)
    cuts = [0.0]
    for n in range(1, count):
        at, share = box[0] + unit * sum(wide[:n]), unit * min(wide[n - 1:n + 1])
        tries = [at + share * REACH * (2 * k / STEPS - 1) for k in range(STEPS + 1)]
        # (of places alike the nearest)
        cuts.append(min(tries, key=lambda x: (_ink(contours, x) + 200 * abs(x - at) / share, abs(x - at))))
    out = []
    for n, x in enumerate(cuts):
        part = contours
        if n:
            part = [_side(c, x - LAP, False) for c in part]
        if n + 1 < count:
            part = [_side(c, cuts[n + 1] + LAP, True) for c in part]
        end = cuts[n + 1] if n + 1 < count else max(width, cuts[n] + 1)
        out.append(([[(px - x, py) for px, py in c] for c in part if len(c) > 2], end - x))
    return out


def make_face(name: str, letters: dict[str, tuple[list[Contour], float]]) -> FontFace:
    """A font face of ``letters`` (contours and advance width in 1/1000 em), as ``embed`` takes
    them. The same letters always make the same one."""
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.ttGlyphPen import TTGlyphPen

    names = {c: f"uni{ord(c):04X}" if ord(c) < 0x10000 else f"u{ord(c):X}" for c in sorted(letters) if c != " "}
    glyphs = {".notdef": TTGlyphPen(None).glyph(), "space": TTGlyphPen(None).glyph()}
    widths = {".notdef": 500, "space": round(letters[" "][1]) if " " in letters else 250}
    tops, lows = [800], [-200]
    for c, n in names.items():
        pen = TTGlyphPen(None)
        for contour in letters[c][0]:
            points = [(round(x), round(y)) for x, y in contour]
            pen.moveTo(points[0])
            for p in points[1:]:
                pen.lineTo(p)
            pen.closePath()
            tops.append(max(y for _, y in points))
            lows.append(min(y for _, y in points))
        glyphs[n], widths[n] = pen.glyph(), max(0, round(letters[c][1]))
    order = [".notdef", "space", *names.values()]
    fb = FontBuilder(1000, isTTF=True)
    fb.setupGlyphOrder(order)
    fb.setupCharacterMap({32: "space", **{ord(c): n for c, n in names.items()}})
    fb.setupGlyf(glyphs)
    glyf = fb.font["glyf"]
    fb.setupHorizontalMetrics({n: (widths[n], getattr(glyf[n], "xMin", 0) if glyf[n].numberOfContours else 0)
                               for n in order})
    high, low = max(tops), min(lows)
    fb.setupHorizontalHeader(ascent=high, descent=low)
    ps = (re.sub(r"[^A-Za-z0-9-]", "", name) or "Font")[:40]
    fb.setupNameTable({"familyName": ps, "styleName": "Regular", "psName": ps})
    fb.setupOS2(sTypoAscender=high, sTypoDescender=low, usWinAscent=high, usWinDescent=-low, fsType=0)
    fb.setupPost()
    fb.updateHead(created=0, modified=0)
    fb.font.recalcTimestamp = False
    buf = io.BytesIO()
    fb.save(buf)
    digest = hashlib.sha256(buf.getvalue()).hexdigest()
    path = MADE + digest[:24]
    if path not in _made and len(_made) >= KEPT:
        _made.pop(next(iter(_made)))
    _made[path] = buf.getvalue()
    # (its number is no row of the font index, whose are positive)
    return FontFace(-int(digest[:12], 16) - 1, path, 0, ps, ps, "Regular", 400, False, 0, 1000, high, low, high, 0,
                    len(order), False)


def made_file(path: str):
    """What to read a made face from, or its ``path`` when it is a real one."""
    return io.BytesIO(_made[path]) if path.startswith(MADE) else path
