"""The cells of ruled tables (ADR 0023), and text that grows in them."""

from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest

from reglyph_core.document.cells import page_cells
from reglyph_core.session.edit_session import EditSession

from .test_outline_text import SANS, drawn, record

SIZE = 11
HELV = pymupdf.Font("helv")
XS, YS = (60, 160, 260, 360), (100, 124, 148, 172)


def rules(p, xs=XS, ys=YS, how="line", **kw):
    if how == "box":
        for a, b in zip(xs, xs[1:]):
            for c, d in zip(ys, ys[1:]):
                p.draw_rect(pymupdf.Rect(a, c, b, d), width=0.5, **kw)
    elif how == "thin":  # as Word writes them
        for y in ys:
            p.draw_rect(pymupdf.Rect(xs[0], y - 0.25, xs[-1], y + 0.25), color=None, fill=(0, 0, 0), width=0)
        for x in xs:
            p.draw_rect(pymupdf.Rect(x - 0.25, ys[0], x + 0.25, ys[-1]), color=None, fill=(0, 0, 0), width=0)
    else:
        for y in ys:
            p.draw_line((xs[0], y), (xs[-1], y), width=0.5, **kw)
        for x in xs:
            p.draw_line((x, ys[0]), (x, ys[-1]), width=0.5, **kw)


def new_page(turned=0):
    d = pymupdf.open()
    p = d.new_page(width=420, height=300)
    if turned:
        p.set_rotation(turned)
    return d, p


def boxes(p, sure=True):
    return sorted(tuple(round(v) for v in c.box) for c in page_cells(p) if c.sure == sure)


# ---------------------------------------------------------------- finding them


@pytest.mark.parametrize("turned", [0, 90])
@pytest.mark.parametrize("how", ["line", "box", "thin"])
def test_each_box_of_a_ruled_table_is_a_cell(how, turned):
    d, p = new_page(turned)
    rules(p, how=how)
    p = d.load_page(0)
    assert boxes(p) == sorted((a, c, b, e) for a, b in zip(XS, XS[1:]) for c, e in zip(YS, YS[1:]))


def test_merged_cells_come_out_whole():
    _d, p = new_page()
    for y in YS:
        p.draw_line((60, y), (360, y))
    for x in (60, 360):
        p.draw_line((x, 100), (x, 172))
    p.draw_line((160, 124), (160, 172))  # the first row is one cell
    assert boxes(p) == [(60, 100, 360, 124), (60, 124, 160, 148), (60, 148, 160, 172),
                        (160, 124, 360, 148), (160, 148, 360, 172)]


def test_the_grid_of_a_chart_is_no_table():
    for behind in (True, False):
        _d, p = new_page()
        bars = [pymupdf.Rect(70 + 50 * i, top, 95 + 50 * i, 220) for i, top in enumerate((120, 150, 90, 180))]
        if not behind:
            for b in bars:
                p.draw_rect(b, color=None, fill=(0.2, 0.4, 0.7), width=0)
        for y in (80, 115, 150, 185, 220):
            p.draw_line((60, y), (280, y), width=0.4)
        for x in (60, 280):
            p.draw_line((x, 80), (x, 220), width=0.4)
        if behind:
            for b in bars:
                p.draw_rect(b, color=None, fill=(0.2, 0.4, 0.7), width=0)
        assert boxes(p) == []


def test_a_shaded_heading_is_still_a_row_of_cells():
    _d, p = new_page()
    p.draw_rect(pymupdf.Rect(60, 100, 360, 124), color=None, fill=(0.8, 0.85, 0.9), width=0)
    rules(p)
    assert len(boxes(p)) == 9


def test_a_frame_an_underline_and_a_tick_box_are_none():
    _d, p = new_page()
    p.draw_rect(pymupdf.Rect(60, 100, 300, 180))
    p.draw_line((60, 220), (300, 220))
    p.draw_rect(pymupdf.Rect(60, 240, 69, 249))
    assert boxes(p) == []


