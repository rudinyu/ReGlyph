"""Per-font encoding helpers: bytes <-> codes <-> Unicode, glyph presence, widths.

Supported in Spike A:
* Simple TrueType fonts (1-byte codes, /Widths). Without a /ToUnicode map
  (common in PDFs exported from Word), the characters come from /Encoding
  (WinAnsi, MacRoman, Standard, /Differences) and, for non-symbolic fonts,
  glyphs are found through the font's (3,1) Unicode cmap (PDF 32000 9.6.6.4).
* Type0 fonts with /Identity-H or /Identity-V (2-byte codes, /W, /DW),
  descendant CIDFontType0 (CFF) or CIDFontType2 (TrueType)

Also supported:
* Type1 fonts with an embedded CFF program (FontFile3 /Type1C or /OpenType)
* the twelve Latin standard fonts (Times, Helvetica, Courier) when they are not
  embedded: glyphs and advances come from the substitutes MuPDF draws them with

Anything else raises ``UnsupportedFont`` so the editor refuses instead of
guessing.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass, field

import pymupdf
from fontTools.agl import toUnicode
from fontTools.cffLib import CFFFontSet
from fontTools.encodings.StandardEncoding import StandardEncoding
from fontTools.pens.boundsPen import BoundsPen
from fontTools.ttLib import TTFont

from ...fonts.shape import outline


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
    _enc_unicode: dict[int, str] = field(default_factory=dict, repr=False)  # simple fonts: code -> char by /Encoding
    _symbolic: bool = False
    _hmtx: dict | None = field(default=None, repr=False)
    _upem: int = 1000
    _names: dict[int, str] = field(default_factory=dict, repr=False)  # Type1: code -> glyph name
    _matrix: float = 0.001  # bare CFF: glyph units -> em
    first_char: int = 0  # simple fonts: /FirstChar, /LastChar
    last_char: int = -1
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
        if self.subtype == "Type1":
            name = self._names.get(code)
            return name if name in self._glyphs else None
        if self.subtype == "Type0":
            if self._is_cid_cff:  # CID-keyed CFF, Identity encoding => code == CID
                name = "cid%05d" % code
                return name if name in self._glyphs else None
            gid = code
            if self._cid_to_gid is not None:
                b = self._cid_to_gid[2 * code:2 * code + 2]
                gid = int.from_bytes(b, "big") if len(b) == 2 else 0
            return order[gid] if 0 < gid < len(order) else None
        # simple TrueType, non-symbolic with an encoding: code -> character -> (3,1)
        u = self._enc_unicode.get(code)
        t31 = self._cmaps.get((3, 1))
        if u and t31 and not self._symbolic and ord(u) in t31:
            return t31[ord(u)]
        # symbolic: (3,0), then (1,0), then gid == code
        for key in ((3, 0), (1, 0)):
            t = self._cmaps.get(key)
            if t:
                for c in (code, 0xF000 | code):
                    if c in t:
                        return t[c]
        return order[code] if 0 < code < len(order) else None

    def program_width(self, code: int) -> float | None:
        """The glyph's advance in the embedded program (1/1000 em), or None."""
        name = self._glyph_name(code)
        if name is None:
            return None
        if not self._hmtx and self.subtype == "Type1":  # bare CFF: the charstring holds the advance
            glyph = self._glyphs[name]
            glyph.draw(BoundsPen(self._glyphs))
            return glyph.width * self._matrix * 1000.0
        if not self._hmtx or name not in self._hmtx:
            return None
        return self._hmtx[name][0] * 1000.0 / self._upem

    def width_is_missing(self, code: int) -> bool:
        """The PDF declares no real width for a glyph the program has: Word and
        others write /Widths 0 (or leave /W without the CID) for characters the
        document did not use. Drawing one would overlap or gap the next glyph."""
        pw = self.program_width(code)
        if not pw or pw <= 0:
            return False
        if self.code_len == 1:
            return self.first_char <= code <= self.last_char and self.widths.get(code, 0.0) == 0.0
        return code not in self.widths and abs(self.default_width - pw) > 0.05 * pw

    def outline(self, code: int) -> list[list[tuple[float, float]]] | None:
        """The glyph's contours in the program, in 1/1000 em."""
        name = self._glyph_name(code)
        if name is None or name not in self._glyphs:
            return None
        scale = 1000.0 / self._upem if self._hmtx else self._matrix * 1000.0
        try:
            return outline(self._glyphs, name, scale)
        except Exception:  # noqa: BLE001  damaged charstrings raise several types
            return None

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
        if "hmtx" in f and "head" in f:
            codec._hmtx = f["hmtx"].metrics
            codec._upem = f["head"].unitsPerEm or 1000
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
        matrix = getattr(top, "FontMatrix", None)
        codec._matrix = matrix[0] if matrix else 0.001
        enc = getattr(top, "Encoding", None)
        if codec.subtype == "Type1" and enc is not None:  # the program's built-in encoding
            names = StandardEncoding if isinstance(enc, str) else enc
            codec._names = {c: n for c, n in enumerate(names) if n != ".notdef"}
        codec.program_kind = "cff"
    except Exception:
        codec._glyphs = None  # no verification possible -> edits refused


_BASE_ENCODINGS = {"WinAnsiEncoding": "cp1252", "MacRomanEncoding": "mac_roman"}


