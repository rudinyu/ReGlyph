"""Small glyph rasteriser for font matching (plan section 6, levels 2-3).

Draws one glyph outline from an installed font into a grayscale image with
OpenCV, 4x supersampled. It exists so matching can compare hundreds of
candidate faces, including faces inside .ttc/.otc collections, without
loading them into a full text renderer. Document text for preview and export
is drawn by the shared FreeType + HarfBuzz renderer (phase 5), never by this.
"""

from __future__ import annotations

import threading
from functools import lru_cache

import cv2
import numpy as np

from .index import FontFace

SS = 4  # supersampling factor
_lock = threading.Lock()


class _FlattenPen:
    """Collects glyph contours as polylines (curves flattened)."""

    def __init__(self, steps: int = 8):
        self.contours: list[list[tuple[float, float]]] = []
        self.cur: list[tuple[float, float]] = []
        self.steps = steps

    def moveTo(self, p):  # noqa: N802 (fontTools pen protocol)
        self.cur = [p]

    def lineTo(self, p):  # noqa: N802
        self.cur.append(p)

    def curveTo(self, *pts):  # noqa: N802
        p0 = self.cur[-1]
        if len(pts) == 3:
            p1, p2, p3 = pts
            for i in range(1, self.steps + 1):
                t = i / self.steps
                mt = 1 - t
                self.cur.append((mt**3 * p0[0] + 3 * mt * mt * t * p1[0] + 3 * mt * t * t * p2[0] + t**3 * p3[0],
                                 mt**3 * p0[1] + 3 * mt * mt * t * p1[1] + 3 * mt * t * t * p2[1] + t**3 * p3[1]))
        else:  # treat as a polyline through the control points (rare)
            self.cur.extend(pts)

    def qCurveTo(self, *pts):  # noqa: N802
        # TrueType quadratic spline with implied on-curve points
        if pts[-1] is None:  # closed contour of off-curve points only
            pts = pts[:-1]
        p0 = self.cur[-1] if self.cur else pts[0]
        offs, end = list(pts[:-1]), pts[-1]
        for k, c in enumerate(offs):
            nxt = end if k == len(offs) - 1 else ((c[0] + offs[k + 1][0]) / 2, (c[1] + offs[k + 1][1]) / 2)
            for i in range(1, self.steps + 1):
                t = i / self.steps
                mt = 1 - t
                self.cur.append((mt * mt * p0[0] + 2 * mt * t * c[0] + t * t * nxt[0],
                                 mt * mt * p0[1] + 2 * mt * t * c[1] + t * t * nxt[1]))
            p0 = nxt
        if not offs:
            self.cur.append(end)

    def closePath(self):  # noqa: N802
        if len(self.cur) > 2:
            self.contours.append(self.cur)
        self.cur = []

    endPath = closePath  # noqa: N815

    def addComponent(self, *a):  # noqa: N802 (decomposed by DecomposingPen below)
        pass


@lru_cache(maxsize=256)
def _font(path: str, index: int):
    import logging

    from fontTools.ttLib import TTFont

    logging.getLogger("fontTools").setLevel(logging.ERROR)  # many system fonts are slightly malformed

    f = TTFont(path, fontNumber=index, lazy=True)
    return f, f.getGlyphSet(), f.getBestCmap() or {}, f["head"].unitsPerEm


@lru_cache(maxsize=20000)
def _contours(path: str, index: int, ch: str):
    from fontTools.pens.recordingPen import DecomposingRecordingPen

    with _lock:  # fontTools lazy tables are not thread-safe
        f, gs, cmap, upm = _font(path, index)
        g = cmap.get(ord(ch))
        if g is None:
            return None, upm, 0.0
        rec = DecomposingRecordingPen(gs)
        gs[g].draw(rec)
        adv = gs[g].width
    pen = _FlattenPen()
    rec.replay(pen)
    return pen.contours, upm, adv


@lru_cache(maxsize=128)  # each face keeps its file open; macOS apps get 256 descriptors by default
def _ft(path: str, index: int):
    import freetype

    return freetype.Face(path, index=index)


def has_glyph(face: FontFace, ch: str) -> bool:
    with _lock:
        return _ft(face.path, face.index).get_char_index(ord(ch)) != 0


def render_glyph(face: FontFace, ch: str, px_per_em: float) -> tuple[np.ndarray, float, float] | None:
    """Glyph image (uint8, ink = 255) cropped to its ink box, plus the box's left
    and top relative to the pen origin, in pixels. None if the face has no such glyph.

    FreeType renders (nonzero winding, anti-aliased, unhinted) straight from the
    font file, so a face is never parsed in Python; that made first matches take
    seconds."""
    import freetype

    with _lock:
        ft = _ft(face.path, face.index)
        gi = ft.get_char_index(ord(ch))
        if gi == 0:
            return None
        ft.set_char_size(max(64, int(round(px_per_em * 64))))
        ft.load_glyph(gi, freetype.FT_LOAD_NO_HINTING | freetype.FT_LOAD_NO_BITMAP | freetype.FT_LOAD_RENDER)
        g = ft.glyph
        bm = g.bitmap
        if not bm.rows or not bm.width:
            return np.zeros((1, 1), np.uint8), 0.0, 0.0
        raw = np.ctypeslib.as_array(bm._FT_Bitmap.buffer, shape=(bm.rows * abs(bm.pitch),))
        arr = raw.reshape(bm.rows, abs(bm.pitch))[:, :bm.width].copy()
        return arr, float(g.bitmap_left), float(-g.bitmap_top)
