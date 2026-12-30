"""Per-font encoding helpers: bytes <-> codes <-> Unicode, glyph presence, widths.

Supported in Spike A:
* Simple TrueType fonts (1-byte codes, /Widths). Without a /ToUnicode map
  (common in PDFs exported from Word), the characters come from /Encoding
  (WinAnsi, MacRoman, Standard, /Differences) and, for non-symbolic fonts,
  glyphs are found through the font's (3,1) Unicode cmap (PDF 32000 9.6.6.4).
* Type0 fonts with /Identity-H or /Identity-V (2-byte codes, /W, /DW),
  descendant CIDFontType0 (CFF) or CIDFontType2 (TrueType)
* Type0 fonts with any other CMap MuPDF knows: the predefined CJK CMaps
  (UniCNS-UTF16-H, 90ms-RKSJ-H, ETen-B5-H, GBK-EUC-H, ...) and CMaps embedded
  as a stream. MuPDF's own CMap splits the codes and maps them to CIDs, so the
  page model reads them exactly as the renderer draws them; the font program
  may be embedded or not (``china-t`` and friends name a CID font the viewer
  supplies)

Also supported:
* Type1 fonts with an embedded CFF program (FontFile3 /Type1C or /OpenType)
* the twelve Latin standard fonts (Times, Helvetica, Courier) when they are not
  embedded: glyphs and advances come from the substitutes MuPDF draws them with

* Type3 fonts (Chrome and Skia write fonts they cannot embed this way, one
  font per range of glyphs): codes and characters from /Encoding /Differences
  and /ToUnicode, advances from /Widths through /FontMatrix, and a glyph
  exists when its /CharProcs procedure draws a path. The procedures are read
  as outlines (moveto, lineto, curves, rectangles, under cm), so the original's
  look can size a fallback font; a glyph drawn only as an image counts as no
  glyph, so new text needing it takes a fallback font. The font is named by
  its descriptor's /FontName, so the installed font of that name can fill in.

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
from ...fonts.substitute import readable_name
from ...text.normalize import SAME_GLYPH
from .content_stream import tokenize


class UnsupportedFont(Exception):
    pass


_NUM = re.compile(rb"-?\d+(?:\.\d*)?|-?\.\d+")


def _resolve(doc: pymupdf.Document, xref: int, key: str) -> tuple[str, str]:
    """The value of ``key``, an indirect object read; inside an array, the arrays it
    refers to written in place (``/W [ 0 45 0 R ]``: the widths of CIDs from 0 are
    object 45), so that a reference is never read as numbers."""
    t, v = doc.xref_get_key(xref, key)
    if t == "xref":
        ref = int(v.split()[0])
        t, v = "obj", doc.xref_object(ref, compressed=True)
    if t in ("array", "obj") and " R" in v:
        def inline(m: re.Match) -> str:
            try:
                return " " + doc.xref_object(int(m.group(1)), compressed=True) + " "
            except (RuntimeError, ValueError):
                return " [ ] "  # (a damaged reference: nothing, not numbers)
        v = re.sub(r"(\d+)\s+\d+\s+R\b", inline, v)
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


def _parse_w2_array(text: str) -> dict[int, tuple[float, float, float]]:
    """Parse a CIDFont /W2 array (vertical metrics: advance, and where the
    vertical origin is): c [w1 vx vy ...] | c_first c_last w1 vx vy."""
    out: dict[int, tuple[float, float, float]] = {}
    toks = re.findall(r"\[|\]|-?\d+(?:\.\d*)?|-?\.\d+", text)
    if toks and toks[0] == "[":
        toks = toks[1:-1]
    i = 0
    try:
        while i < len(toks):
            first = int(float(toks[i]))
            if toks[i + 1] == "[":
                end = toks.index("]", i)
                v = [float(t) for t in toks[i + 2:end]]
                for k in range(len(v) // 3):
                    out[first + k] = (v[3 * k], v[3 * k + 1], v[3 * k + 2])
                i = end + 1
            else:
                last, w1, vx, vy = int(float(toks[i + 1])), *(float(t) for t in toks[i + 2:i + 5])
                if 0 <= last - first <= MAX_W_RANGE:
                    for c in range(first, last + 1):
                        out[c] = (w1, vx, vy)
                i += 5
    except (IndexError, ValueError, TypeError):
        pass
    return out


def _utf16(hexstr: bytes) -> str | None:
    """A ToUnicode destination: UTF-16BE in hexadecimal. PyMuPDF writes
    characters outside the BMP as their code point in five or six digits
    (``<1f10b>``) instead of a surrogate pair; those are read as code points.
    None for a destination that is neither."""
    if len(hexstr) % 4 == 0:
        return bytes.fromhex(hexstr.decode()).decode("utf-16-be", errors="replace")
    if hexstr and len(hexstr) <= 6:
        cp = int(hexstr, 16)
        if cp <= 0x10FFFF and not 0xD800 <= cp <= 0xDFFF:
            return chr(cp)
    return None


MAX_BFRANGE = 65536  # codes; a damaged range must not allocate millions of entries


def parse_tounicode(data: bytes) -> dict[int, str]:
    """Code -> text of a /ToUnicode CMap. A damaged entry is skipped, not the
    whole map: one odd destination must not make the font unreadable."""
    out: dict[int, str] = {}

    for block in re.findall(rb"beginbfchar(.*?)endbfchar", data, re.S):
        for src, dst in re.findall(rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]*)>", block):
            u = _utf16(dst)
            if u is not None:
                out[int(src, 16)] = u
    for block in re.findall(rb"beginbfrange(.*?)endbfrange", data, re.S):
        for m in re.finditer(rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*(<[0-9A-Fa-f]*>|\[[^\]]*\])", block):
            lo, hi, dst = int(m.group(1), 16), int(m.group(2), 16), m.group(3)
            if dst.startswith(b"["):
                for k, h in enumerate(re.findall(rb"<([0-9A-Fa-f]*)>", dst)):
                    u = _utf16(h)
                    if u is not None:
                        out[lo + k] = u
            elif 0 <= hi - lo <= MAX_BFRANGE:
                hexstr = dst[1:-1]
                if len(hexstr) % 4:  # a code point (see _utf16): the range counts code points
                    first = _utf16(hexstr)
                    if first is not None:
                        for k in range(hi - lo + 1):
                            if ord(first) + k <= 0x10FFFF:
                                out[lo + k] = chr(ord(first) + k)
                    continue
                base = bytes.fromhex(hexstr.decode())
                for k in range(hi - lo + 1):
                    b = bytearray(base)
                    if b:
                        b[-1] = (b[-1] + k) & 0xFF  # spec: increment last byte
                    out[lo + k] = bytes(b).decode("utf-16-be", errors="replace")
    return out


# Encodings to try when looking for the code of a character in a CMap that is
# not Identity: each candidate is checked against the CMap itself (see
# FontCodec._cmap_codes), so a wrong guess costs nothing.
_CMAP_GUESSES = ("utf-16-be", "utf-32-be", "utf-8", "cp932", "euc_jp", "cp950", "big5hkscs", "gbk", "gb18030",
                 "cp949")
_UCS2_ORDERINGS = frozenset({"CNS1", "GB1", "Japan1", "Korea1"})


class _CMap:
    """A Type0 font's CMap as MuPDF reads it: how a string splits into codes,
    and the CID of each code. Using MuPDF's own CMap (built in for the
    predefined CJK CMaps, parsed from the stream for an embedded one) keeps the
    codes in step with the glyphs MuPDF draws."""

    def __init__(self, cmap, name: str):
        self._cmap = cmap
        self.name = name
        self._cid: dict[int, int | None] = {}
        self._enc: dict[int, bytes] = {}

    @classmethod
    def load(cls, doc: pymupdf.Document, t: str, v: str) -> _CMap:
        m = pymupdf.mupdf
        if t == "name":
            name = v.lstrip("/")
            return cls(m.pdf_load_system_cmap(name), name)
        if t == "xref":
            pdf = pymupdf._as_pdf_document(doc)
            return cls(m.pdf_load_embedded_cmap(pdf, m.pdf_new_indirect(pdf, int(v.split()[0]), 0)), "")
        raise ValueError(f"no CMap in {v}")

    def split(self, raw: bytes) -> list[tuple[int, int]]:
        """(code, length in bytes) of each code in a string."""
        if not raw:
            return []
        m = pymupdf.mupdf
        full = raw + b"\0"
        mv = memoryview(full)
        end = m.python_buffer_data(mv[len(raw):])
        out, i = [], 0
        while i < len(raw):
            n, code = m.ll_pdf_decode_cmap(self._cmap.m_internal, m.python_buffer_data(mv[i:]), end)
            n = max(1, min(n, len(raw) - i))
            out.append((code, n))
            i += n
        return out

    def encode(self, code: int) -> bytes:
        """The bytes of one code: the shortest that the CMap reads back as it."""
        b = self._enc.get(code)
        if b is None:
            b = code.to_bytes(max(1, (code.bit_length() + 7) // 8), "big")
            for n in range(len(b), 5):
                cand = code.to_bytes(n, "big")
                if self.split(cand) == [(code, n)]:
                    b = cand
                    break
            self._enc[code] = b
        return b

    def cid(self, code: int) -> int | None:
        if code not in self._cid:
            c = pymupdf.mupdf.pdf_lookup_cmap(self._cmap, code)
            self._cid[code] = c if c >= 0 else None
        return self._cid[code]

    def unicode_encoding(self) -> str | None:
        """The Unicode form the codes are in, for the Uni... CMaps."""
        for key, enc in (("UCS2", "utf-16-be"), ("UTF16", "utf-16-be"), ("UTF32", "utf-32-be"), ("UTF8", "utf-8")):
            if self.name.startswith("Uni") and f"-{key}-" in self.name:
                return enc
        return None


_PAINT_OPS = frozenset({"f", "F", "f*", "B", "B*", "b", "b*", "S", "s"})


class _Type3Glyph:
    """A Type3 glyph procedure as a fontTools glyph: ``draw(pen)`` replays its
    path in 1/1000 em, y up (``sx``, ``sy``: the /FontMatrix scale times 1000).
    Only painted paths count; images, shadings and clipping draw nothing here."""

    def __init__(self, data: bytes, sx: float, sy: float):
        self.data, self.sx, self.sy = data, sx, sy
        self.width = 0.0

    def draw(self, pen) -> None:
        ctm = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
        saved: list[tuple] = []
        nums: list[float] = []
        path: list[tuple] = []  # ("m"|"l"|"c"|"h", points)

        def pt(x: float, y: float) -> tuple[float, float]:
            a, b, c, d, e, f = ctm
            return ((a * x + c * y + e) * self.sx, (b * x + d * y + f) * self.sy)

        try:
            tokens = list(tokenize(self.data))
        except ValueError:
            return
        for tok in tokens:
            if tok.kind == "num":
                try:
                    nums.append(float(tok.value))
                except ValueError:
                    nums.clear()
                continue
            if tok.kind != "op":
                nums.clear()
                continue
            op = tok.value.decode("latin-1")
            n = nums
            if op == "q":
                saved.append(ctm)
            elif op == "Q" and saved:
                ctm = saved.pop()
            elif op == "cm" and len(n) >= 6:
                a, b, c, d, e, f = n[-6:]
                A, B, C, D, E, F = ctm
                ctm = (a * A + b * C, a * B + b * D, c * A + d * C, c * B + d * D, e * A + f * C + E, e * B + f * D + F)
            elif op == "m" and len(n) >= 2:
                path.append(("m", [pt(*n[-2:])]))
            elif op == "l" and len(n) >= 2 and path:
                path.append(("l", [pt(*n[-2:])]))
            elif op == "c" and len(n) >= 6 and path:
                path.append(("c", [pt(*n[-6:-4]), pt(*n[-4:-2]), pt(*n[-2:])]))
            elif op in ("v", "y") and len(n) >= 4 and path:
                last = path[-1][1][-1]
                p1, p3 = pt(*n[-4:-2]), pt(*n[-2:])
                path.append(("c", [last, p1, p3] if op == "v" else [p1, p3, p3]))
            elif op == "h" and path:
                path.append(("h", []))
            elif op == "re" and len(n) >= 4:
                x, y, w, h = n[-4:]
                path += [("m", [pt(x, y)]), ("l", [pt(x + w, y)]), ("l", [pt(x + w, y + h)]),
                         ("l", [pt(x, y + h)]), ("h", [])]
            elif op in _PAINT_OPS:
                self._replay(path, pen)
                path = []
            elif op in ("n", "W", "W*"):
                if op == "n":
                    path = []
            nums = []

    @staticmethod
    def _replay(path: list[tuple], pen) -> None:
        open_ = False
        for kind, pts in path:
            if kind == "m":
                if open_:
                    pen.endPath()
                pen.moveTo(pts[0])
                open_ = True
            elif kind == "l" and open_:
                pen.lineTo(pts[0])
            elif kind == "c" and open_:
                pen.curveTo(*pts)
            elif kind == "h" and open_:
                pen.closePath()
                open_ = False
        if open_:
            pen.endPath()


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
    _cmap: _CMap | None = field(default=None, repr=False)  # Type0 with a CMap other than Identity
    _cid_unicode: object = field(default=None, repr=False)  # MuPDF CMap CID -> Unicode (Adobe-<ordering>-UCS2)
    v_metrics: dict[int, tuple[float, float, float]] = field(default_factory=dict, repr=False)  # /W2, by CID
    v_default: tuple[float, float] = (880.0, -1000.0)  # /DW2: height of the vertical origin, advance
    _t3_matrix_a: float = 0.0  # Type3: /FontMatrix a
    _t3_raw_widths: dict[int, float] = field(default_factory=dict, repr=False)  # Type3: /Widths as written

    def mupdf_width(self, code: int) -> float | None:
        """A Type3 glyph's advance as MuPDF draws it: ``a * W * 1000`` in 32-bit
        floats, cut to a whole number (``pdf_add_hmtx`` keeps ints). None for
        other fonts."""
        if self.subtype != "Type3":
            return None
        import numpy as np

        w = self._t3_raw_widths.get(code, 0.0)
        return float(int(np.float32(self._t3_matrix_a) * np.float32(w) * np.float32(1000.0)))

    # ---------------------------------------------------------------- decode

    def codes(self, raw: bytes) -> list[int]:
        if self._cmap is not None:
            # a code the CMap maps to no CID is not drawn and does not advance
            # (MuPDF warns "cannot encode character"): it is no glyph
            return [c for c, _n in self._cmap.split(raw) if self._cmap.cid(c) is not None]
        n = self.code_len
        return [int.from_bytes(raw[i:i + n], "big") for i in range(0, len(raw) - n + 1, n)]

    def encode(self, codes: list[int]) -> bytes:
        if self._cmap is not None:
            return b"".join(self._cmap.encode(c) for c in codes)
        return b"".join(c.to_bytes(self.code_len, "big") for c in codes)

    def cid(self, code: int) -> int | None:
        """The CID a Type0 font's code selects (the code itself with Identity);
        the code itself for simple fonts. None when the CMap maps it nowhere."""
        return self._cmap.cid(code) if self._cmap is not None else code

    def is_word_space(self, code: int) -> bool:
        """Word spacing (Tw) applies to the single-byte code 32 only (PDF 32000 9.3.3)."""
        if code != 32:
            return False
        if self._cmap is not None:
            return len(self._cmap.encode(32)) == 1
        return self.code_len == 1

    def width(self, code: int) -> float:
        """Advance in 1/1000 em. ``widths`` is keyed by code for simple fonts
        and by CID for Type0 fonts."""
        cid = self.cid(code)
        return self.widths.get(cid, self.default_width) if cid is not None else self.default_width

    def vertical(self, code: int) -> tuple[float, float]:
        """In vertical writing: how far down the next glyph starts, and how far
        the glyph's top (the pen) is above its horizontal baseline (1/1000 em)."""
        w1, _, vy = self.v_metrics.get(self.cid(code), (self.v_default[1], 0.0, self.v_default[0]))
        return -w1, vy

    def char_of(self, code: int) -> str | None:
        """The text a code stands for: /ToUnicode (or a simple font's /Encoding),
        else what the CMap says (the Uni... CMaps are in Unicode; the others
        through the Adobe-<ordering>-UCS2 map of the CIDs)."""
        u = self.to_unicode.get(code)
        if u is not None or self._cmap is None:
            return u
        enc = self._cmap.unicode_encoding()
        if enc is not None:
            try:
                return self._cmap.encode(code).decode(enc)
            except UnicodeDecodeError:
                return None
        cid = self._cmap.cid(code)
        if cid is None or self._cid_unicode is None:
            return None
        cp = pymupdf.mupdf.pdf_lookup_cmap(self._cid_unicode, cid)
        return chr(cp) if 0 < cp <= 0x10FFFF and not 0xD800 <= cp <= 0xDFFF else None

    def _cmap_codes(self, ch: str) -> list[int]:
        """Codes of a CMap font that stand for ``ch``: each guess is a whole code
        of the CMap, selects a real CID and reads back as ``ch``."""
        out: list[int] = []
        for enc in _CMAP_GUESSES:
            try:
                b = ch.encode(enc)
            except UnicodeEncodeError:
                continue
            for raw in (b, bytes(x & 0x7F for x in b)):  # the ISO-2022 CMaps (H, V, GB-H, KSC-H): 7-bit
                parts = self._cmap.split(raw)
                if len(parts) != 1:
                    continue
                code = parts[0][0]
                if code not in out and self._cmap.cid(code) and self.char_of(code) == ch:
                    out.append(code)
        return out

    def code_for(self, ch: str) -> int | None:
        """Return a code that maps to ``ch`` *and* has a non-empty glyph in the
        embedded program (for non-space characters). A font may call its hyphen
        U+00AD and its space U+00A0: those are taken when it has no other."""
        for same in ch + SAME_GLYPH.get(ch, ""):
            candidates = sorted(c for c, u in self.to_unicode.items() if u == same)
            if self._cmap is not None:
                candidates += [c for c in self._cmap_codes(same) if c not in candidates]
            for c in candidates:
                if ch.isspace() or self.glyph_has_outline(c):
                    return c
        return None

    # ---------------------------------------------------------------- program

    def _glyph_name(self, code: int) -> str | None:
        if self._glyphs is None:
            return None
        order = self._order
        if self.subtype in ("Type1", "Type3"):
            name = self._names.get(code)
            return name if name in self._glyphs else None
        if self.subtype == "Type0":
            code = self.cid(code)  # from here on the CID
            if code is None:
                return None
            if self._is_cid_cff:  # CID-keyed CFF: glyphs are named by CID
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
        return self.cid(code) not in self.widths and abs(self.default_width - pw) > 0.05 * pw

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


