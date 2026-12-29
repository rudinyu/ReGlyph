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
from .page_space import to_mupdf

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
    formula: str = ""  # "simple" | "math" | "chem": the text is the source of a formula (plugins.formula)
    hide: int | None = None  # the image object of a picture the text takes the place of

    @classmethod
    def of(cls, d) -> AddedText:
        """From a request or a project file. Raises ValueError for what no text can have."""
        if not isinstance(d, dict):
            raise ValueError("the place of an added text is missing")
        try:
            color = tuple(float(v) for v in d.get("color", (0, 0, 0)))
            width = d.get("width")
            out = cls(float(d["x"]), float(d["y"]), float(d["size"]), str(d.get("font") or ""), color,
                      None if width is None else float(width), str(d.get("formula") or ""),
                      None if d.get("hide") is None else int(d["hide"]))
        except (KeyError, TypeError, OverflowError) as e:
            raise ValueError("the place of an added text is malformed") from e
        numbers = [out.x, out.y, out.size, *color, *([] if out.width is None else [out.width])]
        if (not all(math.isfinite(v) and abs(v) <= 1e6 for v in numbers) or len(color) != 3
                or not all(0 <= v <= 1 for v in color) or not 1 <= out.size <= 1000
                or out.width is not None and out.width <= 0 or out.formula not in ("", "simple", "math", "chem")
                or out.hide is not None and out.hide < 1):
            raise ValueError("the place of an added text is out of range")
        return out

    def plain(self) -> dict:
        return dict(asdict(self), color=list(self.color))


@dataclass
class Drawn:
    status: str  # "ok" | "missing_glyph" | "formula" (it cannot be read) | "no_plugin"
    detail: str = ""
    font: str = ""  # the face used
    missing: tuple[str, ...] = ()
    area: tuple[float, float, float, float] | None = None  # MuPDF page space, unrotated
    lines: int = 0
    data: bytes = b""
    latex: str = ""  # of a formula
    plain: str | None = None  # what can be found in the file; None: nothing


def _n(v: float) -> bytes:
    s = f"{v:.5f}".rstrip("0").rstrip(".")
    return (s if s not in ("", "-0") else "0").encode()


def _area(page: pymupdf.Page, box: AddedText, cos: float, sin: float, length: float, up: float, down: float):
    """The box of what stands from the first baseline's start, in page space."""
    pts = [pymupdf.Point(box.x + cos * s + sin * t, box.y + sin * s - cos * t) * to_mupdf(page)
           for s in (0.0, length) for t in (-up, down)]
    return min(p.x for p in pts), min(p.y for p in pts), max(p.x for p in pts), max(p.y for p in pts)


def formula_lines(source: str) -> list[str]:
    """One formula to a line, except that a matrix or a table may go over several."""
    if r"\begin" in source:
        return [source.replace("\n", " ")]
    return [s for s in source.split("\n") if s.strip()] or [source]


def _draw_formula(page: pymupdf.Page, fallback, box: AddedText, text: str, plugin) -> Drawn:
    """Outlines, and the formula as plain text that shows nothing, to be found and copied."""
    from ...fonts.embed import FallbackError
    from ...plugins import FormulaError

    if plugin is None:
        return Drawn("no_plugin", "the formula plugin is not installed, or is turned off")
    try:
        made = [plugin.draw(s, box.formula) for s in formula_lines(text)]
    except FormulaError as e:
        return Drawn("formula", str(e))
    a = math.radians(page.rotation)
    cos, sin = round(math.cos(a), 9), round(math.sin(a), 9)
    ops = {"m": b"m", "l": b"l", "c": b"c", "h": b"h"}
    out = [b" ".join(_n(c) for c in box.color) + b" rg"]
    down, plain = 0.0, []
    for k, d in enumerate(made):
        if k:
            down += (made[k - 1].descent + 0.35 + max(d.ascent, 0.7)) * box.size
        x, y = box.x + sin * down, box.y - cos * down
        z = box.size
        out.append(b"q " + b" ".join(_n(v) for v in (cos * z, sin * z, -sin * z, cos * z, x, y)) + b" cm")
        for path in d.paths:
            out.append(b" ".join(b" ".join([*(_n(v) for v in c), ops[op]]) for op, c in path) + b" f")
        out.append(b"Q")
        face, widths, _sub, _why = fallback.choose("LiberationSerif", d.text, None) if d.text else (None, {}, False, "")
        if face is not None:
            try:
                fb = fallback.prepare(page, face, d.text)
            except FallbackError:
                continue
            length = sum(widths[c] for c in d.text) / 1000 * z
            codes = b"".join(fb.codes[c].to_bytes(2, "big").hex().encode() for c in d.text)
            out.append(b"BT 3 Tr /" + fb.resources[page.xref].encode("latin-1") + b" " + _n(z) + b" Tf "
                       + _n(100 * d.width * z / length if length else 100) + b" Tz "
                       + b" ".join(_n(v) for v in (cos, sin, -sin, cos, x, y)) + b" Tm <" + codes + b"> Tj 100 Tz 0 Tr ET")
            plain.append(d.text)
    area = _area(page, box, cos, sin, max(d.width for d in made) * box.size, made[0].ascent * box.size,
                 down + made[-1].descent * box.size)
    return Drawn("ok", font="STIX Two Math", area=area, lines=len(made), data=b"\n".join(out),
                 latex="\n".join(plugin.latex(s, box.formula) for s in formula_lines(text)),
                 plain="\n".join(plain) if len(plain) == len(made) else None)


