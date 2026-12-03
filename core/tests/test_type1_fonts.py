"""Editing text set in Type 1 fonts: the non-embedded standard fonts and embedded CFF."""

import pymupdf
import pytest

from reglyph_core.document.pdf.editor import EditStatus, PdfEditor
from reglyph_core.document.pdf.font_codec import UnsupportedFont, load_codec


def make(fontname="tiro", text="Total 109,800 due"):
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 100), text, fontname=fontname, fontsize=14)
    return pymupdf.open("pdf", doc.tobytes())


def embed_cff(doc, encoding="/WinAnsiEncoding"):
    """Turn the page's standard font into an embedded Type1C font."""
    font = doc[0].get_fonts()[0][0]
    program = doc.get_new_xref()
    doc.update_object(program, "<</Subtype/Type1C>>")
    doc.update_stream(program, pymupdf.Font("tiro").buffer)
    desc = doc.get_new_xref()
    doc.update_object(desc, "<</Type/FontDescriptor/FontName/ABCDEF+NimbusRoman-Regular/Flags 32"
                            "/FontBBox[-168 -281 1000 924]/ItalicAngle 0/Ascent 683/Descent -217"
                            f"/CapHeight 662/StemV 80/FontFile3 {program} 0 R>>")
    widths = " ".join(str(round(pymupdf.Font("tiro").glyph_advance(c) * 1000)) for c in range(32, 127))
    enc = f"/Encoding{encoding}" if encoding else ""
    doc.update_object(font, "<</Type/Font/Subtype/Type1/BaseFont/ABCDEF+NimbusRoman-Regular"
                            f"/FirstChar 32/LastChar 126/Widths[{widths}]{enc}/FontDescriptor {desc} 0 R>>")
    return pymupdf.open("pdf", doc.tobytes())


def replace(doc, old, new):
    editor = PdfEditor(doc)
    model = editor.page_model(0)
    assert not model.problem, model.problem
    line = "".join(g.char for g in model.by_op[0])
    i = line.index(old)
    from reglyph_core.document.pdf.editor import Anchor

    return editor.replace(Anchor(0, 0, i, i + len(old), old), new)


@pytest.mark.parametrize("fontname", ["tiro", "tibi", "helv", "cour"])
def test_standard_font_text_is_edited_in_place(fontname):
    doc = make(fontname)
    before = doc[0].get_text("words")
    out = replace(doc, "109,800", "109,810")
    assert out.status == EditStatus.OK, out.message
    saved = pymupdf.open("pdf", doc.tobytes())
    assert saved[0].get_text().strip() == "Total 109,810 due"
    assert saved[0].get_fonts()[0][1] == "n/a"  # nothing was embedded
    assert saved[0].get_text("words")[-1][0] == pytest.approx(before[-1][0], abs=0.05)


@pytest.mark.parametrize("encoding", ["/WinAnsiEncoding", "", "/StandardEncoding"])
def test_embedded_cff_type1_is_edited(encoding):
    doc = embed_cff(make(), encoding)
    out = replace(doc, "109,800", "119,811")
    assert out.status == EditStatus.OK, out.message
    assert pymupdf.open("pdf", doc.tobytes())[0].get_text().strip() == "Total 119,811 due"


def test_standard_widths_match_the_renderer():
    doc = make()
    xref = doc[0].get_fonts()[0][0]
    codec = load_codec(doc, xref, "tiro")
    for ch in "0123456789Wi,. ":
        want = pymupdf.Font("tiro").glyph_advance(ord(ch)) * 1000
        assert codec.width(codec.code_for(ch)) == pytest.approx(want, abs=0.5)


def test_standard_encoding_quotes():
    doc = make()
    xref = doc[0].get_fonts()[0][0]
    doc.xref_set_key(xref, "Encoding", "null")
    codec = load_codec(doc, xref, "tiro")
    assert codec.to_unicode[39] == "’" and codec.to_unicode[96] == "‘"


def test_missing_character_is_reported():
    out = replace(make(), "109,800", "109,8一")
    assert out.status == EditStatus.MISSING_GLYPH
    assert out.missing == ["一"]


def test_other_non_embedded_type1_is_refused():
    doc = make()
    xref = doc[0].get_fonts()[0][0]
    doc.xref_set_key(xref, "BaseFont", "/Garamond")
    with pytest.raises(UnsupportedFont):
        load_codec(doc, xref, "tiro")