def _load_type3(doc: pymupdf.Document, xref: int, resource: str, tu: dict[int, str]) -> FontCodec:
    """A Type3 font: see the module notes."""
    mt, mv = _resolve(doc, xref, "FontMatrix")
    fm = [float(x) for x in _NUM.findall(mv.encode())] if mt in ("array", "obj") else []
    if len(fm) != 6 or fm[0] == 0 or fm[3] == 0 or abs(fm[1]) > 1e-9 or abs(fm[2]) > 1e-9:
        raise UnsupportedFont(f"Type 3 font /{resource}: a rotated or skewed /FontMatrix is not supported")
    sx, sy = fm[0] * 1000.0, fm[3] * 1000.0
    name = ""
    fd = doc.xref_get_key(xref, "FontDescriptor")
    if fd[0] == "xref":
        fn = doc.xref_get_key(int(fd[1].split()[0]), "FontName")
        name = fn[1].lstrip("/") if fn[0] == "name" else ""
    if not name:
        nt, nv = doc.xref_get_key(xref, "Name")
        name = nv.lstrip("/") if nt == "name" else ""
    first, raw = _simple_widths(doc, xref)
    # advances in text space, in 1/1000 of the font size, as for the other fonts
    widths = {c: w * sx for c, w in raw.items()}
    codec = FontCodec(xref, resource, name or f"Type3-{resource}", "Type3", 1, {}, widths, 0.0)
    codec.first_char = first
    codec.last_char = first + len(raw) - 1
    encoding, diffs = _encoding_entry(doc, xref)
    names = {c: n for c, n in enumerate(StandardEncoding) if n != ".notdef"} if encoding == "StandardEncoding" else {}
    names.update(diffs)
    codec._names = names
    glyphs: dict[str, _Type3Glyph] = {}
    ct, cv = doc.xref_get_key(xref, "CharProcs")
    body = doc.xref_object(int(cv.split()[0])) if ct == "xref" else cv if ct == "dict" else ""
    for gname, ref in re.findall(r"/([^\s/<>\[\]()]+)\s+(\d+)\s+0\s+R", body):
        g = _Type3Glyph(doc.xref_stream(int(ref)) or b"", sx, sy)
        glyphs[gname] = g
    codec._glyphs = glyphs
    codec._order = list(glyphs)
    for code, gname in names.items():
        if gname in glyphs and code in widths:
            glyphs[gname].width = widths[code]
    enc: dict[int, str] = {}
    for code, gname in names.items():
        u = toUnicode(gname)
        if len(u) == 1 and gname in glyphs:
            enc[code] = u
    codec.to_unicode = {**enc, **tu}
    codec.program_kind = "type3"
    codec._t3_matrix_a = fm[0]
    codec._t3_raw_widths = raw
    return codec


