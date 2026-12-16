"""Text the glyph trace holds and the page's own streams do not, or holds twice.

Text inside a Form XObject (a filled-in field, a watermark, a letterhead) used
to make the whole page uneditable; it is now text of the page. What cannot be
told apart is refused by itself, not with the page. Until then so did resizing or wrapping fake-bold text (0.1.26): the edit
splits the text object, whose fill and stroke spans were then counted twice.
"""

from __future__ import annotations

import pymupdf
import pytest

from reglyph_core.document.pdf.editor import NOT_PAGE_TEXT, PdfEditor, _drawn_spans
from reglyph_core.fonts.index import bundled_font_dir
from reglyph_core.session.edit_session import EditSession

FONT = bundled_font_dir() / "LiberationSans-Regular.ttf"
OWN = b"BT /F1 12 Tf 50 700 Td (Hello page) Tj ET "
AFTER = b"BT /F1 12 Tf 50 600 Td (after) Tj ET "
DRAW = b"q /Im1 Do Q "
MARK = b"BT /F1 12 Tf 50 650 Td (Watermark) Tj ET "


def _pdf(path, body: bytes, form: bytes = MARK, inner: bytes | None = None, annot: bool = False,
         keys: str = "", pages: int = 1, more: str = ""):
    """A page in a built-in font that draws ``form`` as /Im1 (and, in it, ``inner`` as /In)."""
    doc = pymupdf.open()
    p = doc.new_page()
    p.insert_text((50, 50), "x")
    font = f"/Font<</F1 {p.get_fonts()[0][0]} 0 R>>"

    def add(data: bytes, res: str = "", keys: str = "") -> int:
        x = doc.get_new_xref()
        doc.update_object(x, f"<</Type/XObject/Subtype/Form/BBox[0 0 600 850]/Resources<<{font}{res}>>{keys}>>")
        doc.update_stream(x, data)
        return x

    if inner is not None:
        more += f"/XObject<</In {add(inner)} 0 R>>"
    x = add(form, more, keys)
    doc.xref_set_key(p.xref, "Resources", f"<<{font}/XObject<</Im1 {x} 0 R>>>>")
    doc.update_stream(p.get_contents()[0], body)
    if annot:
        p.add_freetext_annot((72, 300, 300, 340), "Note text here", fontname="helv")
    for _ in range(pages - 1):
        q = doc.new_page()
        q.insert_text((50, 50), "x")
        doc.xref_set_key(q.xref, "Resources", f"<<{font}/XObject<</Im1 {x} 0 R>>>>")
        doc.update_stream(q.get_contents()[0], body)
    doc.save(path)
    doc.close()


CASES = {
    "after the text": dict(body=OWN + AFTER + DRAW),
    "before the text": dict(body=DRAW + OWN + AFTER),
    "between": dict(body=OWN + DRAW + AFTER),
    "drawn twice": dict(body=DRAW + OWN + b"q 1 0 0 1 0 -99 cm /Im1 Do Q " + AFTER),
    "nested": dict(body=OWN + DRAW + AFTER, form=MARK + b"q /In Do Q", inner=b"BT /F1 9 Tf 50 500 Td (deep) Tj ET"),
    "fake bold": dict(body=OWN + DRAW + AFTER, form=b"2 Tr " + MARK),
    "with an annotation": dict(body=DRAW + OWN + AFTER, annot=True),
}


def _words(s, *, y=(700, 600)):
    for yy, old, new in zip(y, ("Hello", "after"), ("Holle", "refta")):
        sel = s.select(0, 55, yy + 3, "word")
        assert sel is not None and sel.editable and sel.text == old
        assert s.commit(sel, new)[0]["status"] == "ok"


def _pixels(path, pno=0):
    with pymupdf.open(path) as d:
        return d[pno].get_pixmap(dpi=144).samples


@pytest.mark.parametrize("case", CASES.values(), ids=CASES.keys())
def test_text_of_a_form_is_text_of_the_page(case, tmp_path):
    src, out = tmp_path / "a.pdf", tmp_path / "out.pdf"
    _pdf(src, **case)
    s = EditSession(src, tmp_path / "work")
    assert s.editor.page_model(0).problem is None
    _words(s)
    sel = s.select(0, 55, 653, "word")
    assert sel is not None and sel.editable and sel.text == "Watermark"
    assert s.commit(sel, "Waterworks", allow_overflow=True)[0]["status"] == "ok"
    s.save_as(out)
    with pymupdf.open(out) as d:
        text = d[0].get_text()
    assert "Holle page" in text and "refta" in text and "Waterworks" in text
    for _ in range(3):
        s.undo()
    s.save_as(tmp_path / "undone.pdf")
    assert _pixels(tmp_path / "undone.pdf") == _pixels(src)


def test_a_form_other_pages_draw_changes_on_this_page_only(tmp_path):
    src, out = tmp_path / "a.pdf", tmp_path / "out.pdf"
    _pdf(src, OWN + DRAW + AFTER, pages=2)
    s = EditSession(src, tmp_path / "work")
    assert s.commit(s.select(0, 55, 653, "word"), "Watermelon", allow_overflow=True)[0]["status"] == "ok"
    s.save_as(out)
    with pymupdf.open(out) as d:
        assert "Watermelon" in d[0].get_text() and "Watermark" in d[1].get_text()


def test_a_form_drawn_twice_is_two_texts(tmp_path):
    src = tmp_path / "a.pdf"
    _pdf(src, **CASES["drawn twice"])
    s = EditSession(src, tmp_path / "work")
    assert s.commit(s.select(0, 55, 653, "word"), "Watermelon", allow_overflow=True)[0]["status"] == "ok"
    assert s.select(0, 55, 554, "word").text == "Watermark"


