"""The invisible text ReGlyph itself writes over a picture (render/text_layer.py) follows an
edit of the picture: its font has no letter shapes and only the characters it was made for,
and each word of it is drawn by itself."""

from __future__ import annotations

import pymupdf
import pytest

from reglyph_core.render.text_layer import Line, add_text_layer, column
from reglyph_core.session.edit_session import EditSession

ZH, EN, TEL = "藍色鉛筆附贈書套", "Total amount 21,950 NTD", "聯絡電話 0212345678"


def _quad(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def _line(text, x, y, w, h=16):
    n = len(text)
    return Line(text, _quad(x, y, x + w, y + h), [_quad(x + w * i / n, y, x + w * (i + 1) / n, y + h) for i in range(n)])


def _column(text, x, y, h, w=16):
    n = len(text)
    return column(text, _quad(x, y, x + w, y + h),
                  [_quad(x, y + h * i / n, x + w, y + h * (i + 1) / n) for i in range(n)])


@pytest.fixture
def session(tmp_path):
    d = pymupdf.open()
    p = d.new_page(width=595, height=400)
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 1190, 800))
    pix.clear_with(255)
    p.insert_image(p.rect, pixmap=pix)
    assert add_text_layer(d, p, [_line(ZH, 72, 100, 128), _line(EN, 72, 150, 230), _line(TEL, 72, 200, 160),
                                 _column("申請人應於期限內提出", 500, 60, 200)]) == 4
    d.save(tmp_path / "scan.pdf")
    s = EditSession(tmp_path / "scan.pdf", tmp_path / "work")
    yield s
    s.close()


def _edit(s, box, old, new, vertical=False):
    """What a picture edit does to the layer: found, then written as a replay writes it."""
    im = s.page_image(0)
    r = pymupdf.Rect(box)
    pts = [pymupdf.Point(p) * im.to_pixel for p in (r.tl, r.tr, r.br, r.bl)]
    rec = {"quad": [[p.x, p.y] for p in pts], "column": vertical}
    layer, note = s._text_layer_edit(0, im, rec, old, new)
    assert note == "" and layer, note
    return layer


def _write(s, layer):
    from reglyph_core.document.pdf.editor import Anchor, Layout

    for d in [*reversed(layer.get("also", ())), layer]:
        o = s.editor.replace(Anchor(0, d["op"], d["start"], d["end"], d["old"]), d["new"], Layout.ALIGN_LEFT,
                             allow_overflow=True)
        assert o.status == "ok", o


def _saved(s):
    return pymupdf.open(stream=s.doc.tobytes(garbage=3, deflate=True))[0]


@pytest.mark.parametrize("y,old,new,want", [
    (100, ZH, "藍色鉛筆附書套", "藍色鉛筆附書套"),  # characters the layer has
    (100, ZH, "紅色鉛筆附贈筆盒", "紅色鉛筆附贈筆盒"),  # and characters it does not
    (100, ZH, "藍色鉛筆附贈書套與橡皮擦𠀋", "藍色鉛筆附贈書套與橡皮擦𠀋"),  # longer
    (150, EN, "Total amount 38,640 USD", "Total amount 38,640 USD"),
    (150, EN, "Total amount 21,950 NTD due", "Total amount 21,950 NTD due"),
    (150, "Totalamount21,950NTD", "Totalamount22,950NTD", "Total amount 22,950 NTD"),  # read without the spaces
    (150, "Totalamount21,950NTD", "Totalamount21,96USD", "Total amount 21,96USD"),  # across two words
    # the layer was read a little otherwise than the line is now
    (150, "Total amount$21,950NTD", "Total amount$22,950NTD", "Total amount 22,950 NTD"),
    (150, "Total am0unt21,950 NTD.", "Total am0unt21,950 USD.", "Total amount 21,950 USD"),
    (100, "藍色鉛筆附贈書套。", "藍色鉛筆加贈書套。", "藍色鉛筆加贈書套"),
    (100, "藍色鈆筆附贈書套", "藍色鋼筆附贈書套", "藍色鋼筆附贈書套"),
    (200, "聯絡電話0212345678", "聯絡電話0987654321", "聯絡電話 0987654321"),
    (200, TEL, "聯絡手機 0212345678", "聯絡手機 0212345678"),
])
def test_an_edited_line_reads_as_the_picture_shows(session, y, old, new, want):
    _write(session, _edit(session, (72, y, 400, y + 16), old, new))
    page = _saved(session)
    lines = page.get_text().splitlines()
    assert want in [ln.strip() for ln in lines], lines
    others = {100: ZH, 150: EN, 200: TEL}
    del others[y]
    assert all(t in lines for t in others.values()), lines
    assert all(sp["type"] == 3 for sp in page.get_texttrace())  # still invisible
    assert min(page.get_pixmap().samples) == 255
    assert page.search_for(want) and all(r.y0 >= y - 2 and r.y1 <= y + 18 for r in page.search_for(want))