def formula_image(plugin, box: AddedText, text: str, height_px: int = 220) -> bytes:
    """The formula alone, on white (PNG), for looking at it closely wherever it stands."""
    made = [plugin.draw(s, box.formula) for s in formula_lines(text)]
    gap, pad = 0.35, 0.2
    w = max(d.width for d in made) + 2 * pad
    h = sum(d.ascent + d.descent for d in made) + gap * (len(made) - 1) + 2 * pad
    doc = pymupdf.open()
    try:
        page = doc.new_page(width=max(w, 0.1) * 20, height=max(h, 0.1) * 20)
        y, out = h - pad, [b" ".join(_n(c) for c in box.color) + b" rg 20 0 0 20 0 0 cm"]
        for d in made:
            y -= d.ascent
            out.append(b"q 1 0 0 1 " + _n(pad) + b" " + _n(y) + b" cm")
            for path in d.paths:
                out.append(b" ".join(b" ".join([*(_n(v) for v in c), op.encode()]) for op, c in path) + b" f")
            out.append(b"Q")
            y -= d.descent + gap
        x = doc.get_new_xref()
        doc.update_object(x, "<<>>")
        doc.update_stream(x, b"\n".join(out))
        doc.xref_set_key(page.xref, "Contents", f"{x} 0 R")
        # sharp on a dense screen, but never huge: 60 px to a letter, 2400 px in all
        zoom = min(3.0, height_px * 2 / (h * 20), 2400 / (w * 20))
        return doc[0].get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False).tobytes("png")
    finally:
        doc.close()


def draw(page: pymupdf.Page, fallback, box: AddedText, text: str, formula_plugin=None) -> Drawn:
    """The operators that draw ``text`` at ``box``; embeds its font in the document."""
    from ...fonts.embed import FallbackError

    if box.formula:
        return _draw_formula(page, fallback, box, text, formula_plugin)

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
    area = _area(page, box, cos, sin, max(w for _, w in lines), ASCENT * box.size,
                 ((len(lines) - 1) * LEADING + DESCENT) * box.size)
    return Drawn("ok", font=face.postscript_name, area=area, lines=len(lines), data=b"\n".join(out), plain=text)


def put_xobject(doc: pymupdf.Document, pno: int, name: str, xref: int, keep_key) -> None:
    """Name image ``xref`` in the page's resources as ``name``; ``keep_key`` remembers the
    key it sets, so that the page can be put back."""
    page = doc.page_xref(pno)
    kind, value = doc.xref_get_key(page, "Resources")
    holder, prefix = (int(value.split()[0]), "") if kind == "xref" else (page, "Resources/")
    kind, value = doc.xref_get_key(holder, prefix + "XObject")
    if kind == "xref":
        holder, prefix = int(value.split()[0]), ""
    else:
        prefix += "XObject/"
    keep_key(holder, prefix + name)
    doc.xref_set_key(holder, prefix + name, f"{xref} 0 R")


def picture_name(doc: pymupdf.Document, pno: int, xref: int) -> tuple[int, str] | None:
    """Where the page names image ``xref``: (object that holds the name, key), if it can be told."""
    page = doc.page_xref(pno)
    kind, value = doc.xref_get_key(page, "Resources")
    holder, prefix = (int(value.split()[0]), "") if kind == "xref" else (page, "Resources/")
    kind, value = doc.xref_get_key(holder, prefix + "XObject")
    if kind == "xref":
        holder, prefix = int(value.split()[0]), ""
    elif kind == "dict":
        prefix += "XObject/"
    else:
        return None
    names = [i[7] for i in doc[pno].get_images(full=True) if i[0] == xref and not i[9]]
    for name in names:
        kind, value = doc.xref_get_key(holder, prefix + name)
        if kind == "xref" and int(value.split()[0]) == xref:
            return holder, prefix + name
    return None


def hide_picture(doc: pymupdf.Document, pno: int, xref: int, keep_key) -> tuple | None:
    """Make a picture of the page draw nothing; its box (page space), or None when it
    is not there. ``keep_key`` remembers the name, so that the page can be put back."""
    at = picture_name(doc, pno, xref)
    box = next((i["bbox"] for i in doc[pno].get_image_info(xrefs=True) if i["xref"] == xref), None)
    if at is None or box is None:
        return None
    keep_key(*at)
    nothing = doc.get_new_xref()
    doc.update_object(nothing, "<< /Type /XObject /Subtype /Form /BBox [0 0 1 1] >>")
    doc.update_stream(nothing, b" ")
    doc.xref_set_key(at[0], at[1], f"{nothing} 0 R")
    return tuple(box)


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