def descendant_font(doc: pymupdf.Document, xref: int) -> int | None:
    """The xref of a Type0 font's CIDFont. /DescendantFonts is an array, written
    in the font (``[33 0 R]``) or as an object of its own (``34 0 R``, as
    Acrobat does); the reference must not be taken for the font itself."""
    t, v = doc.xref_get_key(xref, "DescendantFonts")
    if t == "xref":
        ref = int(v.split()[0])
        obj = doc.xref_object(ref, compressed=True).lstrip()
        if not obj.startswith("["):
            return ref
        v = obj
    m = re.search(r"(\d+) 0 R", v)
    return int(m.group(1)) if m else None


def load_codec(doc: pymupdf.Document, xref: int, resource: str) -> FontCodec:
    subtype = doc.xref_get_key(xref, "Subtype")[1].lstrip("/")
    base = readable_name(doc.xref_get_key(xref, "BaseFont")[1].lstrip("/"))
    tu: dict[int, str] = {}
    t, v = doc.xref_get_key(xref, "ToUnicode")
    if t == "xref":
        tu = parse_tounicode(doc.xref_stream(int(v.split()[0])))

    if subtype == "Type0":
        et, enc = doc.xref_get_key(xref, "Encoding")
        cmap = None
        if enc not in ("/Identity-H", "/Identity-V"):
            try:
                cmap = _CMap.load(doc, et, enc)
            except Exception as e:  # noqa: BLE001  MuPDF raises FzError* for an unknown or damaged CMap
                raise UnsupportedFont(f"{base}: Type0 encoding {enc} cannot be read ({e})") from e
        dxref = descendant_font(doc, xref)
        if dxref is None:
            raise UnsupportedFont(f"{base}: no DescendantFonts")
        wt, wv = _resolve(doc, dxref, "W")
        widths = _parse_w_array(wv) if wt in ("array", "obj") else {}
        dw = doc.xref_get_key(dxref, "DW")
        codec = FontCodec(xref, resource, base, subtype, 2, tu, widths,
                          float(dw[1]) if dw[0] in ("int", "float") else 1000.0)
        vt, vv = _resolve(doc, dxref, "W2")
        if vt in ("array", "obj"):
            codec.v_metrics = _parse_w2_array(vv)
        vt, vv = _resolve(doc, dxref, "DW2")
        nums = re.findall(r"-?\d+(?:\.\d*)?|-?\.\d+", vv) if vt in ("array", "obj") else []
        if len(nums) == 2 and float(nums[1]) < 0:
            codec.v_default = (float(nums[0]), float(nums[1]))
        c2g = doc.xref_get_key(dxref, "CIDToGIDMap")
        if c2g[0] == "xref":
            codec._cid_to_gid = doc.xref_stream(int(c2g[1].split()[0]))
        if cmap is not None:
            codec._cmap = cmap
            reg = doc.xref_get_key(dxref, "CIDSystemInfo/Registry")[1]
            order = doc.xref_get_key(dxref, "CIDSystemInfo/Ordering")[1]
            if reg == "Adobe" and order in _UCS2_ORDERINGS:
                try:
                    codec._cid_unicode = pymupdf.mupdf.pdf_load_system_cmap(f"Adobe-{order}-UCS2")
                except Exception:  # noqa: BLE001  a MuPDF built without the CJK CMaps
                    codec._cid_unicode = None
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
    elif subtype == "Type3":
        return _load_type3(doc, xref, resource, tu)
    else:
        raise UnsupportedFont(f"{base or resource}: subtype {subtype}")

    _name, ext, _type, buf = doc.extract_font(xref)
    if buf:
        _attach_program(codec, buf, ext)
    return codec
