"""Check a saved copy against its original.

Two checks, both on the files as written (the saved copy is opened from
disk, never from ReGlyph's memory):

- **Pixels.** Every page of both files is rendered in colour at the same
  scale and compared. A difference is *expected* inside the area an edit
  changed (its old and new glyphs, or the line of a raster edit), give or
  take a little for anti-aliasing; every other difference, on an edited
  page or not, is reported as a change outside the edits.
- **Text.** For each edit of a PDF's own text, the old text must be
  extractable on that page fewer times than in the original (once fewer per
  edit), and the new text must be extractable at least as often as it was
  written. Spacing is compared loosely (runs of white space as one space).
  Edits of image text have no text layer to check.

Coordinates are MuPDF page space of the unrotated page (as glyph boxes are);
an edit's area is turned with the page before it is masked.

A saved copy MuPDF cannot open (WebP) is read with OpenCV instead; only
when neither can read it is the copy reported as not checked.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pymupdf

THRESHOLD = 12  # colour difference (0-255, any channel) that counts as a change
LOSSY_THRESHOLD = 40  # for a copy saved as JPEG: re-encoding stays below it
LOSSY = {".jpg", ".jpeg"}
MIN_PIXELS = 3  # smaller differences are rendering noise
JOIN_PT = (12.0, 2.0)  # changes this near each other, across and down, are one place (``changed_areas``)
MAX_SIDE_PX = 3000  # longest rendered side; larger pages are rendered smaller


@dataclass
class Band:
    """The area one edit changed: x0, y0, x1, y1 in unrotated MuPDF page space."""
    page: int
    x0: float
    y0: float
    x1: float
    y1: float

    def padded(self) -> pymupdf.Rect:
        """The area with room for anti-aliasing and glyphs drawn a little past
        their boxes: a quarter of the line height up and down, half of it
        sideways, at least 2 pt."""
        h = self.y1 - self.y0
        dy, dx = max(2.0, h / 4), max(2.0, h / 2)
        return pymupdf.Rect(self.x0 - dx, self.y0 - dy, self.x1 + dx, self.y1 + dy)


@dataclass
class TextCheck:
    page: int
    old: str
    new: str
    in_lines: bool = False  # the new text is broken into lines, which extraction puts blanks between


@dataclass
class Report:
    pages: int = 0
    changed_pages: list[int] = field(default_factory=list)
    outside: list[dict] = field(default_factory=list)  # {"page", "rect"}: changes no edit explains
    text: list[dict] = field(default_factory=list)  # {"page", "text", "issue": "old_remains" | "new_missing"}
    mismatch: str = ""  # page count or size differs: the pixels were not compared
    unchecked: str = ""  # a file could not be read back: nothing was compared
    cancelled: bool = False

    @property
    def ok(self) -> bool:
        return not (self.outside or self.text or self.mismatch or self.unchecked or self.cancelled)


def _render(page: pymupdf.Page, zoom: float) -> np.ndarray:
    pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), colorspace=pymupdf.csRGB, alpha=False)
    return np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.w, 3)


def _difference(a: pymupdf.Page, b: pymupdf.Page, threshold: int) -> tuple[np.ndarray, float]:
    """Where two renderings differ (bool, pixels), and the pixels per point of ``a``."""
    import cv2

    zoom = min(2.0, MAX_SIDE_PX / max(a.rect.width, a.rect.height, 1))
    ga, gb = _render(a, zoom), _render(b, zoom * a.rect.width / b.rect.width)
    h, w = min(ga.shape[0], gb.shape[0]), min(ga.shape[1], gb.shape[1])
    return cv2.absdiff(ga[:h, :w], gb[:h, :w]).max(axis=2) > threshold, zoom


def _text_lines(page: pymupdf.Page) -> list[tuple[pymupdf.Rect, bool]]:
    """The page's lines of text as displayed, and whether each runs down the page."""
    turn, out = page.rotation_matrix, []
    for block in page.get_text("dict", flags=pymupdf.TEXTFLAGS_TEXT)["blocks"]:
        for line in block.get("lines", ()):
            dx, dy = line["dir"]
            down = abs(dx * turn.b + dy * turn.d) > abs(dx * turn.a + dy * turn.c)
            out.append((pymupdf.Rect(line["bbox"]) * turn, down != bool(line["wmode"] and abs(dx) > abs(dy))))
    return out


