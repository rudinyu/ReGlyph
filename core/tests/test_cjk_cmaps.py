"""CJK text in fonts other than an Identity-H CID font with a well-formed
/ToUnicode: find and edit must read it as MuPDF draws it.

* PyMuPDF's ``insert_font`` with an OpenType/CFF font (Source Han) writes a
  /ToUnicode whose characters outside the BMP are five hex digits; that one
  entry made the whole font unreadable, so the page had no text to find.
* PyMuPDF's built-in CJK fonts (``china-t``) use the predefined CMap
  UniCNS-UTF16-H with no font program; Type0 fonts with any CMap other than
  Identity were refused.
* Acrobat and InDesign write Kozuka, Adobe Ming and the like with predefined
  CMaps such as 90ms-RKSJ-H or ETen-B5-H (1- and 2-byte codes), and
  /DescendantFonts as an array object of its own.
"""

from __future__ import annotations

import io
import os
from pathlib import Path

import pymupdf
import pytest

from reglyph_core.document.pdf.editor import Anchor, PdfEditor
from reglyph_core.document.pdf.font_codec import load_codec, parse_tounicode
from reglyph_core.session.edit_session import EditSession

FONTS = Path(os.environ.get("REGLYPH_TEST_FONT_DIR", Path.home() / "Library" / "Fonts"))
SUNG = FONTS / "TW-Sung-98_1.ttf"
HAN_OTF = FONTS / "SourceHanSansTC-Regular.otf"
LINE = "合計金額 NT$ 21,950 元"
needs_sung = pytest.mark.skipif(not SUNG.exists(), reason="test font TW-Sung not installed")
needs_han = pytest.mark.skipif(not HAN_OTF.exists(), reason="test font Source Han Sans TC not installed")


def _font_xref(doc: pymupdf.Document) -> tuple[int, str]:
    f = doc[0].get_fonts(full=True)[0]
    return f[0], f[4]


def _session(path: Path, tmp_path: Path) -> EditSession:
    return EditSession(path, tmp_path / "work")


# ---------------------------------------------------------------- /ToUnicode as PyMuPDF writes it


def test_tounicode_code_points_outside_the_bmp_are_read():
    cmap = (b"begincmap\n2 beginbfchar\n<0420> <1f10b>\n<0421> <d83cdd0b>\nendbfchar\n"
            b"2 beginbfrange\n<0002> <0004> <0021>\n<0010> <0011> <2f818>\nendbfrange\n"
            b"1 beginbfchar\n<0500> <xyz>\n<0501> <0041>\nendbfchar\nendcmap")
    tu = parse_tounicode(cmap)
    assert tu[0x420] == "\U0001F10B" and tu[0x421] == "\U0001F10B"  # code point, and a surrogate pair
    assert [tu[c] for c in (2, 3, 4)] == ["!", '"', "#"]
    assert tu[0x10] == "\U0002F818" and tu[0x11] == "\U0002F819"
    assert tu[0x501] == "A"  # the damaged entry before it is skipped, not the whole map


@needs_han
def test_pymupdf_opentype_cff_font_is_found_and_edited(tmp_path):
    doc = pymupdf.open()
    page = doc.new_page(width=420, height=200)
    page.insert_font(fontname="F", fontfile=str(HAN_OTF))
    page.insert_text((40, 80), LINE, fontname="F", fontsize=12)
    path = tmp_path / "otf.pdf"
    doc.save(str(path))

    s = _session(path, tmp_path)
    try:
        matches, _ = s.find("21,950")
        assert [m.selection.text for m in matches] == ["21,950"]
        assert matches[0].selection.embedded and matches[0].selection.editable
        assert len(s.find("合計金額")[0]) == 1
        results, _ = s.replace_all([m.selection for m in matches], "21,590")
        assert results[0]["status"] == "ok" and results[0]["fallback_font"] == ""  # the font's own glyphs
        out = tmp_path / "out.pdf"
        s.save_as(out)
    finally:
        s.close()
    assert "21,590" in pymupdf.open(str(out))[0].get_text()


