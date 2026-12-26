"""A number edited in a PDF is written as the numbers above, below and around it are."""

from __future__ import annotations

import pymupdf
import pytest

from reglyph_core.session.edit_session import EditSession

SIZE = 11
HELV = pymupdf.Font("helv")


@pytest.fixture
def page(tmp_path):
    opened = []

    def go(*cells, turned=0):
        """A page with texts at (x, y): those with x < 0 end at -x."""
        path = tmp_path / f"n{len(opened)}.pdf"
        d = pymupdf.open()
        p = d.new_page(width=420, height=420)
        for x, y, text in cells:
            x = -x - HELV.text_length(text, SIZE) if x < 0 else x
            at = (x, y) if not turned else (y, 420 - x)
            p.insert_text(at, text, fontname="helv", fontsize=SIZE, rotate=turned)
        d.save(path)
        d.close()
        s = EditSession(path, tmp_path / f"w{len(opened)}")
        opened.append(s)
        return s

    yield go
    for s in opened:
        s.close()


def pick(s, text, mode="word"):
    for r in s.editor.runs(0):
        k = r.text.find(text)
        if k >= 0:
            b = r.glyphs[k].bbox
            x0, y0, x1, y1 = s._rect_to_user(0, b)
            return s.select(0, (x0 + x1) / 2, (y0 + y1) / 2, mode)
    raise AssertionError(text)


def edit(s, old, new):
    sel = pick(s, old)
    assert sel.text == old and sel.kind == "number"
    r, _ = s.commit(sel, new)
    assert r["status"] == "ok"
    return r["text"]


@pytest.mark.parametrize("turned", [0, 90])
def test_a_column_says_whether_thousands_are_separated(page, turned):
    amounts = [(-300, 60, "1,200"), (-300, 80, "980"), (-300, 100, "2,180")]
    assert edit(page(*amounts, turned=turned), "980", "1250") == "1,250"
    plain = [(-300, 60, "1200"), (-300, 80, "980"), (-300, 100, "2180")]
    assert edit(page(*plain, (-400, 60, "1,200.00"), turned=turned), "980", "1250") == "1250"


def test_amounts_go_by_the_page_and_bare_numbers_do_not(page):
    cells = [(50, 60, "Subtotal 1,200.00"), (50, 90, "Freight $980"), (50, 120, "Room 980 on floor 3")]
    s = page(*cells)
    assert edit(s, "$980", "1250") == "$1,250"
    sel = pick(s, "980 on")
    assert sel.text == "980" and s.commit(sel, "1250")[0]["text"] == "1250"


def test_a_page_of_decimal_commas(page):
    s = page((-300, 60, "1.234,56"), (-300, 80, "99,50"), (-300, 100, "2.345"))
    assert edit(s, "99,50", "1250") == "1.250,00"
    assert edit(s, "2.345", "12345") == "12.345"
    assert s.preview(pick(s, "1.234,56"), "2345.6", None, 1.0, s.work_dir)["text"] == "2.345,60"


def test_the_decimal_comma_stays_in_its_column(page):
    s = page((-300, 60, "1.234,56"), (-300, 80, "99,50"), (-300, 100, "12.345,00"))
    sel = pick(s, "99,50")
    assert sel.default_layout == "align_decimal"

    def comma(text):
        run = next(r for r in s.editor.runs(0) if r.text.strip() == text)
        return run.glyphs[run.text.index(",")].bbox[0]

    was = comma("99,50")
    r, _ = s.commit(sel, "4567,895")
    assert r["text"] == "4.567,895" and comma("4.567,895") == pytest.approx(was, abs=0.05)


def test_telephone_numbers_and_codes_keep_their_zeros(page):
    s = page((-300, 60, "1,200"), (-300, 80, "2,300"), (50, 100, "Tel 0912345678"), (50, 120, "No. AB-12345678"))
    for old, new in (("0912345678", "0987654321"), ("12345678", "00654321")):
        sel = pick(s, old)
        assert sel.text == old and s.commit(sel, new)[0]["text"] == new


def test_one_digit_of_a_number_is_only_a_digit(page):
    s = page((-300, 60, "1,200"), (-300, 80, "980"))
    sel = pick(s, "980", "char")
    assert sel.text == "9" and s.commit(sel, "1239")[0]["text"] == "1239"


def test_undo_brings_the_old_number_back(page):
    s = page((-300, 60, "1,200"), (-300, 80, "980"))
    assert edit(s, "980", "1250") == "1,250"
    s.undo()
    assert pick(s, "980").text == "980"
