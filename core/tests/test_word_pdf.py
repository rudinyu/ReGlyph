"""PDFs as Microsoft Word exports them (found on a real quotation): simple
TrueType subsets in WinAnsiEncoding without /ToUnicode, whose /Widths are 0 for
every character the document did not use, although the embedded program has
the glyphs. Editing must find the glyphs through the encoding, and give the
new glyphs their real width (a width of 0 drew digits on top of each other)."""

from __future__ import annotations

import io
import os
import tempfile
from pathlib import Path

import numpy as np
import pymupdf
import pytest

FONTS = Path(os.environ.get("REGLYPH_TEST_FONT_DIR", Path.home() / "Library" / "Fonts"))
SUNG = FONTS / "TW-Sung-98_1.ttf"
pytestmark = pytest.mark.skipif(not SUNG.exists(), reason="test font not installed")
USED = "NT$1,20 Total"  # characters the "Word" document uses; everything else gets width 0


def _word_like_pdf(path: Path) -> Path:
    from fontTools import subset
    from fontTools.ttLib import TTFont

    f = TTFont(str(SUNG))
    opts = subset.Options()
    opts.name_IDs, opts.notdef_outline = ["*"], True
    sub = subset.Subsetter(opts)
    sub.populate(unicodes=range(32, 127))  # the program keeps all of ASCII, as Word's do
    sub.subset(f)
    buf = io.BytesIO()
    f.save(buf)
    hmtx, cmap, upem = f["hmtx"].metrics, f.getBestCmap(), f["head"].unitsPerEm
    widths = [round(hmtx[cmap[c]][0] * 1000 / upem) if chr(c) in USED else 0 for c in range(32, 127)]

    doc = pymupdf.open()
    page = doc.new_page(width=300, height=100)
    ff = doc.get_new_xref()
    doc.update_object(ff, f"<< /Length1 {len(buf.getvalue())} >>")
    doc.update_stream(ff, buf.getvalue())
    fd = doc.get_new_xref()
    doc.update_object(fd, f"<< /Type /FontDescriptor /FontName /BCDFEE+TWSung /Flags 32 /FontBBox [0 -200 1000 900] "
                          f"/ItalicAngle 0 /Ascent 880 /Descent -120 /CapHeight 700 /StemV 80 /FontFile2 {ff} 0 R >>")
    font = doc.get_new_xref()
    doc.update_object(font, "<< /Type /Font /Subtype /TrueType /BaseFont /BCDFEE+TWSung /Encoding /WinAnsiEncoding "
                            f"/FirstChar 32 /LastChar 126 /Widths [{' '.join(map(str, widths))}] "
                            f"/FontDescriptor {fd} 0 R >>")
    doc.xref_set_key(page.xref, "Resources", f"<< /Font << /F2 {font} 0 R >> >>")
    content = b"BT /F2 12 Tf 1 0 0 1 150 50 Tm [(NT)-4($1,2)4(00,0)4(00)] TJ ET"
    cx = doc.get_new_xref()
    doc.update_object(cx, "<< >>")
    doc.update_stream(cx, content)
    doc.xref_set_key(page.xref, "Contents", f"{cx} 0 R")
    doc.save(str(path))
    return path


@pytest.fixture(scope="module")
def word_pdf(tmp_path_factory) -> Path:
    return _word_like_pdf(tmp_path_factory.mktemp("word") / "quote.pdf")


def test_glyphs_are_found_through_the_encoding(word_pdf):
    from reglyph_core.document.pdf.font_codec import load_codec

    doc = pymupdf.open(str(word_pdf))
    xref = next(f[0] for f in doc[0].get_fonts() if f[4] == "F2")
    c = load_codec(doc, xref, "F2")
    assert not c.to_unicode or all(len(v) == 1 for v in c.to_unicode.values())
    assert c.code_for("4") == 0x34 and c.code_for("9") == 0x39  # unused, but in the program
    assert c.width(0x34) == 0 and c.width_is_missing(0x34) and not c.width_is_missing(0x31)
    assert c.program_width(0x34) == pytest.approx(c.program_width(0x31), rel=0.05)  # tabular digits


def _render(page) -> np.ndarray:
    p = page.get_pixmap(dpi=200)
    return np.frombuffer(p.samples, np.uint8).reshape(p.h, p.w, p.n)


def test_new_digits_get_their_real_width(word_pdf):
    from reglyph_core.session.edit_session import EditSession

    s = EditSession(word_pdf, Path(tempfile.mkdtemp()))
    _render(s.editor.doc[0])  # fonts loaded (cached by MuPDF) before the edit, as in the app
    (m,), _ = s.find("NT$1,200,000")
    res, _ = s.commit(m.selection, "NT$1,450,000", "align_right")
    assert res["status"] == "ok"
    out = Path(tempfile.mkdtemp()) / "out.pdf"
    s.save_as(out)
    saved = pymupdf.open(str(out))
    assert saved[0].get_text().strip() == "NT$1,450,000"
    chars = [c for b in saved[0].get_text("rawdict")["blocks"] for ln in b["lines"] for sp in ln["spans"]
             for c in sp["chars"]]
    xs = [c["origin"][0] for c in chars]
    steps = np.diff(xs)
    assert steps.min() > 3.0  # no glyph drawn on top of the next (the 4 and 5 had width 0)
    assert abs(xs[-1] - next(c for b in pymupdf.open(str(word_pdf))[0].get_text("rawdict")["blocks"]
                             for ln in b["lines"] for sp in ln["spans"] for c in sp["chars"][-1:])["origin"][0]) < 0.3
    # the open document renders the same as the saved file (MuPDF's font cache is refreshed)
    assert np.array_equal(_render(s.editor.doc[0]), _render(saved[0]))
