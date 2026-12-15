"""Text inside annotations and form fields must not make the page's own text uneditable.

MuPDF's glyph trace holds the page content first and the text of annotations
and form fields after it. The editor used to refuse the whole page when the
counts differed ("text on this page is drawn in a way ReGlyph cannot edit yet").
"""

from __future__ import annotations

import pymupdf
import pytest

from reglyph_core.fonts.index import bundled_font_dir
from reglyph_core.session.edit_session import EditSession

FONT = bundled_font_dir() / "LiberationSans-Regular.ttf"
pytestmark = pytest.mark.skipif(not FONT.exists(), reason="bundled fonts not fetched")


def _page(doc):
    p = doc.new_page()
    p.insert_font("LS", str(FONT))
    p.insert_text((72, 72), "Hello world", fontname="LS")
    return p


def _freetext(p):
    p.add_freetext_annot((72, 100, 300, 140), "Note text here", fontname="helv")


def _widget(p):
    w = pymupdf.Widget()
    w.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
    w.rect = pymupdf.Rect(72, 150, 300, 180)
    w.field_name = "a"
    w.field_value = "Form value"
    p.add_widget(w)


def _stamp(p):
    p.add_stamp_annot(pymupdf.Rect(72, 200, 250, 250), stamp=0)


@pytest.mark.parametrize("add", [_freetext, _widget, _stamp], ids=["freetext", "form field", "stamp"])
def test_page_text_stays_editable_next_to_annotation_text(add, tmp_path):
    doc = pymupdf.open()
    add(_page(doc))
    src = tmp_path / "a.pdf"
    doc.save(src)
    s = EditSession(src, tmp_path / "work")
    sel = s.select(0, 80, 842 - 68, "word")  # user space: origin at the bottom left
    assert sel is not None and sel.editable, sel and sel.reason
    assert sel.text == "Hello"
    res, _ = s.commit(sel, "Holle")  # same letters, same width: nothing to overflow
    assert res["status"] == "ok"
    out = tmp_path / "out.pdf"
    s.save_as(out)
    with pymupdf.open(out) as d:
        text = d[0].get_text()
    assert "Holle world" in text


def test_a_page_whose_trace_does_not_start_with_its_own_text_is_still_refused(tmp_path):
    """Text in a Form XObject drawn before the page's own text, plus an annotation:
    the leading glyphs are not the page's, so nothing is guessed."""
    other = pymupdf.open()
    other.new_page().insert_text((72, 72), "XXXX", fontname="helv")
    doc = pymupdf.open()
    p = doc.new_page()
    p.show_pdf_page(p.rect, other, 0)
    p.insert_font("LS", str(FONT))
    p.insert_text((72, 120), "Hello world", fontname="LS")
    _freetext(p)
    src = tmp_path / "b.pdf"
    doc.save(src)
    s = EditSession(src, tmp_path / "work")
    sel = s.select(0, 80, 842 - 116, "word")
    assert sel is None or not sel.editable


@pytest.mark.parametrize("mode", [1, 2], ids=["outline only", "fill and stroke (fake bold)"])
def test_text_drawn_with_a_stroke_is_one_piece_of_text(mode, tmp_path):
    """Render mode 2 is reported by MuPDF as a fill span and a stroke span with the same
    glyphs; the doubled count used to refuse the whole page."""
    doc = pymupdf.open()
    p = doc.new_page()
    p.insert_font("LS", str(FONT))
    p.insert_text((72, 72), "Hello world", fontname="LS", render_mode=mode, border_width=0.5)
    src = tmp_path / "t.pdf"
    doc.save(src)
    s = EditSession(src, tmp_path / "work")
    assert [g.char for g in s.editor.page_model(0).glyphs] == list("Hello world")
    sel = s.select(0, 80, 842 - 68, "word")
    assert sel is not None and sel.editable and sel.text == "Hello"
    res, _ = s.commit(sel, "Holle")
    assert res["status"] == "ok"


def test_nothing_is_guessed_when_no_leading_glyph_can_be_checked(tmp_path, monkeypatch):
    """Codes without a Unicode mapping prove nothing: with none verified, the surplus
    glyphs are not taken for annotation text and the page stays refused."""
    from reglyph_core.document.pdf.editor import PdfEditor

    doc = pymupdf.open()
    p = _page(doc)
    _freetext(p)
    src = tmp_path / "c.pdf"
    doc.save(src)
    s = EditSession(src, tmp_path / "work")
    assert s.editor.page_model(0).problem is None  # sanity: verifiable, so editable
    s.editor.invalidate(0)
    real = PdfEditor.codec_for

    class NoUnicode:  # the real codec, minus its Unicode mapping
        def __init__(self, codec):
            self._codec = codec
            self.to_unicode = {}

        def char_of(self, code):
            return None

        def __getattr__(self, name):
            return getattr(self._codec, name)

    monkeypatch.setattr(PdfEditor, "codec_for", lambda self, pno, op: NoUnicode(real(self, pno, op)))
    assert s.editor.page_model(0).problem is not None
