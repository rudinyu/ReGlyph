"""Tile rendering in worker processes.

PyMuPDF is not thread-safe, so every worker process opens its own copy of
each document and renders independently. Tiles are written to the cache
directory; only the file path travels back over JSON-RPC (architecture plan
section 2: large images never go into JSON).
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from . import file_state

_docs: dict[tuple, object] = {}  # file_state -> open pymupdf.Document, least recent first


@dataclass(frozen=True)
class TileSpec:
    path: str  # source PDF
    doc_key: str  # stable cache key for the document (sha prefix)
    page: int
    scale: float  # device pixels per PDF point
    tx: int  # tile column; -1 = whole page (thumbnail)
    ty: int
    tile_px: int
    fmt: str  # "png" | "jpeg"
    rev: int = 0  # page revision; bumped whenever an edit changes the page
    session: str = ""  # edit session token; revisions are only unique within one session

    def file_name(self) -> str:
        s = int(round(self.scale * 1000))
        r = f"_r{self.rev}" + (f"_{self.session}" if self.session else "") if self.rev else ""
        return f"{self.doc_key}/p{self.page:05d}{r}_s{s}_t{self.tx}_{self.ty}_{self.tile_px}.{self.fmt}"


MAX_OPEN_DOCS = 4  # per worker; older documents are closed first


def _doc(path: str):
    import pymupdf

    key = file_state(path)
    d = _docs.pop(key, None)
    if d is None:
        d = pymupdf.open(path)
        while len(_docs) >= MAX_OPEN_DOCS:
            _docs.pop(next(iter(_docs))).close()
    _docs[key] = d  # re-insert: dict order is the recency order
    return d


def warm(path: str) -> int:
    """Open the document in this worker ahead of time; returns worker pid."""
    _doc(path)
    return os.getpid()


def changed_areas(original: str, edited: str, page: int, lines: list) -> list[tuple[float, float, float, float]]:
    """Where an edited page looks different from the page as opened
    (``session.verify.changed_areas``)."""
    from ..session.verify import changed_areas as compare

    return compare(_doc(original)[page], _doc(edited)[page], lines)


def encode_png(pix) -> bytes:
    """Lossless PNG. Most document tiles are pure gray (black text on white,
    anti-aliased); those are written as 8-bit gray, which is about three times
    faster to encode and smaller. Anything with colour keeps RGB."""
    import cv2
    import numpy as np

    arr = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.w, pix.n)
    if pix.n == 3 and (arr[:, :, 0] == arr[:, :, 1]).all() and (arr[:, :, 1] == arr[:, :, 2]).all():
        ok, buf = cv2.imencode(".png", arr[:, :, 0], [cv2.IMWRITE_PNG_COMPRESSION, 1,
                                                      cv2.IMWRITE_PNG_STRATEGY, cv2.IMWRITE_PNG_STRATEGY_RLE])
        if ok:
            return buf.tobytes()
    return pix.tobytes("png")


_native: dict[tuple[str, int], tuple[object, float]] = {}  # (path, page) -> (pixels, px per pt), last two


def _magnified(page, path: str, pno: int, scale: float, clip):
    """An image document shown larger than its own pixels: resampled from those
    pixels with Lanczos. MuPDF interpolates smoothly enough that a 757 px wide
    contract scan looked visibly softer in ReGlyph than in other viewers.
    None for PDFs and wherever the image is not magnified (MuPDF is right there)."""
    import cv2
    import numpy as np
    import pymupdf

    doc = page.parent
    if doc.is_pdf:
        return None
    key = (path, pno)
    if key not in _native:
        native_w = pymupdf.Pixmap(path).width if pno == 0 else 0
        ns = native_w / page.rect.width if native_w and page.rect.width else 0.0
        if ns <= 0:
            return None
        pix = page.get_pixmap(matrix=pymupdf.Matrix(ns, ns), alpha=False)
        arr = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.w, pix.n).copy()
        while len(_native) >= 2:
            _native.pop(next(iter(_native)))
        _native[key] = (arr, ns)
    arr, ns = _native[key]
    k = scale / ns
    if k <= 1.05:
        return None
    r = page.rect if clip is None else clip
    ir = (r * pymupdf.Matrix(scale, scale)).irect  # the pixels MuPDF would draw (same size)
    w, h = ir.width, ir.height
    if w <= 0 or h <= 0:
        return None
    # pixel centres: source (sx + 0.5) / ns points -> destination pt * scale - ir.x0 - 0.5
    x00, y00 = page.rect.x0 * scale, page.rect.y0 * scale
    m = np.float32([[k, 0, 0.5 * k - 0.5 + x00 - ir.x0],
                    [0, k, 0.5 * k - 0.5 + y00 - ir.y0]])
    out = cv2.warpAffine(arr, m, (w, h), flags=cv2.INTER_LANCZOS4, borderMode=cv2.BORDER_REPLICATE)
    if out.ndim == 2:
        out = out[:, :, None]
    cs = pymupdf.csGRAY if out.shape[2] == 1 else pymupdf.csRGB
    return pymupdf.Pixmap(cs, w, h, np.ascontiguousarray(out).tobytes(), False)


def render_tile(spec: TileSpec, cache_dir: str) -> dict:
    import time

    import pymupdf

    out = Path(cache_dir) / spec.file_name()
    if out.exists():
        return {"file": str(out), "cached": True, "ms": 0.0}
    t0 = time.perf_counter()
    page = _doc(spec.path)[spec.page]
    m = pymupdf.Matrix(spec.scale, spec.scale)
    clip = None
    if spec.tx >= 0:
        r = page.rect
        t = spec.tile_px / spec.scale  # tile edge in points
        clip = pymupdf.Rect(r.x0 + spec.tx * t, r.y0 + spec.ty * t,
                            r.x0 + (spec.tx + 1) * t, r.y0 + (spec.ty + 1) * t) & r
    pix = _magnified(page, spec.path, spec.page, spec.scale, clip)
    if pix is None:
        pix = page.get_pixmap(matrix=m, clip=clip, alpha=False)
    t1 = time.perf_counter()
    data = pix.tobytes("jpeg", jpg_quality=80) if spec.fmt == "jpeg" else encode_png(pix)
    t2 = time.perf_counter()
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(out.suffix + f".{os.getpid()}.tmp")
    tmp.write_bytes(data)
    os.replace(tmp, out)  # atomic: readers never see half-written tiles
    return {"file": str(out), "cached": False, "w": pix.width, "h": pix.height,
            "render_ms": (t1 - t0) * 1000, "encode_ms": (t2 - t1) * 1000, "bytes": len(data)}
