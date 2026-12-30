"""Embed glyphs that a PDF's subset font lacks, from the full installed font
(architecture plan section 4, step 4).

The full font is found by the subset's PostScript name in the local font
index. fontTools makes a new subset holding just the glyphs needed (never
MuPDF's ``subset_fonts()``: Spike A finding 1), keeping glyph IDs so codes
stay stable when more glyphs are added later. It is embedded as a separate
Type0 font with Identity-H encoding; the original subset is left untouched.

Codes are what the content stream will contain:
* TrueType (glyf): code = GID, CIDToGIDMap /Identity.
* CID-keyed CFF (e.g. Source Han Sans): code = the glyph's CID (glyph name
  ``cidNNNNN``), which the font's charset maps to the GID (Spike A finding 2).
* Name-keyed CFF: code = GID.
/W is always keyed by code.

Embedding is refused when the font's OS/2 fsType forbids it, or forbids
subsetting (plan section 16).
"""

from __future__ import annotations

import hashlib
import io
import string
from dataclasses import dataclass, field

import pymupdf

from .index import FontFace, FontIndex
from .own_shapes import MADE, made_file
from .shape import is_full_width, is_ideograph, outline, stem_runs, stem_width
from .substitute import substitute

SUBSET_TAG_CHARS = string.ascii_uppercase


class FallbackError(Exception):
    pass


@dataclass
class EmbeddedFallback:
    """A fallback font embedded in one document; grows as more characters are needed."""

    face: FontFace
    chars: set[str] = field(default_factory=set)
    codes: dict[str, int] = field(default_factory=dict)  # char -> code
    widths: dict[int, float] = field(default_factory=dict)  # code -> width in 1/1000 em
    xrefs: dict[str, int] = field(default_factory=dict)  # type0, cid, desc, file, tounicode
    resources: dict[int, str] = field(default_factory=dict)  # page xref -> resource name
    vertical: bool = False  # for vertical writing: Identity-V, with the font's vertical punctuation

    @property
    def code_len(self) -> int:
        return 2


def _tag(chars: set[str], ps: str) -> str:
    h = hashlib.sha256((ps + "".join(sorted(chars))).encode("utf-8")).digest()
    return "".join(SUBSET_TAG_CHARS[b % 26] for b in h[:6])


def _load_full(face: FontFace):
    from fontTools.ttLib import TTFont

    # on demand: reading all the glyphs of a large Chinese font took 6 s for each new character
    return TTFont(made_file(face.path), fontNumber=face.index, lazy=True)


def _vertical_forms(font) -> dict[str, str]:
    """Glyph name -> its form for vertical writing (GSUB ``vert``): brackets
    turned, 、。 in the upper right corner."""
    out: dict[str, str] = {}
    if "GSUB" not in font:
        return out
    table = font["GSUB"].table
    if table.FeatureList is None or table.LookupList is None:
        return out
    wanted = {k for r in table.FeatureList.FeatureRecord if r.FeatureTag == "vert" for k in r.Feature.LookupListIndex}
    for k in sorted(wanted):
        for sub in table.LookupList.Lookup[k].SubTable:
            sub = getattr(sub, "ExtSubTable", sub)
            if sub.LookupType == 1:
                for a, b in sub.mapping.items():
                    out.setdefault(a, b)
    return out


def _subset(face: FontFace, chars: set[str], vertical: bool = False) -> tuple[bytes, dict[str, int], dict[int, float], bool, dict]:
    """New subset program and, per character, its code and width."""
    import logging

    from fontTools import subset

    logging.getLogger("fontTools").setLevel(logging.ERROR)
    font = _load_full(face)
    cmap = font.getBestCmap() or {}
    missing = [c for c in chars if ord(c) not in cmap and not c.isspace()]
    if missing:
        raise FallbackError(f"{face.postscript_name} has no glyph for {''.join(missing)}")
    upm = font["head"].unitsPerEm
    order = font.getGlyphOrder()
    cff = "CFF " in font
    # a CID-keyed CFF has a ROS; a name-keyed one has none (the attribute is then missing)
    cid_keyed = cff and getattr(font["CFF "].cff.topDictIndex[0], "ROS", None) is not None
    hmtx = font["hmtx"].metrics
    names = {c: cmap.get(ord(c), ".notdef") for c in chars}
    if vertical:
        forms = _vertical_forms(font)
        names = {c: forms.get(g, g) for c, g in names.items()}
    opts = subset.Options()
    opts.retain_gids = True
    opts.notdef_outline = True
    opts.name_IDs = ["*"]
    opts.layout_features = []  # no shaping in a PDF content stream
    opts.hinting = True
    opts.desubroutinize = False
    sub = subset.Subsetter(opts)
    sub.populate(unicodes=[ord(c) for c in chars if not c.isspace()] + [32],
                 glyphs=[g for g in names.values() if g != ".notdef"] if vertical else [])
    sub.subset(font)
    buf = io.BytesIO()
    font.save(buf)
    font.close()
    codes, widths = {}, {}
    for c, gname in names.items():
        gid = order.index(gname) if gname in order else 0
        code = int(gname[3:]) if cid_keyed and gname.startswith("cid") else gid
        codes[c] = code
        widths[code] = round(hmtx.get(gname, (upm, 0))[0] * 1000 / upm, 1)
    metrics = {"upm": upm}
    return buf.getvalue(), codes, widths, cff, metrics