def _join_in_lines(boxes: list[tuple], lines: list[tuple[pymupdf.Rect, bool]]) -> list[tuple]:
    """Boxes of one line of text that meet along it are one place: in a heading, the
    upper and the lower part of one character stand further apart than small lines do."""
    rows: dict[int, list[tuple]] = {}
    out = []
    for box in boxes:
        x, y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        at = min((n for n, (r, _down) in enumerate(lines) if r.x0 <= x <= r.x1 and r.y0 <= y <= r.y1),
                 key=lambda n: abs((lines[n][0].y0 + lines[n][0].y1) / 2 - y), default=None)
        if at is None:
            out.append(box)
        else:
            rows.setdefault(at, []).append(box)
    for at, row in rows.items():
        i = 1 if lines[at][1] else 0  # along the line
        row.sort(key=lambda b: b[i])
        joined = [row[0]]
        for box in row[1:]:
            last = joined[-1]
            if box[i] <= last[i + 2]:
                joined[-1] = (min(last[0], box[0]), min(last[1], box[1]), max(last[2], box[2]), max(last[3], box[3]))
            else:
                joined.append(box)
        out += joined
    return out


def changed_areas(a: pymupdf.Page, b: pymupdf.Page, lines: list = ()) -> list[tuple[float, float, float, float]]:
    """The places where a page (``b``) looks different from what it was (``a``), for
    showing them: boxes in points of the page as displayed (top-left origin), from
    top to bottom. The changed letters of a word or a line make one place
    (``JOIN_PT``); lines apart stay apart. ``lines``: where edited lines stand in
    the page's images (same space), beside the page's own text."""
    import cv2

    diff, zoom = _difference(a, b, THRESHOLD)
    if not diff.any():
        return []
    kw, kh = (2 * max(1, round(v * zoom / 2)) + 1 for v in JOIN_PT)
    mask = cv2.dilate(diff.astype(np.uint8), np.ones((kh, kw), np.uint8))
    n, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    out = []
    for i, (x, y, bw, bh, _area) in enumerate(stats[1:n], 1):
        on = diff[y:y + bh, x:x + bw] & (labels[y:y + bh, x:x + bw] == i)
        if int(on.sum()) < MIN_PIXELS:
            continue
        rows, cols = np.nonzero(on.any(axis=1))[0], np.nonzero(on.any(axis=0))[0]
        out.append(tuple(round(float(v) / zoom, 2) for v in (
            x + cols[0], y + rows[0], x + cols[-1] + 1, y + rows[-1] + 1)))
    if len(out) > 1:
        across = [(pymupdf.Rect(r), r[3] - r[1] > r[2] - r[0]) for r in lines]
        out = _join_in_lines(out, across + _text_lines(b))
    return sorted(out, key=lambda r: (r[1], r[0]))


def changed_boxes(a: pymupdf.Page, b: pymupdf.Page, expected: list[pymupdf.Rect] = (),
                  threshold: int = THRESHOLD) -> tuple[bool, list[tuple[float, float, float, float]]]:
    """Whether two renderings differ at all, and the boxes (unrotated MuPDF page
    space of ``a``) where they differ outside ``expected`` (same space).
    ``b`` is rendered to the same pixel size (an image saved with another dpi
    has another page size in points, but the same pixels)."""
    import cv2

    diff, zoom = _difference(a, b, threshold)
    h, w = diff.shape
    if not diff.any():
        return False, []
    rotate = a.rotation_matrix
    for r in expected:
        rr = (pymupdf.Rect(r) * rotate) * zoom
        x0, y0 = max(0, int(rr.x0)), max(0, int(rr.y0))
        x1, y1 = min(w, int(np.ceil(rr.x1)) + 1), min(h, int(np.ceil(rr.y1)) + 1)
        if x1 > x0 and y1 > y0:
            diff[y0:y1, x0:x1] = False
    if not diff.any():
        return True, []
    mask = cv2.dilate(diff.astype(np.uint8), np.ones((5, 5), np.uint8))  # join the strokes of one glyph
    n, _labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    derotate = a.derotation_matrix
    out = []
    for x, y, bw, bh, _area in stats[1:n]:
        if int(diff[y:y + bh, x:x + bw].sum()) < MIN_PIXELS:
            continue
        r = pymupdf.Rect(x / zoom, y / zoom, (x + bw) / zoom, (y + bh) / zoom) * derotate
        out.append((round(r.x0, 2), round(r.y0, 2), round(r.x1, 2), round(r.y1, 2)))
    return True, out