def test_an_edited_column_reads_as_the_picture_shows(session):
    old = "申請人應於期限內提出"
    new = "申請人須於三十日內提出"
    _write(session, _edit(session, (500, 60, 516, 260), old, new, vertical=True))
    page = _saved(session)
    assert new in page.get_text() and old not in page.get_text()
    (hit,) = page.search_for(new)
    assert 498 <= hit.x0 and hit.x1 <= 518 and hit.y0 >= 58


def test_a_longer_word_does_not_run_into_the_next(session):
    _write(session, _edit(session, (72, 150, 400, 166), EN, "Total amount 1,234,567,890 NTD"))
    page = _saved(session)
    assert "Total amount 1,234,567,890 NTD" in page.get_text()
    (long,), (after,) = page.search_for("1,234,567,890"), page.search_for("NTD")
    assert long.x1 <= after.x0 + 0.6


def test_edits_of_several_lines_share_one_font(session):
    for y, old, new in ((100, ZH, "紅色鉛筆附贈書套"), (200, TEL, "聯絡手機 0212345678")):
        _write(session, _edit(session, (72, y, 400, y + 16), old, new))
    text = _saved(session).get_text()
    assert "紅色鉛筆附贈書套" in text and "聯絡手機 0212345678" in text
    assert len({f[0] for f in session.doc[0].get_fonts(full=True)}) == 2  # the layer's own, and one for new text


def test_a_line_edited_twice_reads_as_the_last_edit(session):
    box = (72, 100, 400, 116)
    _write(session, _edit(session, box, ZH, "紅色鋼筆附贈書套"))
    _write(session, _edit(session, box, "紅色鋼筆附贈書套", "綠色毛筆附贈筆架"))
    lines = _saved(session).get_text().splitlines()
    assert "綠色毛筆附贈筆架" in lines and EN in lines and TEL in lines


def test_a_line_that_reads_something_else_is_left_alone_and_said_so(session):
    im = session.page_image(0)
    r = pymupdf.Rect(72, 200, 400, 216)
    pts = [pymupdf.Point(p) * im.to_pixel for p in (r.tl, r.tr, r.br, r.bl)]
    layer, note = session._text_layer_edit(0, im, {"quad": [[p.x, p.y] for p in pts]}, ZH, "紅色鉛筆附贈書套")
    assert layer is None and ZH in note


def test_a_column_changed_beside_a_misread_character(session):
    _write(session, _edit(session, (500, 60, 516, 260), "申請人應於期限内提出。", "申請人應於本月内提出。", vertical=True))
    assert "申請人應於本月內提出" in _saved(session).get_text()


def test_each_word_stays_where_the_picture_has_it(session):
    before = {w: _saved(session).search_for(w)[0] for w in ("21,950", "NTD")}
    _write(session, _edit(session, (72, 150, 400, 166), "Total amount$21,950 NTD", "Total amount$38,640 USD"))
    page = _saved(session)
    for old, new in (("21,950", "38,640"), ("NTD", "USD")):
        (hit,) = page.search_for(new)
        assert hit.x0 == pytest.approx(before[old].x0, abs=1) and hit.x1 == pytest.approx(before[old].x1, abs=1)