# ---------------------------------------------------------------- predefined CMaps


def test_builtin_cjk_font_without_a_program_is_found(tmp_path):
    """china-t: Type0, /UniCNS-UTF16-H, CIDFontType0 Adobe-CNS1 with no FontFile."""
    doc = pymupdf.open()
    page = doc.new_page(width=420, height=200)
    page.insert_text((40, 80), LINE, fontname="china-t", fontsize=12)
    # U+20021 is a surrogate pair in UTF-16: one code of 4 bytes (PyMuPDF itself
    # cannot write it: it puts the code point in 5 hex digits). U+20000 is not
    # in Adobe-CNS1: MuPDF draws nothing for it, so it is no glyph either.
    cx = page.get_contents()[0]
    extra = "\U00020021\U00020000AB".encode("utf-16-be").hex().encode()
    doc.update_stream(cx, doc.xref_stream(cx) + b"BT /china-t 12 Tf 40 120 Td <" + extra + b"> Tj ET\n")
    path = tmp_path / "china_t.pdf"
    doc.save(str(path))

    doc = pymupdf.open(str(path))
    xref, res = _font_xref(doc)
    codec = load_codec(doc, xref, res)
    assert codec.program_kind == ""
    m = PdfEditor(doc).page_model(0)
    assert m.problem is None
    codes = [g.code for g in m.glyphs]
    assert len(codes) == len(LINE) + 3
    assert codes[0] == ord("合") and codes[-3:] == [0xD840DC21, 0x41, 0x42]  # one code for the surrogate pair
    assert codec.encode(codes) == (LINE + "\U00020021AB").encode("utf-16-be")
    assert [codec.char_of(c) for c in codes] == list(LINE + "\U00020021AB")
    assert codec.width(ord("2")) == codec.default_width  # no /W: every CID has /DW

    s = _session(path, tmp_path)
    try:
        matches, _ = s.find("21,950")
        assert [m.selection.text for m in matches] == ["21,950"]
        assert not matches[0].selection.embedded
        # no program to draw new digits with and no font index: refused, with the reason
        results, _ = s.replace_all([m.selection for m in matches], "21,590", dry_run=True)
        assert results[0]["status"] == "missing_glyph" and "Fangti" in results[0]["detail"]
    finally:
        s.close()


