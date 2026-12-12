"""Check a saved copy against its original.

Two checks, both on the files as written (the saved copy is opened from
disk, never from ReGlyph's memory):

- **Pixels.** Every page of both files is rendered at the same scale and the
  areas that differ are collected. A change is *expected* when it lies on a
  row that an edit touched (the edited line, give or take a quarter of its
  height); anything else, on an edited page or not, is reported as a change
  outside the edits.
- **Text.** For each edit of a PDF's own text, the old text must be
  extractable on that page fewer times than in the original (once fewer per
  edit), and the new text must be extractable at least as often as it was
  written. Edits of image text have no text layer to check.

Coordinates are MuPDF page space of the unrotated page (as glyph boxes are),
so a band of an edited line is a band of y in that space on any rotation.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pymupdf

THRESHOLD = 40  # grey-level difference that counts as a change (JPEG re-encoding stays below it)
MIN_PIXELS = 3  # smaller differences are rendering noise
MAX_SIDE_PX = 3000  # longest rendered side; larger pages are rendered smaller


@dataclass
class Band:
    """The rows of one edit: y0..y1 in unrotated MuPDF page space."""
    page: int
    y0: float
    y1: float

    def covers(self, r: tuple[float, float, float, float]) -> bool:
        slack = (self.y1 - self.y0) / 4
        return r[1] < self.y1 + slack and r[3] > self.y0 - slack


@dataclass
class TextCheck:
    page: int
    old: str
    new: str


@dataclass
class Report:
    pages: int = 0
    changed_pages: list[int] = field(default_factory=list)
    outside: list[dict] = field(default_factory=list)  # {"page", "rect"}: changes no edit explains
    text: list[dict] = field(default_factory=list)  # {"page", "text", "issue": "old_remains" | "new_missing"}
    mismatch: str = ""  # page count or size differs: the pixels were not compared
    cancelled: bool = False

    @property
    def ok(self) -> bool:
        return not (self.outside or self.text or self.mismatch or self.cancelled)


def _render(page: pymupdf.Page, zoom: float) -> np.ndarray:
    pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), colorspace=pymupdf.csGRAY, alpha=False)
    return np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.w)


def changed_boxes(a: pymupdf.Page, b: pymupdf.Page) -> list[tuple[float, float, float, float]]:
    """Boxes (unrotated MuPDF page space of ``a``) where two renderings differ.
    ``b`` is rendered to the same pixel size (an image saved with another dpi
    has another page size in points, but the same pixels)."""
    import cv2

    zoom = min(2.0, MAX_SIDE_PX / max(a.rect.width, a.rect.height, 1))
    ga, gb = _render(a, zoom), _render(b, zoom * a.rect.width / b.rect.width)
    h, w = min(ga.shape[0], gb.shape[0]), min(ga.shape[1], gb.shape[1])
    diff = cv2.absdiff(ga[:h, :w], gb[:h, :w]) > THRESHOLD
    if not diff.any():
        return []
    mask = cv2.dilate(diff.astype(np.uint8), np.ones((5, 5), np.uint8))  # join the strokes of one glyph
    n, _labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    derotate = a.derotation_matrix
    out = []
    for x, y, bw, bh, _area in stats[1:n]:
        if int(diff[y:y + bh, x:x + bw].sum()) < MIN_PIXELS:
            continue
        r = pymupdf.Rect(x / zoom, y / zoom, (x + bw) / zoom, (y + bh) / zoom) * derotate
        out.append((round(r.x0, 2), round(r.y0, 2), round(r.x1, 2), round(r.y1, 2)))
    return out


def _count(page: pymupdf.Page, s: str) -> int:
    return page.get_text().count(s) if s else 0


def compare(original: Path, saved: Path, bands: list[Band] = (), texts: list[TextCheck] = (),
            cancelled=None) -> Report:
    rep = Report()
    try:
        a, b = pymupdf.open(str(original)), pymupdf.open(str(saved))
    except Exception as e:  # a format MuPDF cannot read back (e.g. WebP): say so, do not guess
        rep.mismatch = f"the saved copy cannot be read for checking ({e})"
        return rep
    with a, b:
        rep.pages = a.page_count
        if a.page_count != b.page_count:
            rep.mismatch = f"the saved copy has {b.page_count} pages, the original {a.page_count}"
            return rep
        for pno in range(a.page_count):
            if cancelled and cancelled():
                rep.cancelled = True
                return rep
            pa, pb = a[pno], b[pno]
            ra, rb = pa.rect, pb.rect
            if abs(ra.width / ra.height - rb.width / rb.height) > 0.005 * ra.width / ra.height:
                rep.mismatch = f"page {pno + 1} has another shape in the saved copy"
                return rep
            boxes = changed_boxes(pa, pb)
            if boxes:
                rep.changed_pages.append(pno)
            mine = [bd for bd in bands if bd.page == pno]
            rep.outside += [{"page": pno, "rect": r} for r in boxes if not any(bd.covers(r) for bd in mine)]
        by_page: dict[tuple[int, str], int] = {}
        for t in texts:
            by_page[(t.page, t.old)] = by_page.get((t.page, t.old), 0) + 1
        for (pno, old), n in by_page.items():
            before, after = _count(a[pno], old), _count(b[pno], old)
            # a new text may contain the old one ("12" -> "120"): those do not count against it
            made = sum(t.new.count(old) for t in texts if t.page == pno)
            if after > max(0, before - n) + made:
                rep.text.append({"page": pno, "text": old, "issue": "old_remains"})
        wanted: dict[tuple[int, str], int] = {}
        for t in texts:
            if t.new.strip():
                wanted[(t.page, t.new)] = wanted.get((t.page, t.new), 0) + 1
        for (pno, new), n in wanted.items():
            # counted against the original: the page may hold the new text already
            # elsewhere, and an old text that contained it ("120" -> "12") took one away
            lost = sum(t.old.count(new) for t in texts if t.page == pno)
            if _count(b[pno], new) < _count(a[pno], new) + n - lost:
                rep.text.append({"page": pno, "text": new, "issue": "new_missing"})
    return rep
