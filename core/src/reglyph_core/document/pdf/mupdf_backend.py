"""PyMuPDF backend for Spike A: click -> char/font -> change one character -> Save As.

Edits rewrite only the bytes of one string operand in one content stream.
Redaction is deliberately not used (it rewrites the whole page content).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import pymupdf

from ...model import (ContentRef, EditResult, EditStatus, FontRef, Glyph, HitResult,
                      Quad, TextStyle)
from .content_stream import ShowString, encode_string_token, show_strings
from .font_codec import FontCodec, UnsupportedFont, load_codec
from .page_space import to_mupdf

_NUMBER = re.compile(r"[0-9][0-9,.]*[0-9]|[0-9]")


class EditError(Exception):
    pass


@dataclass
class _GlyphSlot:
    show: ShowString
    code_index: int
    code: int
    codec: FontCodec


@dataclass
class _PageIndex:
    stream_xrefs: list[int]
    slots: list[_GlyphSlot]  # one per drawn code, in drawing order
    notes: list[str]


class PdfDocument:
    def __init__(self, path: str | Path):
        self.source_path = Path(path).resolve()
        self.doc = pymupdf.open(str(self.source_path))
        self._codecs: dict[tuple[int, str], FontCodec] = {}
        self._index: dict[int, _PageIndex] = {}
        self.dirty_pages: set[int] = set()

    # ------------------------------------------------------------ info

    @property
    def page_count(self) -> int:
        return self.doc.page_count

    @property
    def is_signed(self) -> bool:
        return self.doc.get_sigflags() > 0

    def page_size(self, page: int) -> tuple[float, float]:
        r = self.doc[page].rect
        return r.width, r.height

    # ------------------------------------------------------------ coordinates

    def _to_mu(self, page: pymupdf.Page, x: float, y: float) -> pymupdf.Point:
        return pymupdf.Point(x, y) * to_mupdf(page)

    def _to_user_quad(self, page: pymupdf.Page, bbox) -> Quad:
        inv = ~to_mupdf(page)
        r = pymupdf.Rect(bbox)
        pts = [r.bl * inv, r.br * inv, r.tr * inv, r.tl * inv]
        return Quad(tuple((round(p.x, 3), round(p.y, 3)) for p in pts))

    # ------------------------------------------------------------ indexing

    def _codec(self, page: pymupdf.Page, resource: str) -> FontCodec:
        fonts = {f[4]: f[0] for f in page.get_fonts(full=True)}
        if resource not in fonts:
            raise UnsupportedFont(f"font resource /{resource} not found")
        key = (fonts[resource], resource)
        if key not in self._codecs:
            self._codecs[key] = load_codec(self.doc, fonts[resource], resource)
        return self._codecs[key]

    def _page_index(self, pno: int) -> _PageIndex:
        if pno in self._index:
            return self._index[pno]
        page = self.doc[pno]
        xrefs = page.get_contents()
        streams = [self.doc.xref_stream(x) or b"" for x in xrefs]
        shows, notes = show_strings(streams)
        slots: list[_GlyphSlot] = []
        for s in shows:
            if s.font_resource is None:
                raise UnsupportedFont("text shown before any Tf")
            codec = self._codec(page, s.font_resource)
            for i, code in enumerate(codec.codes(s.token.value)):
                slots.append(_GlyphSlot(s, i, code, codec))
        idx = _PageIndex(xrefs, slots, notes)
        self._index[pno] = idx
        return idx

    # ------------------------------------------------------------ hit test

    def hit_test(self, pno: int, x: float, y: float) -> HitResult | None:
        """Return the glyph under user-space point (x, y), or None."""
        page = self.doc[pno]
        pt = self._to_mu(page, x, y)
        trace = page.get_texttrace()
        best = None
        flat = 0
        for span in trace:
            for ci, ch in enumerate(span["chars"]):
                r = pymupdf.Rect(ch[3])
                if r.contains(pt):
                    d = abs((r.x0 + r.x1) / 2 - pt.x) + abs((r.y0 + r.y1) / 2 - pt.y)
                    if best is None or d < best[0]:
                        best = (d, span, ci, flat)
                flat += 1
        if best is None:
            return None
        _, span, ci, flat_index = best
        idx = self._page_index(pno)
        total = sum(len(s["chars"]) for s in trace)
        if total != len(idx.slots):
            raise EditError(
                f"texttrace has {total} glyphs but content streams show {len(idx.slots)}; "
                f"text in Form XObjects or Type 3 fonts is not supported ({idx.notes})")
        slot = idx.slots[flat_index]
        u, gid, _origin, bbox = span["chars"][ci]
        ch = chr(u) if u >= 0 else ""
        tu = slot.codec.char_of(slot.code)
        if tu is not None and tu != ch:
            raise EditError(f"glyph mapping mismatch: trace {ch!r} vs content {tu!r}")
        run_text = "".join(chr(c[0]) if c[0] >= 0 else "" for c in span["chars"])
        number_range = None
        for m in _NUMBER.finditer(run_text):
            if m.start() <= ci < m.end():
                number_range = (m.start(), m.end())
        base = slot.codec.base_font
        tag, ps = (base.split("+", 1) if re.match(r"^[A-Z]{6}\+", base) else (None, base))
        font = FontRef("embedded", ps, tag, slot.codec.resource, slot.codec.xref)
        cs = {1: "DeviceGray", 3: "DeviceRGB", 4: "DeviceCMYK"}.get(span["colorspace"], "Unknown")
        style = TextStyle(font, span["size"], (cs, tuple(round(c, 4) for c in span["color"])))
        return HitResult(
            page=pno,
            glyph=Glyph(ch, gid, self._to_user_quad(page, bbox)),
            style=style,
            run_text=run_text,
            index_in_run=ci,
            number_range=number_range,
            content=ContentRef(idx.stream_xrefs[slot.show.stream_index], slot.show.token.start,
                               slot.show.token.end, slot.code_index, slot.show.operator),
        )

    # ------------------------------------------------------------ edit

    def replace_char(self, hit: HitResult, new_char: str, allow_wider: bool = False) -> EditResult:
        """Replace the single glyph at ``hit`` with ``new_char`` using the same font."""
        if len(new_char) != 1:
            raise ValueError("Spike A replaces exactly one character")
        idx = self._page_index(hit.page)
        slot = next((s for s in idx.slots
                     if idx.stream_xrefs[s.show.stream_index] == hit.content.stream_xref
                     and s.show.token.start == hit.content.token_start
                     and s.code_index == hit.content.code_index), None)
        if slot is None:
            raise EditError("stale hit: content changed since hit_test")
        codec = slot.codec
        new_code = codec.code_for(new_char)
        if new_code is None:
            return EditResult(EditStatus.MISSING_GLYPH, hit.glyph.char, new_char,
                              detail=f"{codec.base_font} subset has no glyph for {new_char!r}")
        delta = (codec.width(new_code) - codec.width(slot.code)) / 1000.0 * hit.style.size_pt
        if delta > 1e-6 and not allow_wider:
            return EditResult(EditStatus.OVERFLOW, hit.glyph.char, new_char, delta,
                              "new glyph is wider; layout decision required")
        codes = codec.codes(slot.show.token.value)
        codes[slot.code_index] = new_code
        new_tok = encode_string_token(slot.show.token, codec.encode(codes))
        xref = hit.content.stream_xref
        data = self.doc.xref_stream(xref)
        tok = slot.show.token
        assert data[tok.start:tok.end] is not None
        self.doc.update_stream(xref, data[:tok.start] + new_tok + data[tok.end:])
        self._index.pop(hit.page, None)
        self.dirty_pages.add(hit.page)
        status = EditStatus.OK
        return EditResult(status, hit.glyph.char, new_char, delta,
                          "following glyphs in the same operand shift" if abs(delta) > 1e-6 else "")

    # ------------------------------------------------------------ preview / export

    def render_clip(self, pno: int, rect_user: tuple[float, float, float, float],
                    dpi: int = 144) -> pymupdf.Pixmap:
        page = self.doc[pno]
        x0, y0, x1, y1 = rect_user
        clip = pymupdf.Rect(self._to_mu(page, x0, y1), self._to_mu(page, x1, y0))
        return page.get_pixmap(clip=clip, dpi=dpi)

    def save_as(self, path: str | Path) -> Path:
        out = Path(path).resolve()
        if out == self.source_path:
            raise EditError("refusing to overwrite the original file; use Save As")
        # Full rewrite with garbage collection; fonts are NOT re-subset so the
        # original subsets stay byte-identical (plan section 4, step 7).
        self.doc.save(str(out), garbage=3, deflate=True)
        return out

    def close(self) -> None:
        self.doc.close()
