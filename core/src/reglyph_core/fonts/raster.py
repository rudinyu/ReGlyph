"""Small glyph rasteriser for font matching (plan section 6, levels 2-3).

Renders one glyph from an installed font (FreeType, unhinted, anti-aliased).
It exists so matching can compare hundreds of candidate faces, including
faces inside .ttc/.otc collections, without shaping whole lines. Document
text for preview and export is drawn by the shared FreeType + HarfBuzz
renderer (phase 5), never by this.
"""

from __future__ import annotations

import threading
from functools import lru_cache

import numpy as np

from .index import FontFace

_lock = threading.Lock()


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
        try:
            ft.set_char_size(max(64, int(round(px_per_em * 64))))
            ft.load_glyph(gi, freetype.FT_LOAD_NO_HINTING | freetype.FT_LOAD_NO_BITMAP | freetype.FT_LOAD_RENDER)
        except freetype.FT_Exception:
            # a face that cannot be scaled (bitmap-only, fixed sizes) or a damaged
            # glyph: not a candidate, rather than failing the whole match
            return None
        g = ft.glyph
        bm = g.bitmap
        if not bm.rows or not bm.width:
            return np.zeros((1, 1), np.uint8), 0.0, 0.0
        raw = np.ctypeslib.as_array(bm._FT_Bitmap.buffer, shape=(bm.rows * abs(bm.pitch),))
        arr = raw.reshape(bm.rows, abs(bm.pitch))[:, :bm.width].copy()
        return arr, float(g.bitmap_left), float(-g.bitmap_top)
