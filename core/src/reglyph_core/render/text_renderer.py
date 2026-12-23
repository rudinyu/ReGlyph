"""The one text renderer for image/scan text (architecture plan sections 2 and 10).

HarfBuzz shapes, FreeType rasterises; preview and export call the same code
with the same parameters, so what the user previews is what gets written.
Document text of native PDFs is never drawn here (MuPDF renders PDF content).

Rendering is supersampled (``SS`` x) without hinting: scans are matched by
shape, and hinting would make glyph shapes depend on the pixel grid.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field, replace
from functools import lru_cache

import cv2
import numpy as np

from ..files import ft_face

SS = 4  # supersampling factor


@dataclass(frozen=True)
class FaceRef:
    path: str
    index: int = 0


@dataclass(frozen=True)
class RenderParams:
    """How a line of text looks in the image (plan section 9 RenderParams)."""

    face: FaceRef
    size_px: float  # em size in image pixels
    h_scale: float = 1.0
    tracking_px: float = 0.0  # extra space after every character
    rotation_deg: float = 0.0  # counter-clockwise, around the baseline start
    skew_deg: float = 0.0
    color: tuple[int, int, int] = (0, 0, 0)  # BGR
    opacity: float = 1.0
    blur_sigma: float = 0.0
    variations: tuple[tuple[str, float], ...] = ()
    vertical: bool = False  # the forms of marks for vertical text (``vert``), in their place in the cell

    def with_(self, **kw) -> RenderParams:
        return replace(self, **kw)


@dataclass(frozen=True)
class ShapedGlyph:
    gid: int
    cluster: int
    x_advance: float  # pixels at the shaping size
    x_offset: float
    y_offset: float


@dataclass
class Rendered:
    coverage: np.ndarray  # float32 0..1, 1x resolution
    origin: tuple[float, float]  # baseline start inside ``coverage`` (x, y)
    advance: float  # total advance width in pixels
    char_x: list[float] = field(default_factory=list)  # start x of each character (cluster), relative to origin
    vertical: bool = False  # drawn in the font's forms for vertical text, which it has


_lock = threading.Lock()  # FreeType faces are not thread-safe


@lru_cache(maxsize=64)
def _hb_font(path: str, index: int):
    import uharfbuzz as hb

    blob = hb.Blob.from_file_path(path)
    face = hb.Face(blob, index)
    return hb.Font(face), face.upem


@lru_cache(maxsize=64)
def _ft_face(path: str, index: int):
    return ft_face(path, index)


def _covered(font, text: str) -> str:
    """Full-width forms the face lacks (￥, ０, ＄ as OCR returns them) drawn
    with the half-width character when the face has that: a Latin font has
    ¥ but not ￥, and would otherwise draw an empty box. One character for
    one, so cluster positions are unchanged."""
    import unicodedata

    out = []
    for c in text:
        if ("\uff01" <= c <= "\uff5e" or "\uffe0" <= c <= "\uffe6") and font.get_nominal_glyph(ord(c)) is None:
            h = unicodedata.normalize("NFKC", c)
            if len(h) == 1 and font.get_nominal_glyph(ord(h)) is not None:
                c = h
        out.append(c)
    return "".join(out)


def shape(face: FaceRef, text: str, size_px: float, variations=(), vertical: bool = False) -> list[ShapedGlyph]:
    import uharfbuzz as hb

    with _lock:
        font, upem = _hb_font(face.path, face.index)
        if variations:
            font.set_variations(dict(variations))
        buf = hb.Buffer()
        buf.add_str(_covered(font, text))
        buf.guess_segment_properties()
        hb.shape(font, buf, {"kern": True, "liga": True, **({"vert": True} if vertical else {})})
        k = size_px / upem
        return [ShapedGlyph(i.codepoint, i.cluster, p.x_advance * k, p.x_offset * k, p.y_offset * k)
                for i, p in zip(buf.glyph_infos, buf.glyph_positions)]


def _glyph_bitmap(face: FaceRef, gid: int, size_ss: float, h_scale: float, skew: float):
    """Supersampled glyph coverage (uint8), with its left and top bearing in pixels."""
    import freetype

    ft = _ft_face(face.path, face.index)
    ft.set_char_size(int(round(size_ss * 64)))
    m = freetype.Matrix(int(h_scale * 0x10000), int(np.tan(np.radians(skew)) * 0x10000), 0, 0x10000)
    ft.set_transform(m, freetype.Vector(0, 0))
    ft.load_glyph(gid, freetype.FT_LOAD_NO_HINTING | freetype.FT_LOAD_NO_BITMAP | freetype.FT_LOAD_RENDER)
    g = ft.glyph
    bm = g.bitmap
    if not bm.rows or not bm.width:
        return np.zeros((0, 0), np.uint8), g.bitmap_left, g.bitmap_top
    # Read FreeType's buffer directly: freetype-py's ``bitmap.buffer`` builds a
    # Python list of every byte, which was most of the rendering time.
    raw = np.ctypeslib.as_array(bm._FT_Bitmap.buffer, shape=(bm.rows * abs(bm.pitch),))
    arr = raw.reshape(bm.rows, abs(bm.pitch))[:, :bm.width].copy()
    return arr, g.bitmap_left, g.bitmap_top


def render(text: str, p: RenderParams) -> Rendered:
    """Render one line. ``origin`` is where the baseline starts in the result."""
    shaped = shape(p.face, text, p.size_px * SS, p.variations, p.vertical)
    has_vert = p.vertical and [g.gid for g in shaped] != [g.gid for g in shape(p.face, text, p.size_px * SS, p.variations)]
    pen = 0.0
    pieces = []
    char_x: dict[int, float] = {}
    with _lock:
        for g in shaped:
            char_x.setdefault(g.cluster, pen / SS)
            bmp, left, top = _glyph_bitmap(p.face, g.gid, p.size_px * SS, p.h_scale, p.skew_deg)
            if bmp.size:
                pieces.append((bmp, pen + g.x_offset * p.h_scale + left, -g.y_offset + top))
            pen += g.x_advance * p.h_scale + p.tracking_px * SS
    advance = pen / SS
    pad = int(SS * (3 * p.blur_sigma + 2))
    if not pieces:
        return Rendered(np.zeros((1, max(1, int(advance))), np.float32), (0.0, 0.0), advance,
                        [char_x.get(i, advance) for i in range(len(text))])
    x0 = min(0.0, min(x for _, x, _ in pieces))
    x1 = max(pen, max(x + b.shape[1] for b, x, _ in pieces))
    asc = max(t for _, _, t in pieces)
    desc = max(b.shape[0] - t for b, _, t in pieces)
    # room for the rotated line: the far end moves up or down by width * sin(angle)
    rot_pad = int(np.ceil(abs(np.sin(np.radians(p.rotation_deg))) * (x1 - x0))) if p.rotation_deg else 0
    pad += rot_pad
    w = int(np.ceil(x1 - x0)) + 2 * pad
    h = int(np.ceil(asc + desc)) + 2 * pad
    # round to a multiple of SS so downsampling is exact
    w += (-w) % SS
    h += (-h) % SS
    canvas = np.zeros((h, w), np.uint16)
    ox, oy = pad - x0, pad + asc  # baseline start in the supersampled canvas
    for bmp, x, top in pieces:
        cx, cy = int(round(ox + x)), int(round(oy - top))
        hh, ww = bmp.shape
        sub = canvas[cy:cy + hh, cx:cx + ww]
        sub += bmp[:sub.shape[0], :sub.shape[1]]
    cov = np.minimum(canvas, 255).astype(np.float32) / 255.0
    if p.rotation_deg:
        m = cv2.getRotationMatrix2D((ox, oy), p.rotation_deg, 1.0)
        cov = cv2.warpAffine(cov, m, (w, h), flags=cv2.INTER_LINEAR)
    small = cv2.resize(cov, (w // SS, h // SS), interpolation=cv2.INTER_AREA)
    if p.blur_sigma > 0.05:
        small = cv2.GaussianBlur(small, (0, 0), p.blur_sigma)
    xs = [char_x.get(i) for i in range(len(text))]
    for i in range(len(xs)):  # characters inside a ligature share its start
        if xs[i] is None:
            xs[i] = xs[i - 1] if i else 0.0
    return Rendered(np.clip(small, 0, 1), (ox / SS, oy / SS), advance, xs, has_vert)


def composite(bg: np.ndarray, r: Rendered, p: RenderParams, at: tuple[float, float]) -> np.ndarray:
    """Draw rendered text onto a BGR image with its baseline start at ``at`` (sub-pixel)."""
    out = bg.copy()
    fx, fy = at[0] - r.origin[0], at[1] - r.origin[1]
    ix, iy = int(np.floor(fx)), int(np.floor(fy))
    m = np.float32([[1, 0, fx - ix], [0, 1, fy - iy]])
    cov = cv2.warpAffine(r.coverage, m, (r.coverage.shape[1] + 1, r.coverage.shape[0] + 1))
    h, w = out.shape[:2]
    x0, y0 = max(0, ix), max(0, iy)
    x1, y1 = min(w, ix + cov.shape[1]), min(h, iy + cov.shape[0])
    if x1 <= x0 or y1 <= y0:
        return out
    a = cov[y0 - iy:y1 - iy, x0 - ix:x1 - ix, None] * p.opacity
    color = np.array(p.color, np.float32)[None, None, :]
    region = out[y0:y1, x0:x1].astype(np.float32)
    out[y0:y1, x0:x1] = np.clip(region * (1 - a) + color * a, 0, 255).astype(np.uint8)
    return out