def test_text_over_a_side_makes_the_cell_uncertain():
    _d, p = new_page()
    rules(p)
    p.insert_text((130, 116), "goes over the line", fontsize=SIZE)
    assert len(boxes(p)) == 7
    assert boxes(p, sure=False) == [(60, 100, 160, 124), (160, 100, 260, 124)]


# ---------------------------------------------------------------- editing in them


@pytest.fixture
def table(tmp_path):
    opened = []

    def go(*texts, turned=0, ruled=True, ys=YS):
        path = tmp_path / f"t{len(opened)}.pdf"
        d, p = new_page(turned)
        if ruled:
            rules(p, ys=ys)
        for x, y, text in texts:
            p.insert_text((x, y), text, fontname="helv", fontsize=SIZE)
        d.save(path)
        d.close()
        s = EditSession(path, tmp_path / f"w{len(opened)}")
        opened.append(s)
        return s

    yield go
    for s in opened:
        s.close()


def pick(s, text, mode="line"):
    for r in s.editor.runs(0):
        k = r.text.find(text)
        if k >= 0:
            x0, y0, x1, y1 = s._rect_to_user(0, r.glyphs[k].bbox)
            return s.select(0, (x0 + x1) / 2, (y0 + y1) / 2, mode)
    raise AssertionError(text)


def reach(s, text):
    """Where a text starts and ends on the page."""
    r = next(r for r in s.editor.runs(0) if text in r.text)
    k = r.text.find(text)
    return r.glyphs[k].bbox[0], r.glyphs[k + len(text) - 1].bbox[2]


LONG = "A much longer name than this"


@pytest.mark.parametrize("turned", [0, 90, 180])
def test_text_does_not_grow_over_the_side_of_its_cell(table, tmp_path, turned):
    s = table((64, 116, "Bolt"), turned=turned)
    r, _ = s.commit(pick(s, "Bolt"), LONG)
    assert r["status"] == "overflow" and r["in_cell"] and "side of its table cell" in r["detail"]
    assert 0 < r["room_pt"] < 100
    p = s.preview(pick(s, "Bolt"), LONG, None, 2.0, tmp_path)
    assert p["status"] == "overflow" and "file" not in p
    r, _ = s.commit(pick(s, "Bolt"), "Bolt, long one")  # as long as there is room
    assert r["status"] == "ok" and not r["in_cell"]


def test_without_rules_only_text_is_in_the_way(table):
    s = table((64, 116, "Bolt"), ruled=False)
    assert s.commit(pick(s, "Bolt"), LONG)[0]["status"] == "ok"


def test_the_user_can_let_it_go_over(table, tmp_path):
    s = table((64, 116, "Bolt"))
    r, _ = s.commit(pick(s, "Bolt"), LONG, allow_overflow=True)
    assert r["status"] == "ok" and reach(s, LONG)[1] > 160
    # and a project keeps it, as it keeps what was made before cells were looked for
    _m, records = EditSession.read_project(Path(s.save_project(tmp_path / "p")))
    t = EditSession(s.source, tmp_path / "again")
    try:
        t.load_records([type(r)(**{**r.__dict__, "allow_overflow": False}) for r in records])
        assert reach(t, LONG)[1] > 160
    finally:
        t.close()


def test_centred_text_stays_centred(table):
    w = HELV.text_length("Unit", SIZE)
    s = table((160 + (100 - w) / 2, 116, "Unit"))
    r, _ = s.commit(pick(s, "Unit"), "Unit price in euro")
    assert (r["status"], r["layout"]) == ("ok", "align_center")
    a, b = reach(s, "Unit price in euro")
    assert abs((a - 160) - (260 - b)) < 0.5


def test_text_at_the_right_of_its_cell_stays_there(table):
    w = HELV.text_length("Name", SIZE)
    s = table((256 - w, 116, "Name"))
    r, _ = s.commit(pick(s, "Name"), "Longer name")
    assert (r["status"], r["layout"]) == ("ok", "align_right")
    assert abs(reach(s, "Longer name")[1] - 256) < 0.5