def _cid_truetype_pdf(path: Path, cmap: str, encode, text: str, spare: str,
                      indirect_descendants: bool = False) -> Path:
    """A Type0 font with the predefined CMap ``cmap`` over an embedded TrueType
    CIDFont (TW-Sung, Adobe-CNS1): its /CIDToGIDMap sends the CNS1 CIDs MuPDF
    reads from the CMap to the font's glyphs, /W gives their real advances, and
    there is no /ToUnicode, as in Acrobat's own files. ``spare`` are characters
    the font holds but the page does not use (for edits)."""
    from fontTools import subset
    from fontTools.ttLib import TTFont

    mu = pymupdf.mupdf
    cm = mu.pdf_load_system_cmap(cmap)
    chars = sorted(set(text + spare) - {" "}) + [" "]
    f = TTFont(str(SUNG))
    opts = subset.Options()
    opts.notdef_outline = True
    sub = subset.Subsetter(opts)
    sub.populate(unicodes=[ord(c) for c in chars])
    sub.subset(f)
    buf = io.BytesIO()
    f.save(buf)
    best, hmtx, upem = f.getBestCmap(), f["hmtx"].metrics, f["head"].unitsPerEm
    gid_of, width_of = {}, {}
    for ch in chars:
        code = int.from_bytes(encode(ch), "big")
        cid = mu.pdf_lookup_cmap(cm, code)
        assert cid > 0, (cmap, ch)
        name = best[ord(ch)]
        gid_of[cid] = f.getGlyphID(name)
        width_of[cid] = round(hmtx[name][0] * 1000 / upem)
    c2g = bytearray(2 * (max(gid_of) + 1))
    for cid, gid in gid_of.items():
        c2g[2 * cid:2 * cid + 2] = gid.to_bytes(2, "big")

    doc = pymupdf.open()
    page = doc.new_page(width=420, height=200)

    def stream(obj: str, data: bytes) -> int:
        x = doc.get_new_xref()
        doc.update_object(x, obj)
        doc.update_stream(x, data)
        return x

    ff = stream("<< >>", buf.getvalue())
    c2gx = stream("<< >>", bytes(c2g))
    fd = doc.get_new_xref()
    doc.update_object(fd, f"<< /Type /FontDescriptor /FontName /ABCDEF+TWSung /Flags 4 /FontBBox [0 -200 1000 900] "
                          f"/ItalicAngle 0 /Ascent 880 /Descent -120 /CapHeight 700 /StemV 80 /FontFile2 {ff} 0 R >>")
    cid_font = doc.get_new_xref()
    w = " ".join(f"{cid} [{wd}]" for cid, wd in sorted(width_of.items()))
    doc.update_object(cid_font, "<< /Type /Font /Subtype /CIDFontType2 /BaseFont /ABCDEF+TWSung "
                                "/CIDSystemInfo << /Registry (Adobe) /Ordering (CNS1) /Supplement 0 >> "
                                f"/FontDescriptor {fd} 0 R /DW 1000 /W [{w}] /CIDToGIDMap {c2gx} 0 R >>")
    desc = f"[{cid_font} 0 R]"
    if indirect_descendants:  # as Acrobat writes it: the array is an object of its own
        arr = doc.get_new_xref()
        doc.update_object(arr, desc)
        desc = f"{arr} 0 R"
    font = doc.get_new_xref()
    doc.update_object(font, f"<< /Type /Font /Subtype /Type0 /BaseFont /ABCDEF+TWSung /Encoding /{cmap} "
                            f"/DescendantFonts {desc} >>")
    doc.xref_set_key(page.xref, "Resources", f"<< /Font << /F1 {font} 0 R >> >>")
    raw = b"".join(encode(ch) for ch in text)
    stream_x = stream("<< >>", b"BT /F1 12 Tf 40 80 Td <" + raw.hex().encode() + b"> Tj ET")
    doc.xref_set_key(page.xref, "Contents", f"{stream_x} 0 R")
    doc.save(str(path))
    return path


CMAPS = {
    "UniCNS-UCS2-H": lambda ch: ch.encode("utf-16-be"),  # 2 bytes for every character
    "ETen-B5-H": lambda ch: ch.encode("cp950"),  # Big5: 1 byte for ASCII, 2 for Chinese
}


