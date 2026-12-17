"""Text the user adds to a page where there was none (ADR 0009).

The texts of a page are drawn last, from a content stream of their own
(``Layer``), and never counted among the page's own text operators: edits name
the text they change by its operator's place, and that place must not depend on
what was added. Whoever reads or changes the page's own content does so with
the layer taken off (``Layer.off``).

A text stands upright as the page is seen, whatever the page's /Rotate. Its
place is the start of its first baseline, in PDF user space.
"""

from __future__ import annotations

import math
from contextlib import contextmanager
from dataclasses import asdict, dataclass

import pymupdf

from ...text.wrap import wrap

# First line of the layer in a working copy; the OCR reads the page without what
# follows it. A saved copy has no mark: there the text is the page's like any other.
MARK = b"%ReGlyph added text\n"
MAX_CHARS = 20_000
LEADING = 1.35  # line spacing, in font sizes
ASCENT, DESCENT = 0.88, 0.24  # what a line takes up, in font sizes


@dataclass(frozen=True)
class AddedText:
    x: float  # user space: start of the first baseline
    y: float
    size: float  # points
    font: str = ""  # PostScript name; "" = chosen for the text
    color: tuple[float, float, float] = (0.0, 0.0, 0.0)  # RGB 0..1
    width: float | None = None  # points: longer lines are broken; None = only at the user's line breaks

    @classmethod
    def of(cls, d) -> AddedText:
        """From a request or a project file. Raises ValueError for what no text can have."""
        if not isinstance(d, dict):
            raise ValueError("the place of an added text is missing")
        try:
            color = tuple(float(v) for v in d.get("color", (0, 0, 0)))
            width = d.get("width")
            out = cls(float(d["x"]), float(d["y"]), float(d["size"]), str(d.get("font") or ""), color,
                      None if width is None else float(width))
        except (KeyError, TypeError) as e:
            raise ValueError("the place of an added text is malformed") from e
        numbers = [out.x, out.y, out.size, *color, *([] if out.width is None else [out.width])]
        if (not all(math.isfinite(v) and abs(v) <= 1e6 for v in numbers) or len(color) != 3
                or not all(0 <= v <= 1 for v in color) or not 1 <= out.size <= 1000
                or out.width is not None and out.width <= 0):
            raise ValueError("the place of an added text is out of range")
        return out

    def plain(self) -> dict:
        return dict(asdict(self), color=list(self.color))


@dataclass
class Drawn:
    status: str  # "ok" | "missing_glyph"
    detail: str = ""
    font: str = ""  # the face used
    missing: tuple[str, ...] = ()
    area: tuple[float, float, float, float] | None = None  # MuPDF page space, unrotated
    lines: int = 0
    data: bytes = b""


def _n(v: float) -> bytes:
    s = f"{v:.5f}".rstrip("0").rstrip(".")
    return (s if s not in ("", "-0") else "0").encode()


def draw(page: pymupdf.Page, fallback, box: AddedText, text: str) -> Drawn:
    """The operators that draw ``text`` at ``box``; embeds its font in the document."""
    from ...fonts.embed import FallbackError

    shown = "".join(c for c in text if c != "\n")
    face, widths, _sub, why = fallback.choose(box.font or "PMingLiU", shown, None)
    if face is None:
        index = fallback.index
        own = index.by_postscript_name(box.font) if index is not None and box.font else None
        lacking = [c for c in dict.fromkeys(shown) if own is None or not index.covers(own, c)]
        return Drawn("missing_glyph", why, missing=tuple(lacking))
    try:
        fb = fallback.prepare(page, face, shown)
    except FallbackError as e:
        return Drawn("missing_glyph", str(e))
    font = fb.resources[page.xref].encode("latin-1")
    lines = []
    for part in text.split("\n"):
        ws = [widths[c] * box.size / 1000 for c in part]
        lines += [(part[i:j], sum(ws[i:j])) for i, j in wrap(part, ws, box.width)]
    a = math.radians(page.rotation)
    cos, sin = round(math.cos(a), 9), round(math.sin(a), 9)
    out = [b"BT /" + font + b" " + _n(box.size) + b" Tf " + b" ".join(_n(c) for c in box.color) + b" rg 0 Tr"]
    for k, (s, _w) in enumerate(lines):
        down = k * LEADING * box.size
        x, y = box.x + sin * down, box.y - cos * down
        codes = b"".join(fb.codes[c].to_bytes(2, "big").hex().encode() for c in s)
        out.append(b" ".join(_n(v) for v in (cos, sin, -sin, cos, x, y)) + b" Tm <" + codes + b"> Tj")
    out.append(b"ET")
    # along the line and down from the first baseline -> user space -> page space
    s1 = max(w for _, w in lines)
    t0, t1 = -ASCENT * box.size, ((len(lines) - 1) * LEADING + DESCENT) * box.size
    pts = [pymupdf.Point(box.x + cos * s + sin * t, box.y + sin * s - cos * t) * page.transformation_matrix
           for s in (0.0, s1) for t in (t0, t1)]
    area = (min(p.x for p in pts), min(p.y for p in pts), max(p.x for p in pts), max(p.y for p in pts))
    return Drawn("ok", font=face.postscript_name, area=area, lines=len(lines), data=b"\n".join(out))


