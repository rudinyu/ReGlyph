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
from dataclasses import dataclass, replace
from pathlib import Path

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
    quads: tuple | None = None  # lines found already (``find_lines``): recognise these, look for no others
    row: bool = False  # with point_mu: every line on the point's row, not only the one under it


_model_cache: str | None = None  # where loading the models keeps what it prepared (``ppocr_onnx._session``)


def init_worker(model_cache: str | None = None) -> None:
    global _model_cache
    _model_cache = model_cache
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
        _pipeline = OcrPipeline(models, cache=Path(_model_cache) if _model_cache else None)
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


def read_pixels(png: bytes, quad: list[list[float]] | None = None) -> str:
    """The text OCR reads in a small picture (a line just edited, read back): of
    the line at ``quad``, or of all it finds there."""
    import cv2
    import numpy as np

    img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        return ""
    lines = _pipe().run(img) if quad is None else _pipe().recognize_quads(img, [np.array(quad, np.float32)])
    return " ".join(ln.text for ln in lines)


def _doc(path: str):
    import pymupdf

    key = file_state(path)
    d = _docs.pop(key, None) or pymupdf.open(path)
    while len(_docs) >= 2:
        _docs.pop(next(iter(_docs))).close()
    _docs[key] = d
    return d


def _page(job: OcrJob):
    """The document and the page to read, without text the user added in ReGlyph:
    that is edited as text, and the rest reads the same with or without it."""
    from ..document.pdf.added_text import strip_marked

    doc = _doc(job.path)
    if doc.is_pdf:
        strip_marked(doc, job.page)
    return doc, doc[job.page]


def _line_at(quads, pt, slack_px: float = 6.0):
    """The detected line containing pt (or the nearest one within ``slack_px``)."""
    import cv2

    best = None
    for q in quads:
        d = cv2.pointPolygonTest(q.reshape(-1, 1, 2), pt, True)  # > 0 inside, distance otherwise
        if d >= -slack_px and (best is None or d > best[0]):
            best = (d, q)
    return [best[1]] if best else []


def _row_at(quads, x: float, y: float):
    """The detected lines whose height, and half as much above and below, takes in
    ``y``: all that ``rpc.server._piece_at`` can choose from on a whole page, and
    the neighbours that single characters of the row are joined with."""
    from ..ocr import columns

    out = []
    for q in quads:
        top, bottom = float(q[:, 1].min()), float(q[:, 1].max())
        slack = 0.5 * (bottom - top)
        if columns.is_tall(q):  # a column of vertical text: the one clicked, or one right beside the point
            slack = 0.5 * float(q[:, 0].max() - q[:, 0].min())
            if not q[:, 0].min() - slack <= x <= q[:, 0].max() + slack:
                continue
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


_page_image: tuple | None = None  # (key, image, its lines once found) of the whole page read last, as the OCR sees it


def _prepared(job: OcrJob, page, scale: float, clip):
    """The pixels to read. A whole page is kept for the next part of it."""
    global _page_image
    if job.rect_mu is not None:
        return _pipe().prepare(_image(page, scale, clip))
    key = (file_state(job.path), job.page, scale)
    if _page_image is None or _page_image[0] != key:
        _page_image = (key, _pipe().prepare(_image(page, scale, clip)), None)
    return _page_image[1]


_cells: tuple | None = None  # (key, the table cells of the page looked at last, in its points)


def _page_cells(job: OcrJob, page, scale: float) -> list:
    """The table cells of a whole page. A click reads only a band of it, which may not show the
    upper and lower side of a cell; they are found once for all clicks on the page."""
    global _cells
    key = (file_state(job.path), job.page)
    if _cells is None or _cells[0] != key:
        from ..document.image_cells import DPI, image_cells, true_unit

        long = max(page.rect.width, page.rect.height)
        k = min(scale, DPI / 72 / true_unit(long, 1.0))
        found = image_cells(_image(page, k, page.rect), 72 * true_unit(long, k))
        _cells = (key, [replace(c, quad=[[x / k, y / k] for x, y in c.quad]) for c in found])
    return _cells[1]