def test_matrix_and_box_of_a_form_are_kept(tmp_path):
    src = tmp_path / "a.pdf"
    _pdf(src, OWN + b"q .5 0 0 .5 20 100 cm /Im1 Do Q " + AFTER, keys="/Matrix[0 1 -1 0 600 10]")
    s = EditSession(src, tmp_path / "work")
    m = s.editor.page_model(0)
    assert m.problem is None and "Watermark" in "".join(g.char for g in m.glyphs) and not m.locked
    _words(s)


def test_a_form_that_cannot_be_part_of_the_page_is_refused_alone(tmp_path):
    """Optional content stays a form: its text says why, the page's own is edited."""
    src = tmp_path / "a.pdf"
    _pdf(src, OWN + DRAW + AFTER, keys="/OC<</Type/OCMD>>")
    s = EditSession(src, tmp_path / "work")
    sel = s.select(0, 55, 653, "word")
    assert sel is not None and not sel.editable and sel.reason == NOT_PAGE_TEXT
    assert s.select(0, 400, 400, "word") is None
    _words(s)


def test_a_page_that_would_look_different_is_put_back(tmp_path, monkeypatch):
    from reglyph_core.document.pdf import forms

    src = tmp_path / "a.pdf"
    _pdf(src, OWN + DRAW + AFTER)
    monkeypatch.setattr(forms, "_same", lambda a, b: False)
    s = EditSession(src, tmp_path / "work")
    with pymupdf.open(src) as d:
        assert s.doc[0].read_contents() == d[0].read_contents()
    _words(s)  # and its own text is still edited


def test_a_font_that_cannot_be_read_locks_its_own_text_only(tmp_path, monkeypatch):
    from reglyph_core.document.pdf.font_codec import UnsupportedFont

    src = tmp_path / "a.pdf"
    _pdf(src, OWN + b"BT /F1 13 Tf 50 650 Td (locked) Tj ET " + AFTER)
    real = PdfEditor.codec_for

    def codec_for(self, pno, op):
        if op.state.size == 13:
            raise UnsupportedFont("no such font")
        return real(self, pno, op)

    monkeypatch.setattr(PdfEditor, "codec_for", codec_for)
    s = EditSession(src, tmp_path / "work")
    sel = s.select(0, 55, 653, "word")
    assert sel is not None and not sel.editable and sel.reason == "no such font"
    _words(s)
    matches, _ = s.find("refta")
    assert len(matches) == 1


def test_text_objects_are_the_visible_pieces_of_text(tmp_path):
    src = tmp_path / "a.pdf"
    _pdf(src, OWN + b"BT /F1 12 Tf 50 620 Td (   ) Tj 3 Tr (unseen) Tj 0 Tr ET " + DRAW + AFTER)
    s = EditSession(src, tmp_path / "work")
    found = s.text_objects(0)
    assert [ok for _, ok in found] == [True, True, True]
    for (x0, y0, x1, y1), text in zip((r for r, _ in found), ("Hello page", "Watermark", "after")):
        sel = s.select(0, x0 + 2, (y0 + y1) / 2, "line")
        assert sel.text == text and x1 > x0


def test_finding_the_glyphs_leaves_the_page_as_it_was(tmp_path):
    src = tmp_path / "a.pdf"
    _pdf(src, OWN + b'1 2 (quoted) " ' + AFTER, annot=True)
    s = EditSession(src, tmp_path / "work")
    before = s.doc[0].read_contents()
    m = s.editor.page_model(0)
    assert m.problem is None and "".join(g.char for g in m.glyphs) == "Hello pagequotedafter"
    assert "".join(g.char for g, *_ in m.locked).startswith("Note")
    assert s.doc[0].read_contents() == before


@pytest.mark.skipif(not FONT.exists(), reason="bundled fonts not fetched")
@pytest.mark.parametrize("style", [{"width": 1.5}, {"width": 0.7, "height": 0.7}, {"box_width_pt": 40}],
                         ids=["wider", "smaller", "wrapped"])
def test_fake_bold_text_stays_editable_after_a_styled_edit(style, tmp_path):
    doc = pymupdf.open()
    p = doc.new_page()
    p.insert_font("LS", str(FONT))
    for y in (72, 200):
        p.insert_text((72, y), "Amount 12345 total", fontname="LS", fontsize=12, render_mode=2, border_width=0.03)
    src = tmp_path / "a.pdf"
    doc.save(src)
    s = EditSession(src, tmp_path / "work")
    sel = s.select(0, 125, 842 - 68, "word")
    assert sel is not None and sel.text == "12345"
    assert s.commit(sel, "98765", allow_overflow=True, style=style)[0]["status"] == "ok"
    assert s.editor.page_model(0).problem is None
    sel = s.select(0, 80, 842 - 196, "word")
    assert sel is not None and sel.editable and sel.text == "Amount"
    out = tmp_path / "out.pdf"
    s.save_as(out)
    assert EditSession(out, tmp_path / "again").editor.page_model(0).problem is None


def test_stroke_spans_are_dropped_only_after_their_own_fills():
    def span(kind, text, x=0.0):
        return {"type": kind, "chars": [(ord(c), 0, (x + i, 0.0)) for i, c in enumerate(text)]}

    def kept(*trace):
        return [i for i, _ in _drawn_spans(list(trace))]

    assert kept(span(0, "a"), span(0, "b"), span(1, "a"), span(1, "b")) == [0, 1]
    assert kept(span(0, "z"), span(0, "a"), span(1, "a"), span(1, "q")) == [0, 1, 3]
    assert kept(span(0, "a"), span(0, "a"), span(1, "a"), span(1, "a")) == [0, 1]
    assert kept(span(0, "a"), span(1, "b")) == [0, 1]
    assert kept(span(1, "a"), span(1, "a")) == [0, 1]
