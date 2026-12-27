"""An invisible text layer for a PDF page made from a picture: what OCR read, placed
over the letters, so the PDF can be searched, selected and copied while the page
still shows only the picture.

The text is written in render mode 3 (invisible) with a tiny font whose every glyph
is empty: each character gets its own code (CID), and the font's ToUnicode table
maps the code back to the character. No font program with real letter shapes is
embedded, so the layer costs a few kilobytes and no font subsetting, which is slow
on old computers, and it covers every script OCR reads (Traditional and Simplified
Chinese stay exactly as read). The same idea as Tesseract's GlyphLessFont.

A line's quads are in the page's MuPDF coordinates (pt, origin top-left, y down), as
PyMuPDF gives them: [top-left, top-right, bottom-right, bottom-left]. The content
stream itself is written in the PDF's own space (origin bottom-left).
"""

from __future__ import annotations

import io
import math
from dataclasses import dataclass
from functools import lru_cache

import pymupdf

ADVANCE = 500  # every glyph's width, per 1000 units of the font size
ASCENT, DESCENT = 800, -200  # a selection box as tall as the line, with the baseline above its bottom
FONT_KEY = "FRgOcr"


@dataclass(frozen=True)
class Line:
    text: str
    quad: list[list[float]]
    char_quads: list[list[list[float]]]  # one per character of ``text`` when the reader gave them


def column(text: str, quad: list, char_quads: list) -> Line:
    """A column of vertical text as a line that runs down the page: found, selected
    and copied from top to bottom."""
    def turned(q):
        return [q[1], q[2], q[3], q[0]]

    return Line(text, turned(quad), [turned(q) for q in char_quads])


@lru_cache(maxsize=1)
def glyphless_font() -> bytes:
    """A TrueType font with one empty glyph, used for every code."""
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.ttGlyphPen import TTGlyphPen

    fb = FontBuilder(1000, isTTF=True)
    fb.setupGlyphOrder([".notdef", "empty"])
    fb.setupCharacterMap({})
    empty = TTGlyphPen(None).glyph()
    fb.setupGlyf({".notdef": empty, "empty": TTGlyphPen(None).glyph()})
    fb.setupHorizontalMetrics({".notdef": (ADVANCE, 0), "empty": (ADVANCE, 0)})
    fb.setupHorizontalHeader(ascent=ASCENT, descent=DESCENT)
    fb.setupNameTable({"familyName": "ReGlyphInvisible", "styleName": "Regular"})
    fb.setupOS2(sTypoAscender=ASCENT, sTypoDescender=DESCENT, usWinAscent=ASCENT, usWinDescent=-DESCENT)
    fb.setupPost()
    buf = io.BytesIO()
    fb.save(buf)
    return buf.getvalue()


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1])


def _runs(line: Line) -> list[tuple[str, tuple[float, float], tuple[float, float], float]]:
    """(text, baseline start, baseline end, height) for each word of the line.

    Words are cut where the text has spaces; the boundary between two characters is
    half-way between their centres, so the words share the line's whole length. Lines
    without usable character places (or without spaces) are one run over the line."""
    tl, _tr, br, bl = line.quad
    height = math.dist(tl, bl)
    start, end = tuple(bl), tuple(br)
    text = line.text.strip()
    if not text or height <= 0 or math.dist(start, end) <= 0:
        return []
    if " " not in text or len(line.char_quads) != len(line.text):
        return [(text, start, end, height)]
    dx, dy = _sub(end, start)
    length2 = dx * dx + dy * dy

    def along(q) -> float:  # 0..1 position of a character's centre along the baseline
        cx, cy = sum(p[0] for p in q) / 4, sum(p[1] for p in q) / 4
        return min(1.0, max(0.0, ((cx - start[0]) * dx + (cy - start[1]) * dy) / length2))

    t = [along(q) for q in line.char_quads]
    cuts = [0.0] + [(t[i] + t[i + 1]) / 2 for i in range(len(t) - 1)] + [1.0]
    runs, i, n = [], 0, len(line.text)
    while i < n:
        if line.text[i].isspace():
            i += 1
            continue
        j = i
        while j < n and not line.text[j].isspace():
            j += 1
        a, b = cuts[i], cuts[j]
        if b > a:
            runs.append((line.text[i:j], (start[0] + a * dx, start[1] + a * dy),
                         (start[0] + b * dx, start[1] + b * dy), height))
        i = j
    if runs:  # copied text keeps its spaces: each word but the last carries one
        runs = [(w + " ", s, e, h) for w, s, e, h in runs[:-1]] + [runs[-1]]
    return runs