def _lines_of(img, job: OcrJob, page, scale: float, clip) -> list:
    """The text lines of ``img`` (what ``clip`` shows of the page), those over two cells of a table
    cut at the rule between them (ADR 0023)."""
    from ..document.image_cells import cut_lines, true_unit

    lines = _pipe().detect(img)
    if not lines:
        return lines
    dx, dy = clip.x0 - page.rect.x0, clip.y0 - page.rect.y0
    cells = [replace(c, quad=[[(x - dx) * scale, (y - dy) * scale] for x, y in c.quad])
             for c in _page_cells(job, page, scale)]
    return cut_lines(lines, cells, true_unit(max(page.rect.width, page.rect.height), scale))


def _detected(img, job: OcrJob, page, scale: float, clip) -> list:
    """``_lines_of``; those of the page kept by ``_prepared`` are found once."""
    global _page_image
    if _page_image is None or _page_image[1] is not img:
        return _lines_of(img, job, page, scale, clip)
    if _page_image[2] is None:
        _page_image = (*_page_image[:2], _lines_of(img, job, page, scale, clip))
    return list(_page_image[2])


PART_LINES = 6  # about a second's work on a slow computer


def find_lines(job: OcrJob) -> list[tuple]:
    """Where the text lines of a page are, in parts to be read one after the other
    (``OcrJob.quads``), so that a click does not wait for the whole page. Lines
    side by side stay in one part: they can belong together (合　　計); columns of
    vertical text are whole and can be read apart."""
    from ..ocr.columns import is_tall

    doc, page = _page(job)
    scale = _scale(doc, page, job)
    img = _prepared(job, page, scale, page.rect)
    parts, part, bottom = [], [], 0.0
    for q in _detected(img, job, page, scale, page.rect):
        if len(part) >= PART_LINES and (float(q[:, 1].min()) > bottom or all(is_tall(x) for x in (*part, q))):
            parts.append(tuple(part))
            part, bottom = [], 0.0
        part.append(q)
        bottom = max(bottom, float(q[:, 1].max()))
    return [*parts, tuple(part)] if part else parts


def blanks(job: OcrJob, texts: list | None = None) -> dict:
    """The places of a page to fill in (``ocr.blanks``) and its seals: ``texts`` are the
    boxes of a native page's text (user space); without them the text is found in the image."""
    import cv2
    import pymupdf

    from ..document.pdf.page_space import to_mupdf

    from ..ocr import blanks as finder
    from ..ocr import seals

    doc, page = _page(job)
    scale = _scale(doc, page, job)
    user = _to_user(page, scale, page.rect)
    img = _image(page, scale, page.rect)
    pictures = []
    if texts is None:
        seen = _prepared(job, page, scale, page.rect)
        lines = _pipe().line_boxes(seen, _detected(seen, job, page, scale, page.rect))
        around = [(min(p[0] for p in q), min(p[1] for p in q), max(p[0] for p in q), max(p[1] for p in q)) for q in lines]
    else:
        m = (to_mupdf(page) * pymupdf.Matrix(page.rotation_matrix)
             * pymupdf.Matrix(scale, scale))
        around = [tuple((pymupdf.Rect(t) * m).normalize()) for t in texts]
        placed = pymupdf.Matrix(page.rotation_matrix) * pymupdf.Matrix(scale, scale)
        pictures = [tuple((pymupdf.Rect(i["bbox"]) * placed).normalize()) for i in page.get_image_info()]
    stamps = [s.box for s, _ in seals.find(img)]
    found = finder.find(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), around, 1.0, stamps, pictures)

    def quad(b):
        return user([(b[0], b[1]), (b[2], b[1]), (b[2], b[3]), (b[0], b[3])])

    return {"fields": [{"kind": b.kind, "quad": quad(b.box)} for b in found], "seals": [quad(b) for b in stamps],
            "texts": [quad(t) for t in around] if texts is None else None}