class Layer:
    """The added text of the pages of one open document."""

    def __init__(self, doc: pymupdf.Document):
        self.doc = doc
        self._on: dict[int, tuple[int, int, tuple[str, str]]] = {}  # page -> (first, last stream, /Contents without)

    def pages(self) -> list[int]:
        return sorted(self._on)

    def streams(self, pno: int) -> tuple[int, ...]:
        return self._on[pno][:2] if pno in self._on else ()

    def set(self, pno: int, data: bytes) -> None:
        """Draw ``data`` after the page's own content; nothing when it is empty."""
        self.remove(pno)
        if not data:
            return
        page = self.doc[pno]
        own = page.get_contents()
        push, pop = page._count_q_balance() if own else (0, 0)
        first, last = self.doc.get_new_xref(), self.doc.get_new_xref()
        for x in (first, last):
            self.doc.update_object(x, "<<>>")
        # whatever the page leaves behind (a changed scale, a colour) must not reach the text
        self.doc.update_stream(first, b"q\n" * (push + 1))
        self.doc.update_stream(last, MARK + b"Q\n" * (pop + 1) + b"q\n" + data + b"\nQ\n")
        self._on[pno] = (first, last, self.doc.xref_get_key(page.xref, "Contents"))
        self._attach(pno, own)

    def _attach(self, pno: int, own: list[int]) -> None:
        first, last, _ = self._on[pno]
        self.doc.xref_set_key(self.doc.page_xref(pno), "Contents",
                              "[" + " ".join(f"{x} 0 R" for x in (first, *own, last)) + "]")

    def _detach(self, pno: int) -> None:
        kind, value = self._on[pno][2]
        self.doc.xref_set_key(self.doc.page_xref(pno), "Contents", "null" if kind == "null" else value)

    def remove(self, pno: int) -> None:
        if pno in self._on:
            self._detach(pno)
            del self._on[pno]

    @contextmanager
    def off(self, pno: int):
        """The page as it is without the added text."""
        if pno not in self._on:
            yield
            return
        self._detach(pno)
        try:
            yield
        finally:
            self._attach(pno, self.doc[pno].get_contents())


def strip_marked(doc: pymupdf.Document, pno: int) -> None:
    """Take the added text off a page of a working copy opened for reading."""
    streams = doc[pno].get_contents()
    if len(streams) > 1 and (doc.xref_stream(streams[-1]) or b"").startswith(MARK):
        doc.xref_set_key(doc.page_xref(pno), "Contents", "[" + " ".join(f"{x} 0 R" for x in streams[:-1]) + "]")


def unmark(doc: pymupdf.Document, pages) -> None:
    """Make the added text of a copy to be saved ordinary text of the page."""
    for pno in pages:
        streams = doc[pno].get_contents()
        data = (doc.xref_stream(streams[-1]) or b"") if streams else b""
        if data.startswith(MARK):
            doc.update_stream(streams[-1], data[len(MARK):])