def content(lines: list[Line]) -> tuple[bytes, dict[str, int]]:
    """The content stream for ``lines`` and the code given to each character."""
    cids: dict[str, int] = {}
    ops = ["BT", "3 Tr"]
    for line in lines:
        for word, s, e, h in _runs(line):
            letters = word.rstrip(" ")
            size = h * 1000 / (ASCENT - DESCENT)
            natural = len(letters) * ADVANCE / 1000 * size
            if natural <= 0:
                continue
            scale = 100 * math.dist(s, e) / natural
            ang = math.atan2(e[1] - s[1], e[0] - s[0])
            c, sn = math.cos(ang), math.sin(ang)
            # the baseline sits above the box's bottom by the font's descent
            lift = -DESCENT / 1000 * size
            ox, oy = s[0] - sn * lift, s[1] + c * lift
            codes = "".join(f"{cids.setdefault(ch, len(cids) + 1):04X}" for ch in word)
            ops.append(f"/{FONT_KEY} {size:.3f} Tf {scale:.3f} Tz "
                       f"{c:.5f} {sn:.5f} {-sn:.5f} {c:.5f} {ox:.3f} {oy:.3f} Tm <{codes}> Tj")
    ops.append("ET")
    return ("\n".join(ops) + "\n").encode("ascii"), cids


def _to_unicode(chars: dict[int, str]) -> bytes:
    """The ToUnicode table for ``chars`` (code -> character)."""
    entries = sorted((cid, ch.encode("utf-16-be").hex().upper()) for cid, ch in chars.items())
    body = []
    for k in range(0, len(entries), 100):  # at most 100 entries per block
        chunk = entries[k:k + 100]
        body.append(f"{len(chunk)} beginbfchar")
        body += [f"<{cid:04X}> <{u}>" for cid, u in chunk]
        body.append("endbfchar")
    return ("/CIDInit /ProcSet findresource begin\n12 dict begin\nbegincmap\n"
            "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def\n"
            "/CMapName /Adobe-Identity-UCS def\n/CMapType 2 def\n"
            "1 begincodespacerange\n<0000> <FFFF>\nendcodespacerange\n"
            + "\n".join(body) + "\nendcmap\nCMapName currentdict /CMap defineresource pop\nend\nend\n").encode("ascii")


def _stream(doc: pymupdf.Document, data: bytes, dictionary: str = "<<>>") -> int:
    xref = doc.get_new_xref()
    doc.update_object(xref, dictionary)
    doc.update_stream(xref, data, compress=True)
    return xref


def _write_font(doc: pymupdf.Document, chars: dict[int, str], widths: dict[int, int] | None = None,
                xrefs: dict[str, int] | None = None) -> dict[str, int]:
    """The empty font as a font of ``doc`` whose codes stand for ``chars``, as wide as ``widths``
    says (else ``ADVANCE``). Returns its objects; given as ``xrefs`` they are written anew."""
    if xrefs is None:
        xrefs = {"file": _stream(doc, glyphless_font()),
                 **{k: _stream(doc, b" ") for k in ("gids", "unicode")},
                 **{k: doc.get_new_xref() for k in ("descriptor", "cid", "font")}}
    x = xrefs
    doc.update_stream(x["gids"], b"\x00\x01" * (max(chars) + 1), compress=True)
    doc.update_stream(x["unicode"], _to_unicode(chars), compress=True)
    doc.update_object(x["descriptor"], f"<< /Type /FontDescriptor /FontName /ReGlyphInvisible /Flags 4 "
                                       f"/FontBBox [0 {DESCENT} {ADVANCE} {ASCENT}] /ItalicAngle 0 /Ascent {ASCENT} "
                                       f"/Descent {DESCENT} /CapHeight {ASCENT} /StemV 80 /FontFile2 {x['file']} 0 R >>")
    wide = f"/W [{' '.join(f'{c} [{w}]' for c, w in sorted(widths.items()))}] " if widths else ""
    doc.update_object(x["cid"], f"<< /Type /Font /Subtype /CIDFontType2 /BaseFont /ReGlyphInvisible "
                                f"/CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> "
                                f"/FontDescriptor {x['descriptor']} 0 R /DW {ADVANCE} {wide}"
                                f"/CIDToGIDMap {x['gids']} 0 R >>")
    doc.update_object(x["font"], f"<< /Type /Font /Subtype /Type0 /BaseFont /ReGlyphInvisible /Encoding /Identity-H "
                                 f"/DescendantFonts [{x['cid']} 0 R] /ToUnicode {x['unicode']} 0 R >>")
    return x


