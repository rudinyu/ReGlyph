"""Per-font encoding helpers: bytes <-> codes <-> Unicode, glyph presence, widths.

Supported in Spike A:
* Simple TrueType fonts (1-byte codes, /Widths)
* Type0 fonts with /Identity-H or /Identity-V (2-byte codes, /W, /DW),
  descendant CIDFontType0 (CFF) or CIDFontType2 (TrueType)

Anything else raises ``UnsupportedFont`` so the editor refuses instead of
guessing.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass, field

import pymupdf
from fontTools.cffLib import CFFFontSet
from fontTools.pens.boundsPen import BoundsPen
from fontTools.ttLib import TTFont


class UnsupportedFont(Exception):
    pass


_NUM = re.compile(rb"-?\d+(?:\.\d*)?|-?\.\d+")


def _resolve(doc: pymupdf.Document, xref: int, key: str) -> tuple[str, str]:
    t, v = doc.xref_get_key(xref, key)
    if t == "xref":
        ref = int(v.split()[0])
        return "obj", doc.xref_object(ref, compressed=True)
    return t, v


MAX_W_RANGE = 65536  # CIDs; a damaged range must not allocate millions of entries


def _parse_w_array(text: str) -> dict[int, float]:
    """Parse a CIDFont /W array: c [w1 w2 ...] | c_first c_last w. A damaged
    array yields the entries read before the damage."""
    out: dict[int, float] = {}
    toks = re.findall(r"\[|\]|-?\d+(?:\.\d*)?|-?\.\d+", text)
    i = 0
    # strip the outer brackets
    if toks and toks[0] == "[":
        toks = toks[1:-1]
    try:
        while i < len(toks):
            first = int(float(toks[i]))
            if toks[i + 1] == "[":
                j = i + 2
                c = first
                while toks[j] != "]":
                    out[c] = float(toks[j])
                    c += 1
                    j += 1
                i = j + 1
            else:
                last, w = int(float(toks[i + 1])), float(toks[i + 2])
                if 0 <= last - first <= MAX_W_RANGE:
                    for c in range(first, last + 1):
                        out[c] = w
                i += 3
    except (IndexError, ValueError):
        pass
    return out


def parse_tounicode(data: bytes) -> dict[int, str]:
    out: dict[int, str] = {}

    def u(hexstr: bytes) -> str:
        b = bytes.fromhex(hexstr.decode())
        return b.decode("utf-16-be", errors="replace")

    for block in re.findall(rb"beginbfchar(.*?)endbfchar", data, re.S):
        for src, dst in re.findall(rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]*)>", block):
            out[int(src, 16)] = u(dst)
    for block in re.findall(rb"beginbfrange(.*?)endbfrange", data, re.S):
        for m in re.finditer(rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*(<[0-9A-Fa-f]*>|\[[^\]]*\])", block):
            lo, hi, dst = int(m.group(1), 16), int(m.group(2), 16), m.group(3)
            if dst.startswith(b"["):
                for k, h in enumerate(re.findall(rb"<([0-9A-Fa-f]*)>", dst)):
                    out[lo + k] = u(h)
            else:
                base = bytes.fromhex(dst[1:-1].decode())
                for k in range(hi - lo + 1):
                    b = bytearray(base)
                    b[-1] = (b[-1] + k) & 0xFF  # spec: increment last byte
                    out[lo + k] = bytes(b).decode("utf-16-be", errors="replace")
    return out


@dataclass
class FontCodec:
    xref: int
    resource: str
    base_font: str
    subtype: str
    code_len: int
    to_unicode: dict[int, str]
    widths: dict[int, float]  # glyph-space units (1/1000 em)
    default_width: float
    _glyphs: object = field(default=None, repr=False)  # name -> object with .draw(pen)
    _order: list[str] = field(default_factory=list, repr=False)
    _is_cid_cff: bool = False
    _cmaps: dict[tuple[int, int], dict[int, str]] = field(default_factory=dict, repr=False)
    _cid_to_gid: bytes | None = field(default=None, repr=False)
    program_kind: str = ""  # "ttf" | "otf" | "cff" | "" (no program)

    # ---------------------------------------------------------------- decode

    def codes(self, raw: bytes) -> list[int]:
        n = self.code_len
        return [int.from_bytes(raw[i:i + n], "big") for i in range(0, len(raw) - n + 1, n)]

    def encode(self, codes: list[int]) -> bytes:
        return b"".join(c.to_bytes(self.code_len, "big") for c in codes)

    def width(self, code: int) -> float:
        return self.widths.get(code, self.default_width)

    def code_for(self, ch: str) -> int | None:
        """Return a code that maps to ``ch`` *and* has a non-empty glyph in the
        embedded program (for non-space characters)."""
        candidates = [c for c, u in self.to_unicode.items() if u == ch]
        for c in sorted(candidates):
            if ch.isspace() or self.glyph_has_outline(c):
                return c
        return None

    # ---------------------------------------------------------------- program

    def _glyph_name(self, code: int) -> str | None:
        if self._glyphs is None:
            return None
        order = self._order
        if self.subtype == "Type0":
            if self._is_cid_cff:  # CID-keyed CFF, Identity encoding => code == CID
                name = "cid%05d" % code
                return name if name in self._glyphs else None
            gid = code
            if self._cid_to_gid is not None:
                b = self._cid_to_gid[2 * code:2 * code + 2]
                gid = int.from_bytes(b, "big") if len(b) == 2 else 0
            return order[gid] if 0 < gid < len(order) else None
        # simple TrueType: (3,0) symbolic, then (1,0), then gid == code
        for key in ((3, 0), (1, 0)):
            t = self._cmaps.get(key)
            if t:
                for c in (code, 0xF000 | code):
                    if c in t:
                        return t[c]
        return order[code] if 0 < code < len(order) else None

    def glyph_has_outline(self, code: int) -> bool:
        name = self._glyph_name(code)
        if name is None or name not in self._glyphs:
            return False
        pen = BoundsPen(self._glyphs)
        self._glyphs[name].draw(pen)
        return pen.bounds is not None


def _attach_program(codec: FontCodec, buf: bytes, ext: str) -> None:
    try:
        f = TTFont(io.BytesIO(buf), lazy=False)
        codec._glyphs = f.getGlyphSet()
        codec._order = f.getGlyphOrder()
        codec._is_cid_cff = "CFF " in f and hasattr(f["CFF "].cff.topDictIndex[0], "ROS")
        if "cmap" in f:
            for t in f["cmap"].tables:
                codec._cmaps[(t.platformID, t.platEncID)] = dict(t.cmap)
        codec.program_kind = ext
        return
    except Exception:
        pass
    try:  # bare CFF (FontFile3 /CIDFontType0C or /Type1C)
        cfs = CFFFontSet()
        cfs.decompile(io.BytesIO(buf), None)
        top = cfs[cfs.fontNames[0]]
        codec._glyphs = top.CharStrings
        codec._order = list(top.charset)
        codec._is_cid_cff = hasattr(top, "ROS")
        codec.program_kind = "cff"
    except Exception:
        codec._glyphs = None  # no verification possible -> edits refused


def load_codec(doc: pymupdf.Document, xref: int, resource: str) -> FontCodec:
    subtype = doc.xref_get_key(xref, "Subtype")[1].lstrip("/")
    base = doc.xref_get_key(xref, "BaseFont")[1].lstrip("/")
    tu: dict[int, str] = {}
    t, v = doc.xref_get_key(xref, "ToUnicode")
    if t == "xref":
        tu = parse_tounicode(doc.xref_stream(int(v.split()[0])))

    if subtype == "Type0":
        enc = doc.xref_get_key(xref, "Encoding")[1]
        if enc not in ("/Identity-H", "/Identity-V"):
            raise UnsupportedFont(f"{base}: Type0 encoding {enc}")
        desc = doc.xref_get_key(xref, "DescendantFonts")
        m = re.search(r"(\d+) 0 R", desc[1])
        if not m:
            raise UnsupportedFont(f"{base}: no DescendantFonts")
        dxref = int(m.group(1))
        wt, wv = _resolve(doc, dxref, "W")
        widths = _parse_w_array(wv) if wt in ("array", "obj") else {}
        dw = doc.xref_get_key(dxref, "DW")
        codec = FontCodec(xref, resource, base, subtype, 2, tu, widths,
                          float(dw[1]) if dw[0] in ("int", "float") else 1000.0)
        c2g = doc.xref_get_key(dxref, "CIDToGIDMap")
        if c2g[0] == "xref":
            codec._cid_to_gid = doc.xref_stream(int(c2g[1].split()[0]))
    elif subtype == "TrueType":
        first = int(doc.xref_get_key(xref, "FirstChar")[1] or 0)
        wt, wv = _resolve(doc, xref, "Widths")
        nums = [float(x) for x in _NUM.findall(wv.encode())] if wt in ("array", "obj") else []
        widths = {first + i: w for i, w in enumerate(nums)}
        codec = FontCodec(xref, resource, base, subtype, 1, tu, widths, 0.0)
    else:
        raise UnsupportedFont(f"{base}: subtype {subtype}")

    _name, ext, _type, buf = doc.extract_font(xref)
    if buf:
        _attach_program(codec, buf, ext)
    return codec