def _w_array(widths: dict[int, float]) -> str:
    return "[" + " ".join(f"{c} [{w:g}]" for c, w in sorted(widths.items())) + "]"


def _tounicode(codes: dict[str, int]) -> bytes:
    lines = [f"<{code:04X}> <{ch.encode('utf-16-be').hex().upper()}>" for ch, code in sorted(codes.items(),
                                                                                         key=lambda kv: kv[1])]
    body = []
    for i in range(0, len(lines), 100):
        chunk = lines[i:i + 100]
        body.append(f"{len(chunk)} beginbfchar\n" + "\n".join(chunk) + "\nendbfchar")
    return ("/CIDInit /ProcSet findresource begin\n12 dict begin\nbegincmap\n"
            "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def\n"
            "/CMapName /Adobe-Identity-UCS def\n/CMapType 2 def\n"
            "1 begincodespacerange\n<0000> <FFFF>\nendcodespacerange\n" + "\n".join(body) +
            "\nendcmap\nCMapName currentdict /CMap defineresource pop\nend\nend\n").encode("ascii")


class FallbackFonts:
    """Fallback fonts embedded in one open document."""

    def __init__(self, doc: pymupdf.Document, index: FontIndex | None):
        self.doc = doc
        self.index = index
        self._by_face: dict[tuple[int, bool], EmbeddedFallback] = {}
        # characters the edits being applied will ask for: written with the first of them,
        # as writing the subset of a large Chinese font again for each took most of a batch
        self.ahead: set[str] = set()
        self._plain: dict[int, str] = {}  # page xref -> resource of a horizontal font that draws nothing

    def find_face(self, postscript_name: str) -> FontFace | None:
        if self.index is None:
            return None
        return self.index.by_postscript_name(postscript_name)

    def choose(self, postscript_name: str, text: str, preferred_font: str | None = None,
               looks: str | None = None, drawn: dict[str, list] | None = None
               ) -> tuple[FontFace | None, dict[str, float], bool, str]:
        """The face to draw ``text`` with when the font ``postscript_name`` cannot:
        its full installed copy, then the user's preferred face, else an automatic
        substitute, as heavy as the original's own characters (``drawn``: their
        contours) when they can tell. Returns (face, advance widths, whether it is
        a substitute, why none was found)."""
        own = self.find_face(postscript_name)
        if own is None:
            why = f"{postscript_name} is not installed"
        elif not own.embeddable:
            why = f"the installed {postscript_name} may not be embedded (licence)"
        else:
            widths = measure(own, text)
            if widths is not None:
                return own, widths, False, ""
            why = f"the installed {postscript_name} lacks them too"
        if self.index is not None:
            if preferred_font:
                for face in self.index.faces_by_postscript_name(preferred_font):
                    if not face.embeddable or not self.index.covers(face, text):
                        continue
                    widths = measure(face, text)
                    if widths is not None:
                        return face, widths, True, ""
            other = substitute(self.index, postscript_name, text, looks, _stems(drawn or {}, text))
            widths = measure(other, text) if other else None
            if widths is not None:
                return other, widths, True, ""
        return None, {}, False, f"{why}, and no installed substitute has them all"

    def horizontal(self, page: pymupdf.Page) -> str:
        """Resource name of a horizontal font on ``page``. Numbers shown in it move
        the pen sideways, which nothing in a vertical font can; it draws no glyph,
        so a standard font that needs no program will do."""
        if page.xref not in self._plain:
            xref = self.doc.get_new_xref()
            self.doc.update_object(xref, "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
            self._plain[page.xref] = add_font_resource(self.doc, page, xref)
        return self._plain[page.xref]

    def prepare(self, page: pymupdf.Page, face: FontFace, text: str, vertical: bool = False) -> EmbeddedFallback:
        """Make sure the fallback ``face`` holds every character of ``text`` and
        is a font resource of ``page``. Raises FallbackError."""
        if not face.embeddable:
            raise FallbackError(f"the licence of {face.postscript_name} does not allow embedding it "
                                f"(fsType {face.fs_type})")
        fb = self._by_face.get((face.id, vertical))
        if fb is None:
            fb = EmbeddedFallback(face, vertical=vertical)
            self._by_face[(face.id, vertical)] = fb
        need = {c for c in text if not c.isspace() or c == " "}
        if face.path.startswith(MADE):  # small, and what is typed there next may ask for the others
            with _load_full(face) as font:
                need |= {chr(u) for u in font.getBestCmap()}
        if not need <= fb.chars:
            known = {c for c in self.ahead if not c.isspace() and measure(face, c) is not None}
            self._write(fb, fb.chars | need | known)
        if page.xref not in fb.resources:
            fb.resources[page.xref] = add_font_resource(self.doc, page, fb.xrefs["type0"])
        return fb

    def _write(self, fb: EmbeddedFallback, chars: set[str]) -> None:
        data, codes, widths, cff, m = _subset(fb.face, chars, fb.vertical)
        doc, known = self.doc, bool(fb.xrefs)
        if not known:
            fb.xrefs = {k: doc.get_new_xref() for k in ("type0", "cid", "desc", "file", "tounicode")}
            for k in ("file", "tounicode"):
                doc.update_object(fb.xrefs[k], "<<>>")
        x = fb.xrefs
        tag = _tag(chars, fb.face.postscript_name)
        base = f"{tag}+{fb.face.postscript_name}"
        upm = m["upm"]
        f = fb.face
        scale = 1000 / upm
        if cff:
            doc.update_object(x["file"], "<< /Subtype /OpenType >>")
        doc.update_stream(x["file"], data)
        if not cff:
            doc.xref_set_key(x["file"], "Length1", str(len(data)))
        doc.update_stream(x["tounicode"], _tounicode(codes))
        flags = 4 | (64 if f.italic else 0)
        doc.update_object(x["desc"], (
            f"<< /Type /FontDescriptor /FontName /{base} /Flags {flags} /FontBBox [-1000 -1000 2000 2000] "
            f"/ItalicAngle 0 /Ascent {round(f.ascender * scale)} /Descent {round(f.descender * scale)} "
            f"/CapHeight {round((f.cap_height or f.ascender) * scale)} /StemV 80 "
            f"/{'FontFile3' if cff else 'FontFile2'} {x['file']} 0 R >>"))
        sub = "CIDFontType0" if cff else "CIDFontType2"
        gidmap = "" if cff else " /CIDToGIDMap /Identity"
        doc.update_object(x["cid"], (
            f"<< /Type /Font /Subtype /{sub} /BaseFont /{base} "
            f"/CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> "
            f"/FontDescriptor {x['desc']} 0 R /DW 1000 /W {_w_array(widths)}{gidmap} >>"))
        doc.update_object(x["type0"], (
            f"<< /Type /Font /Subtype /Type0 /BaseFont /{base} "
            f"/Encoding /Identity-{'V' if fb.vertical else 'H'} "
            f"/DescendantFonts [{x['cid']} 0 R] /ToUnicode {x['tounicode']} 0 R >>"))
        fb.chars, fb.codes, fb.widths = set(chars), codes, widths
        if known:
            # MuPDF keeps the font as it first read it: the new characters would be
            # drawn as others, or not at all, in every preview after the first
            pymupdf.TOOLS.store_shrink(100)


def _inherited_resources(doc: pymupdf.Document, page: pymupdf.Page) -> tuple[str, str]:
    """Give the page the resources it inherits as its own, to add a font to."""
    node, seen = page.xref, set()
    while node not in seen:
        seen.add(node)
        kind, parent = doc.xref_get_key(node, "Parent")
        if kind != "xref":
            break
        node = int(parent.split()[0])
        t, v = doc.xref_get_key(node, "Resources")
        if t in ("xref", "dict"):
            # a copy: the dictionary above is that of other pages too
            doc.xref_set_key(page.xref, "Resources", doc.xref_object(int(v.split()[0])) if t == "xref" else v)
            return doc.xref_get_key(page.xref, "Resources")
    doc.xref_set_key(page.xref, "Resources", "<<>>")
    return doc.xref_get_key(page.xref, "Resources")


def add_font_resource(doc: pymupdf.Document, page: pymupdf.Page, font_xref: int) -> str:
    """Make a font of the document a resource of ``page``; its name there."""
    existing = {f[4] for f in page.get_fonts(full=True)}
    i = 1
    while f"RGF{i}" in existing:
        i += 1
    name = f"RGF{i}"
    t, v = doc.xref_get_key(page.xref, "Resources")
    if t == "null":
        t, v = _inherited_resources(doc, page)
    res_xref = int(v.split()[0]) if t == "xref" else page.xref
    prefix = "" if t == "xref" else "Resources/"
    ft, fv = doc.xref_get_key(res_xref, prefix + "Font")
    if ft == "xref":
        doc.xref_set_key(int(fv.split()[0]), name, f"{font_xref} 0 R")
    elif ft == "dict":
        doc.xref_set_key(res_xref, f"{prefix}Font/{name}", f"{font_xref} 0 R")
    else:
        doc.xref_set_key(res_xref, prefix + "Font", f"<< /{name} {font_xref} 0 R >>")
    return name


_measure_cache: dict[tuple[int, str, int], tuple[dict[int, str], dict[str, int], int]] = {}


OUTLINES_KEPT = 2000  # some 15 KB each
_outline_cache: dict[tuple[str, int, str], list | None] = {}  # None: the font lacks the character


def outlines(face: FontFace, chars: set[str]) -> dict[str, list]:
    """Contours (1/1000 em) of those ``chars`` the full font has. Not to be changed: they are kept."""
    from fontTools.ttLib import TTFont

    out = {c: _outline_cache[k] for c in chars if (k := (face.path, face.index, c)) in _outline_cache}
    if new := set(chars) - set(out):
        font = TTFont(face.path, fontNumber=face.index, lazy=True)
        try:
            cmap = font.getBestCmap() or {}
            glyphs = font.getGlyphSet()
            scale = 1000 / font["head"].unitsPerEm
            read = {c: outline(glyphs, cmap[ord(c)], scale) if ord(c) in cmap else None for c in new}
        finally:
            font.close()
        if len(_outline_cache) + len(read) > OUTLINES_KEPT:
            _outline_cache.clear()
        _outline_cache.update({(face.path, face.index, c): o for c, o in read.items()})
        out.update(read)
    return {c: o for c, o in out.items() if o is not None}


STEM_GLYPHS = 24  # of the original compared with a substitute's
_stem_cache: dict[tuple[str, int, str], list[float] | None] = {}  # None: the font lacks the character


def _face_stems(face: FontFace, chars: list[str]) -> dict[str, list[float]]:
    """``stem_runs`` of those ``chars`` the full font has."""
    new = {c for c in chars if (face.path, face.index, c) not in _stem_cache}
    if new:
        drawn = outlines(face, new)
        for c in new:
            _stem_cache[(face.path, face.index, c)] = stem_runs(drawn[c]) if c in drawn else None
    return {c: r for c in chars if (r := _stem_cache[(face.path, face.index, c)]) is not None}


def _stems(own: dict[str, list], text: str):
    """For ``substitute``: how thick the original's strokes and a face's are, over
    the Chinese characters both have, or for a ``text`` without any the digits.
    None when the original has none to measure."""
    wide = any(is_full_width(c) for c in text)
    chars = [c for c in own if (is_ideograph(c) if wide else c in string.digits)][:STEM_GLYPHS]
    if not chars:
        return None
    mine = {c: stem_runs(own[c]) for c in chars}

    def both(face: FontFace) -> tuple[float, float] | None:
        theirs = _face_stems(face, chars)
        a, b = stem_width(mine[c] for c in theirs), stem_width(theirs.values())
        return None if a is None or b is None else (a, b)

    return both


def measure(face: FontFace, text: str) -> dict[str, float] | None:
    """Advance width (1/1000 em) of each character in the full font, or None if one is missing."""
    key = (face.id, face.path, face.index)
    cached = _measure_cache.get(key)
    if cached is None:
        font = _load_full(face)
        cached = (font.getBestCmap() or {}, {k: v[0] for k, v in font["hmtx"].metrics.items()},
                  font["head"].unitsPerEm)
        font.close()
        _measure_cache[key] = cached
    cmap, adv, upm = cached
    out = {}
    for c in set(text):
        g = cmap.get(ord(c))
        if g is None:
            if c.isspace():
                out[c] = 250.0
                continue
            return None
        out[c] = adv.get(g, upm) * 1000 / upm
    return out