class LayerFont:
    """The empty font for new text in the invisible layer of an open document, whoever wrote
    that layer: a character has a code for each width it is needed in, so that the text takes
    the room it is given. Grows as edits need more."""

    def __init__(self, doc: pymupdf.Document):
        self.doc = doc
        self.codes: dict[tuple[str, int], int] = {}
        self.xrefs: dict[str, int] | None = None
        self.resources: dict[int, str] = {}  # page xref -> resource name

    def prepare(self, page: pymupdf.Page, widths: dict[str, int]) -> tuple[str, dict[str, int]]:
        """(resource name on ``page``, the code of each character) for characters of these
        widths (1/1000 of the font size)."""
        from ..fonts.embed import add_font_resource

        need = [k for k in widths.items() if k not in self.codes]
        if need:
            for k in need:
                self.codes[k] = len(self.codes) + 1
            known = self.xrefs is not None
            self.xrefs = _write_font(self.doc, {c: ch for (ch, _w), c in self.codes.items()},
                                     {c: w for (_ch, w), c in self.codes.items()}, self.xrefs)
            if known:
                pymupdf.TOOLS.store_shrink(100)  # MuPDF keeps the font as it first read it
        if page.xref not in self.resources:
            self.resources[page.xref] = add_font_resource(self.doc, page, self.xrefs["font"])
        return self.resources[page.xref], {ch: self.codes[ch, w] for ch, w in widths.items()}


def add_text_layer(doc: pymupdf.Document, page: pymupdf.Page, lines: list[Line]) -> int:
    """Add ``lines`` to ``page`` (unrotated, its box starting at 0, 0) as invisible text.
    Returns the number of lines written."""
    h = page.rect.height  # MuPDF's y grows down, the content stream's grows up
    lines = [Line(ln.text, [[x, h - y] for x, y in ln.quad], [[[x, h - y] for x, y in q] for q in ln.char_quads])
             for ln in lines]
    data, cids = content(lines)
    if not cids:
        return 0
    font = _write_font(doc, {cid: ch for ch, cid in cids.items()})["font"]
    page.wrap_contents()  # the picture's drawing keeps its own graphics state
    layer = _stream(doc, data)
    kind, value = doc.xref_get_key(page.xref, "Contents")
    refs = value.strip("[]").split(" 0 R") if kind == "array" else [value.replace(" 0 R", "")]
    refs = [r.strip() for r in refs if r.strip()]
    doc.xref_set_key(page.xref, "Contents", "[" + " ".join(f"{r} 0 R" for r in refs + [str(layer)]) + "]")
    # follow the resources (and their font list) where they are objects of their own
    kind, value = doc.xref_get_key(page.xref, "Resources")
    holder, path = (int(value.split()[0]), "Font") if kind == "xref" else (page.xref, "Resources/Font")
    kind, value = doc.xref_get_key(holder, path)
    holder, path = (int(value.split()[0]), FONT_KEY) if kind == "xref" else (holder, f"{path}/{FONT_KEY}")
    doc.xref_set_key(holder, path, f"{font} 0 R")
    return sum(1 for ln in lines if _runs(ln))