def _to_user(page, scale: float, clip):
    """Turns a quad in image pixels into PDF user space."""
    import pymupdf

    from ..document.pdf.page_space import to_mupdf

    # (MuPDF's page space is that of the page before /Rotate; the image shows it turned)
    inv = ~(to_mupdf(page) * pymupdf.Matrix(page.rotation_matrix))

    def point(p):
        q = pymupdf.Point(clip.x0 + p[0] / scale, clip.y0 + p[1] / scale) * inv
        return [round(q.x, 2), round(q.y, 2)]

    return lambda quad: [point(p) for p in quad]


def boxes(job: OcrJob) -> list[list]:
    """Where the text of a page stands, not read yet (seconds instead of a minute without a GPU)."""
    doc, page = _page(job)
    scale = _scale(doc, page, job)
    img = _prepared(job, page, scale, page.rect)
    return [_to_user(page, scale, page.rect)(q) for q in _pipe().line_boxes(img, _detected(img, job, page, scale, page.rect))]


def seal_check(job: OcrJob, quad_user: list | None) -> bool:
    """Whether what stands at ``job.point_mu`` (and the line read there,
    ``quad_user``) is a seal's own content."""
    import numpy as np
    import pymupdf

    from ..document.pdf.page_space import to_mupdf

    from ..ocr.seals import seal_content

    doc, page = _page(job)
    scale = _scale(doc, page, job)

    def px(q):
        return ((q.x - page.rect.x0) * scale, (q.y - page.rect.y0) * scale)

    quad = None
    if quad_user is not None:
        seen = to_mupdf(page) * pymupdf.Matrix(page.rotation_matrix)
        quad = np.array([px(pymupdf.Point(*p) * seen) for p in quad_user], np.float32)
    return seal_content(_image(page, scale, page.rect), px(pymupdf.Point(*job.point_mu)), quad)


def _char(char: str, quad: list, confidence: float, flags, alternatives, rivals=(), apart=None) -> dict:
    """One character of a result; the pipeline's own flags (a lexicon fix, restored
    punctuation) and their alternatives, and what else the model saw there (``ocr.choose``),
    go along only when there are any."""
    out = {"char": char, "quad": quad, "confidence": confidence}
    if flags:
        out["flags"], out["alternatives"] = list(flags), list(alternatives)
    if rivals:
        out["rivals"] = [[c, round(p, 3)] for c, p in rivals]
    if apart:
        out["apart"] = apart
    return out


def run(job: OcrJob) -> dict:
    import numpy as np
    import pymupdf

    from ..ocr import columns

    t0 = time.perf_counter()
    doc, page = _page(job)
    clip = pymupdf.Rect(job.rect_mu) & page.rect if job.rect_mu else page.rect
    scale = _scale(doc, page, job)
    img = _prepared(job, page, scale, clip)
    t1 = time.perf_counter()
    pipe = _pipe()
    quads = _detected(img, job, page, scale, clip) if job.quads is None else list(job.quads)
    if job.point_mu is not None:
        px = ((job.point_mu[0] - clip.x0) * scale, (job.point_mu[1] - clip.y0) * scale)
        quads = _row_at(quads, *px) if job.row else _line_at(quads, px)
        if job.rect_mu is not None and quads and columns.is_tall(quads[0]):
            quads = []  # a band shows only a piece of a column: the caller asks for the whole page
    lines = pipe.recognize_quads(img, quads)
    t2 = time.perf_counter()
    quad = _to_user(page, scale, clip)
    out = []
    for ln in lines:
        out.append({"text": ln.text, "quad": quad(ln.quad), "confidence": ln.confidence,
                    "orientation": ln.orientation, "reading_order": ln.reading_order,
                    "chars": [_char(c.char, quad(c.quad), c.confidence, c.flags, c.alternatives, c.rivals,
                                    c.apart and quad(c.apart))
                              for c in ln.chars]})
    return {"lines": out, "scale": scale, "render_ms": round((t1 - t0) * 1000),
            "ocr_ms": round((t2 - t1) * 1000), "models": _pipe().models.id}