def _encoding_entry(doc: pymupdf.Document, xref: int) -> tuple[str | None, dict[int, str]]:
    """A simple font's /Encoding (a name, or a dictionary with /BaseEncoding and
    /Differences): the base encoding's name and code -> glyph name differences."""
    t, v = doc.xref_get_key(xref, "Encoding")
    base, diffs = None, ""
    if t == "name":
        base = v.lstrip("/")
    elif t in ("dict", "xref"):
        ex = int(v.split()[0]) if t == "xref" else None
        bt, bv = doc.xref_get_key(ex, "BaseEncoding") if ex else (None, None)
        if t == "dict":
            m = re.search(r"/BaseEncoding\s*/(\w+)", v)
            base = m.group(1) if m else None
            m = re.search(r"/Differences\s*\[(.*?)\]", v, re.S)
            diffs = m.group(1) if m else ""
        else:
            base = bv.lstrip("/") if bt == "name" else None
            dt, dv = doc.xref_get_key(ex, "Differences")
            diffs = dv.strip("[]") if dt == "array" else ""
    names: dict[int, str] = {}
    code = 0
    for tok in re.findall(r"/[^\s/\[\]]+|\d+", diffs):
        if tok.isdigit():
            code = int(tok)
            continue
        names[code] = tok[1:]
        code += 1
    return base, names


def _base_chars(base: str | None) -> dict[int, str]:
    """Code -> character of a named base encoding; empty for an unknown one."""
    out: dict[int, str] = {}
    if base == "StandardEncoding":
        for code, name in enumerate(StandardEncoding):
            u = "" if name == ".notdef" else toUnicode(name)
            if len(u) == 1:
                out[code] = u
    elif base in _BASE_ENCODINGS:
        for code in range(32, 256):
            try:
                ch = bytes([code]).decode(_BASE_ENCODINGS[base])
            except UnicodeDecodeError:
                continue
            if ch.isprintable():
                out[code] = ch
    return out


def _simple_encoding(doc: pymupdf.Document, xref: int) -> dict[int, str]:
    """Code -> character for a simple font from its /Encoding. Empty when there is none."""
    base, diffs = _encoding_entry(doc, xref)
    out = _base_chars(base)
    for code, name in diffs.items():
        u = toUnicode(name)
        if len(u) == 1:
            out[code] = u
    return out


_STANDARD_FONTS = frozenset({
    "Times-Roman", "Times-Bold", "Times-Italic", "Times-BoldItalic",
    "Helvetica", "Helvetica-Bold", "Helvetica-Oblique", "Helvetica-BoldOblique",
    "Courier", "Courier-Bold", "Courier-Oblique", "Courier-BoldOblique",
})


def _simple_widths(doc: pymupdf.Document, xref: int) -> tuple[int, dict[int, float]]:
    t, v = doc.xref_get_key(xref, "FirstChar")
    first = int(v) if t == "int" else 0
    wt, wv = _resolve(doc, xref, "Widths")
    nums = [float(x) for x in _NUM.findall(wv.encode())] if wt in ("array", "obj") else []
    return first, {first + i: w for i, w in enumerate(nums)}


def _load_type1(doc: pymupdf.Document, xref: int, resource: str, base: str, tu: dict[int, str]) -> FontCodec:
    first, widths = _simple_widths(doc, xref)
    codec = FontCodec(xref, resource, base, "Type1", 1, {}, widths, 0.0)
    codec.first_char = first
    codec.last_char = first + len(widths) - 1
    _name, ext, _type, buf = doc.extract_font(xref)
    if buf:
        _attach_program(codec, buf, ext)
        if codec._glyphs is None:
            raise UnsupportedFont(f"{base}: this kind of embedded Type 1 program is not supported")
    elif base in _STANDARD_FONTS:
        _attach_program(codec, pymupdf.Font(base).buffer, "cff")
        codec.program_kind = ""  # nothing is embedded in the document
        codec._names = {c: n for c, n in enumerate(StandardEncoding) if n != ".notdef"}
    else:
        raise UnsupportedFont(f"{base}: Type 1 font that is not embedded")

    # code -> glyph name: the program's encoding, overridden by /Encoding
    encoding, diffs = _encoding_entry(doc, xref)
    by_char: dict[str, str] = {}
    for name in codec._order:
        u = toUnicode(name)
        if len(u) == 1:
            by_char.setdefault(u, name)
    for code, ch in _base_chars(encoding).items():
        if ch == "\u00a0":  # WinAnsi/MacRoman draw the no-break space as a space
            ch = " "
        if ch == "\u00ad":
            ch = "-"
        codec._names[code] = by_char.get(ch, ".notdef")
    codec._names.update(diffs)
    enc: dict[int, str] = {}
    for code, name in codec._names.items():
        u = toUnicode(name)
        if len(u) == 1 and name in codec._glyphs:
            enc[code] = u
    codec.to_unicode = {**enc, **tu}
    if not widths:  # standard fonts may omit /Widths
        codec.widths = {c: w for c in codec.to_unicode if (w := codec.program_width(c)) is not None}
    return codec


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
    elif subtype == "Type1":
        return _load_type1(doc, xref, resource, base, tu)
    elif subtype == "TrueType":
        first, widths = _simple_widths(doc, xref)
        enc = _simple_encoding(doc, xref)
        codec = FontCodec(xref, resource, base, subtype, 1, {**enc, **tu}, widths, 0.0)
        codec._enc_unicode = enc
        codec.first_char = first
        codec.last_char = first + len(widths) - 1
        fd = doc.xref_get_key(xref, "FontDescriptor")
        if fd[0] == "xref":
            flags = doc.xref_get_key(int(fd[1].split()[0]), "Flags")
            # Symbolic (bit 3) without Nonsymbolic (bit 6): codes index the font directly
            codec._symbolic = flags[0] == "int" and bool(int(flags[1]) & 4) and not int(flags[1]) & 32
    else:
        raise UnsupportedFont(f"{base}: subtype {subtype}")

    _name, ext, _type, buf = doc.extract_font(xref)
    if buf:
        _attach_program(codec, buf, ext)
    return codec
