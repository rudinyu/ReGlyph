"""OCR in its own worker process pool (separate from tile rendering, plan section 2).

Each worker loads the models once. A job renders the requested page region
from the document file, runs detection + recognition, and returns lines in
PDF user space (plan section 9: coordinates outside the imaging subsystem are
user space).
"""

from __future__ import annotations

from functools import lru_cache

import os
import time
from dataclasses import dataclass

from . import file_state

_pipeline = None
_docs: dict[tuple, object] = {}  # file_state -> open document


@dataclass(frozen=True)
class OcrJob:
    path: str  # file the page is rendered from (working copy for edited PDFs)
    page: int
    rect_mu: tuple[float, float, float, float] | None  # MuPDF page space; None = whole page
    scale: float | None  # px per pt; None = native resolution for images, 300 dpi otherwise
    point_mu: tuple[float, float] | None = None  # recognise only the line under this point (a click)
    row: bool = False  # with point_mu: every line on the point's row, not only the one under it


def init_worker() -> None:
    os.dup2(2, 1)  # nothing printed may reach the JSON-RPC stream
    from ..rpc.server import _exit_with_parent

    _exit_with_parent()


def _pipe():
    global _pipeline
    if _pipeline is None:
        from ..ocr.models import find_models
        from ..ocr.pipeline import OcrPipeline

        models = find_models()
        if models is None:
            raise FileNotFoundError("OCR models not found (run tools/convert_models/convert.py)")
        _pipeline = OcrPipeline(models)
    return _pipeline


def warm() -> dict:
    """Load the models and run one small inference (Core ML compiles on first use)."""
    import numpy as np

    t = time.perf_counter()
    p = _pipe()
    img = np.full((64, 256, 3), 255, np.uint8)
    p.recognize_quads(img, [np.array([[4, 8], [250, 8], [250, 56], [4, 56]], np.float32)])
    return {"ms": round((time.perf_counter() - t) * 1000), "models": p.models.id,
            "providers": p.models.rec_providers}


def _doc(path: str):
    import pymupdf

    key = file_state(path)
    d = _docs.pop(key, None) or pymupdf.open(path)
    while len(_docs) >= 2:
        _docs.pop(next(iter(_docs))).close()
    _docs[key] = d
    return d


def _line_at(quads, pt, slack_px: float = 6.0):
    """The detected line containing pt (or the nearest one within ``slack_px``)."""
    import cv2

    best = None
    for q in quads:
        d = cv2.pointPolygonTest(q.reshape(-1, 1, 2), pt, True)  # > 0 inside, distance otherwise
        if d >= -slack_px and (best is None or d > best[0]):
            best = (d, q)
    return [best[1]] if best else []


def _row_at(quads, y: float):
    """The detected lines whose height, and half as much above and below, takes in
    ``y``: all that ``rpc.server._piece_at`` can choose from on a whole page, and
    the neighbours that single characters of the row are joined with."""
    out = []
    for q in quads:
        top, bottom = float(q[:, 1].min()), float(q[:, 1].max())
        slack = 0.5 * (bottom - top)
        if top - slack <= y <= bottom + slack:
            out.append(q)
    return out


@lru_cache(maxsize=8)
def _native_width(state: tuple) -> int:
    import pymupdf

    return pymupdf.Pixmap(state[0]).width


def _scale(doc, page, job: OcrJob) -> float:
    if job.scale:
        return job.scale
    if not doc.is_pdf:
        # An image document: its own pixels. MuPDF lists no embedded images for
        # it (the page *is* the image), so the width comes from the file; the
        # 300-dpi fallback once rendered such images upscaled ~3x, and OCR read
        # them differently (lost spaces, isolated characters, leading marks).
        scale = _native_width(file_state(job.path)) / page.rect.width if page.rect.width else 1.0
        return min(max(scale, 0.25), 6.0)
    return 300 / 72


def _image(page, scale: float, clip):
    import cv2
    import numpy as np
    import pymupdf

    pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=clip, alpha=False)
    img = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.w, pix.n)
    return cv2.cvtColor(img, cv2.COLOR_RGB2BGR if pix.n == 3 else cv2.COLOR_GRAY2BGR)


def seal_check(job: OcrJob, quad_user: list | None) -> bool:
    """Whether what stands at ``job.point_mu`` (and the line read there,
    ``quad_user``) is a seal's own content."""
    import numpy as np
    import pymupdf

    from ..ocr.seals import seal_content

    doc = _doc(job.path)
    page = doc[job.page]
    scale = _scale(doc, page, job)

    def px(q):
        return ((q.x - page.rect.x0) * scale, (q.y - page.rect.y0) * scale)

    quad = None
    if quad_user is not None:
        quad = np.array([px(pymupdf.Point(*p) * page.transformation_matrix) for p in quad_user], np.float32)
    return seal_content(_image(page, scale, page.rect), px(pymupdf.Point(*job.point_mu)), quad)


def _char(char: str, quad: list, confidence: float, flags, alternatives) -> dict:
    """One character of a result; the pipeline's own flags (a lexicon fix, restored
    punctuation) and their alternatives go along only when there are any."""
    out = {"char": char, "quad": quad, "confidence": confidence}
    if flags:
        out["flags"], out["alternatives"] = list(flags), list(alternatives)
    return out


def run(job: OcrJob) -> dict:
    import numpy as np
    import pymupdf

    t0 = time.perf_counter()
    doc = _doc(job.path)
    page = doc[job.page]
    clip = pymupdf.Rect(job.rect_mu) & page.rect if job.rect_mu else page.rect
    scale = _scale(doc, page, job)
    img = _image(page, scale, clip)
    t1 = time.perf_counter()
    pipe = _pipe()
    img = pipe.prepare(img)
    quads = pipe.detect(img)
    if job.point_mu is not None:
        px = ((job.point_mu[0] - clip.x0) * scale, (job.point_mu[1] - clip.y0) * scale)
        quads = _row_at(quads, px[1]) if job.row else _line_at(quads, px)
    lines = pipe.recognize_quads(img, quads)
    t2 = time.perf_counter()
    inv = ~pymupdf.Matrix(page.transformation_matrix)

    def to_user(p):
        q = pymupdf.Point(clip.x0 + p[0] / scale, clip.y0 + p[1] / scale) * inv
        return [round(q.x, 2), round(q.y, 2)]

    def quad(q):
        return [to_user(p) for p in q]

    out = []
    for ln in lines:
        out.append({"text": ln.text, "quad": quad(ln.quad), "confidence": ln.confidence,
                    "orientation": ln.orientation, "reading_order": ln.reading_order,
                    "chars": [_char(c.char, quad(c.quad), c.confidence, c.flags, c.alternatives)
                              for c in ln.chars]})
    return {"lines": out, "scale": scale, "render_ms": round((t1 - t0) * 1000),
            "ocr_ms": round((t2 - t1) * 1000), "models": _pipe().models.id}