def _open(path: Path) -> pymupdf.Document:
    """A document for ``path``: MuPDF's own reading, or for an image format it
    does not read (WebP) the pixels decoded by OpenCV, as a one-page image
    document."""
    try:
        return pymupdf.open(str(path))
    except Exception:
        import cv2

        im = cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_COLOR)
        if im is None:
            raise
        ok, png = cv2.imencode(".png", im)
        if not ok:
            raise
        return pymupdf.open("png", png.tobytes())


def _squash(s: str) -> str:
    return " ".join(s.split())


def _count(page_text: str, s: str) -> int:
    s = _squash(s)
    return page_text.count(s) if s else 0


def compare(original: Path, saved: Path, bands: list[Band] = (), texts: list[TextCheck] = (),
            cancelled=None, password: str | None = None) -> Report:
    """``password``: the saved copy was written with one (its original had it)."""
    rep = Report()
    try:
        a = _open(original)
    except Exception as e:
        rep.unchecked = f"the original cannot be read for checking ({e})"
        return rep
    try:
        b = _open(saved)
        if b.needs_pass and not b.authenticate(password or ""):
            raise ValueError("it needs a password")
    except Exception as e:
        a.close()
        rep.unchecked = f"the saved copy cannot be read for checking ({e})"
        return rep
    threshold = LOSSY_THRESHOLD if Path(saved).suffix.lower() in LOSSY else THRESHOLD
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
            differs, boxes = changed_boxes(pa, pb, [bd.padded() for bd in bands if bd.page == pno], threshold)
            if differs:
                rep.changed_pages.append(pno)
            rep.outside += [{"page": pno, "rect": r} for r in boxes]
        page_a: dict[int, str] = {}
        page_b: dict[int, str] = {}

        def text_of(doc, cache, pno):
            if pno not in cache:
                cache[pno] = _squash(doc[pno].get_text())
            return cache[pno]

        by_page: dict[tuple[int, str], int] = {}
        for t in texts:
            if _squash(t.old):
                by_page[(t.page, t.old)] = by_page.get((t.page, t.old), 0) + 1
        for (pno, old), n in by_page.items():
            before, after = _count(text_of(a, page_a, pno), old), _count(text_of(b, page_b, pno), old)
            # a new text may contain the old one ("12" -> "120"): those do not count against it
            made = sum(_squash(t.new).count(_squash(old)) for t in texts if t.page == pno)
            if after > max(0, before - n) + made:
                rep.text.append({"page": pno, "text": old, "issue": "old_remains"})
        for t in texts:
            if t.in_lines and "".join(t.new.split()) not in "".join(text_of(b, page_b, t.page).split()):
                rep.text.append({"page": t.page, "text": _squash(t.new), "issue": "new_missing"})
        wanted: dict[tuple[int, str], int] = {}
        for t in texts:
            if _squash(t.new) and not t.in_lines:
                wanted[(t.page, t.new)] = wanted.get((t.page, t.new), 0) + 1
        for (pno, new), n in wanted.items():
            # counted against the original: the page may hold the new text already
            # elsewhere, and an old text that contained it ("120" -> "12") took one away
            lost = sum(_squash(t.old).count(_squash(new)) for t in texts if t.page == pno)
            # vertical text is extracted one character a line: then the blanks do not count
            joined = ["".join(v.split()) for v in (text_of(a, page_a, pno), text_of(b, page_b, pno), new)]
            if (_count(text_of(b, page_b, pno), new) < _count(text_of(a, page_a, pno), new) + n - lost
                    and joined[1].count(joined[2]) < joined[0].count(joined[2]) + n - lost):
                rep.text.append({"page": pno, "text": new, "issue": "new_missing"})
    return rep