@needs_sung
@pytest.mark.parametrize("cmap", list(CMAPS))
def test_predefined_cmap_with_embedded_program_is_found_and_edited(cmap, tmp_path):
    path = _cid_truetype_pdf(tmp_path / "in.pdf", cmap, CMAPS[cmap], LINE, "總5", indirect_descendants=True)
    doc = pymupdf.open(str(path))
    assert doc[0].get_text().strip() == LINE  # MuPDF itself reads it

    xref, res = _font_xref(doc)
    codec = load_codec(doc, xref, res)
    raw = b"".join(CMAPS[cmap](ch) for ch in LINE)
    codes = codec.codes(raw)
    assert len(codes) == len(LINE) and codec.encode(codes) == raw
    assert [codec.char_of(c) for c in codes] == list(LINE)
    # widths come from /W by CID, through the array object of /DescendantFonts
    two = codes[LINE.index("2")]
    assert codec.cid(two) != two or cmap.startswith("Uni")
    assert codec.width(two) < 700 and codec.width(codes[0]) > 900
    assert codec.code_for("總") is not None and codec.code_for("5") is not None
    assert codec.code_for("龘") is None  # not in the subset
    assert codec.is_word_space(32) == (cmap == "ETen-B5-H")  # Tw: single-byte code 32 only

    s = _session(path, tmp_path)
    try:
        matches, _ = s.find("21,950")
        assert [m.selection.text for m in matches] == ["21,950"]
        assert matches[0].selection.embedded and matches[0].selection.editable
        results, _ = s.replace_all([m.selection for m in matches], "21,595")
        assert results[0]["status"] == "ok" and results[0]["fallback_font"] == ""
        total, _ = s.find("合計金額")
        results, _ = s.replace_all([m.selection for m in total], "總計金額")
        assert results[0]["status"] == "ok" and results[0]["fallback_font"] == ""
        out = tmp_path / "out.pdf"
        s.save_as(out)
    finally:
        s.close()
    page = pymupdf.open(str(out))[0]
    assert page.get_text().strip() == "總計金額 NT$ 21,595 元"
    # "元" stays where it was: the new digits have the old ones' advances
    before = pymupdf.open(str(path))[0].search_for("元")[0]
    after = page.search_for("元")[0]
    assert abs(after.x0 - before.x0) < 0.2


@needs_sung
def test_word_spacing_follows_single_byte_spaces(tmp_path):
    """Tw moves the text after a single-byte space (ETen-B5-H): an edit before
    it keeps the following text in place."""
    path = _cid_truetype_pdf(tmp_path / "in.pdf", "ETen-B5-H", CMAPS["ETen-B5-H"], LINE, "")
    doc = pymupdf.open(str(path))
    cx = doc[0].get_contents()[0]
    doc.update_stream(cx, doc.xref_stream(cx).replace(b"40 80 Td", b"40 80 Td 3 Tw"))
    ed = PdfEditor(doc)
    before = doc[0].search_for("元")[0]
    a = Anchor(0, 0, LINE.index("N"), LINE.index("N") + 3, "NT$")
    assert ed.replace(a, "$NT").status.value == "ok"
    assert abs(doc[0].search_for("元")[0].x0 - before.x0) < 0.2


def test_cid_widths_kept_in_an_object_of_their_own_are_read(tmp_path):
    """Some producers write ``/W [ 0 45 0 R ]``: the widths of CIDs from 0 are an array
    object of its own. The reference was read as the numbers 0 45 0 (CIDs 0 to 45 with
    width 0), so an edit measured the text wrongly and pushed what follows off the page."""
    from reglyph_core.fonts.index import bundled_font_dir

    font = next(bundled_font_dir().glob("NotoSansCJKtc-Regular.otf"), None)
    if font is None:
        pytest.skip("the bundled Noto Sans CJK TC is not here")
    d = pymupdf.open()
    p = d.new_page(width=300, height=200)
    p.insert_font(fontname="noto", fontfile=str(font))
    p.insert_text((20, 60), "Total 4096", fontsize=12, fontname="noto")
    xref = next(f[0] for f in p.get_fonts(full=True) if f[1] == "cid" or f[2] == "Type0")
    before = load_codec(d, xref, "noto")
    dxref = int(d.xref_get_key(xref, "DescendantFonts")[1].strip("[] ").split()[0])
    t, w = d.xref_get_key(dxref, "W")
    if t == "xref":
        w = d.xref_object(int(w.split()[0]))
    assert w.startswith("[")
    # the same widths, written the other way: each run's array an object of its own
    import re

    def own(m):
        n = d.get_new_xref()
        d.update_object(n, m.group(0))
        return f" {n} 0 R "

    d.xref_set_key(dxref, "W", re.sub(r"\[[^\[\]]*\]", own, w[1:-1]).join("[]"))
    assert " R" in d.xref_get_key(dxref, "W")[1]
    after = load_codec(d, xref, "noto")
    assert after.widths == before.widths and before.widths