def test_a_number_grows_to_the_left_up_to_the_side(table):
    w = HELV.text_length("980.00", SIZE)
    s = table((256 - w, 116, "980.00"))
    r, _ = s.commit(pick(s, "980.00", "word"), "1234567.00")
    assert r["status"] == "ok" and reach(s, r["text"])[0] > 160
    r, _ = s.commit(pick(s, r["text"], "word"), "12345678901234567.00")
    assert r["status"] == "overflow"


def test_wrapped_text_stays_above_the_lower_side(table):
    s = table((64, 114, "Bolt"))
    r, _ = s.commit(pick(s, "Bolt"), LONG, style={"box_width_pt": 90})
    assert (r["status"], r["overflow_axis"], r["in_cell"]) == ("overflow", "y", True)
    s = table((64, 114, "Bolt"), ys=(100, 160, 184, 208))
    r, _ = s.commit(pick(s, "Bolt"), LONG, style={"box_width_pt": 90})
    assert r["status"] == "ok" and r["lines"] == 2


def test_larger_text_stays_in_its_cell(table):
    s = table((64, 116, "A longer name"))
    r, _ = s.commit(pick(s, "A longer name"), "A longer name", style={"width": 1.6})
    assert r["status"] == "overflow" and r["in_cell"]


def test_the_text_after_it_is_not_pushed_out_of_the_cell(table):
    w = HELV.text_length("Bolt ", SIZE)
    s = table((64, 116, "Bolt"), (64 + w, 116, "M6 x 20 mm"))
    sel = pick(s, "Bolt", "word")
    assert sel.text == "Bolt"
    r, _ = s.commit(sel, "Bolts", style={"push": True})
    assert r["status"] == "ok" and r["pushed_pt"] > 0
    r, _ = s.commit(pick(s, "Bolts", "word"), "Hexagon bolts", style={"push": True})
    assert r["status"] == "overflow" and r["in_cell"]


def test_moved_text_is_held_by_the_cell_it_is_put_in(table):
    s = table((64, 116, "Bolt"))
    r, _ = s.commit(pick(s, "Bolt"), "Bolt", style={"dx_pt": 100})
    assert r["status"] == "ok"
    s = table((64, 116, "Bolt"))
    r, _ = s.commit(pick(s, "Bolt"), LONG, style={"dx_pt": 100})
    assert r["status"] == "overflow" and r["in_cell"]


def test_replace_all_reports_what_does_not_fit(table):
    s = table((64, 116, "Bolt"), (164, 140, "Bolt"), (64, 240, "Bolt"))
    found = [m.selection for m in s.find("Bolt")[0]]
    results, _ = s.replace_all(found, LONG)
    assert sorted(r["status"] for r in results) == ["ok", "overflow", "overflow"]


@pytest.mark.skipif(not SANS.exists(), reason="test font missing")
def test_text_drawn_as_shapes_stays_in_its_cell(tmp_path):
    d, p = new_page()
    content, chars = drawn("AB12", x=70, y=180, size=14)
    d.close()
    d = pymupdf.open()
    p = d.new_page(width=420, height=300)
    rules(p)
    xref = d.get_new_xref()
    d.update_object(xref, "<<>>")
    d.update_stream(xref, content.encode())
    old = p.get_contents()
    d.xref_set_key(p.xref, "Contents", "[" + " ".join(f"{x} 0 R" for x in [*old, xref]) + "]")
    d.save(tmp_path / "shapes.pdf")
    s = EditSession(tmp_path / "shapes.pdf", tmp_path / "w")
    try:
        rec = record(chars)
        r, _ = s.outline_commit(0, rec, "AB12", "AB12AB12AB12AB12", None, False, None)
        assert r["status"] == "overflow"
        r = s.outline_preview(0, rec, "AB12", "AB12AB12AB12AB12", None, False, None, tmp_path)
        assert r["status"] == "overflow" and r["in_cell"]
        r, _ = s.outline_commit(0, rec, "AB12", "AB1212", None, False, None)
        assert r["status"] == "ok"
    finally:
        s.close()
