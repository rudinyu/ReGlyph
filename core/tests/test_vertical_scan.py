"""Vertical Chinese in scans (ADR 0022): columns are found, read, searched and copied."""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pymupdf
import pytest

from reglyph_core.ocr import columns
from reglyph_core.ocr.columns import Grid
from reglyph_core.ocr.models import find_models

from .test_delete_line import _client
from .test_raster_phase6 import ok, write_png

ROOT = Path(__file__).parents[2]
SERIF = ROOT / "fonts" / "bundled" / "NotoSerifCJKtc-Regular.otf"
reads = pytest.mark.skipif(not SERIF.exists() or find_models() is None, reason="needs the OCR models and bundled fonts")

DPI, SIZE = 200, 40
TITLE = "戶籍登記申請書"
COLUMNS = ["一、申請人姓名與地址，應與國民身分證相同。", "二、委託他人辦理者「委託書」應由本人簽名；", "三、本所收件後三日內核發戶籍謄本"]


def box(x0, y0, x1, y1):
    return np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], np.float32)


# ------------------------------------------------------------------ geometry

def test_corners_of_a_long_tilted_column_are_told_by_height():
    # 40 wide, 1200 long, its feet 60 px to the right: further than it is wide
    q = np.array([[100, 100], [140, 98], [200, 1298], [160, 1300]], np.float32)
    assert np.allclose(columns.order_tall(q[[2, 0, 3, 1]]), q)


def test_pieces_of_one_column_are_joined_and_neighbours_are_not():
    a = [box(200, 100, 240, 400), box(202, 430, 238, 640), box(201, 670, 239, 708)]  # the last a lone character
    b = [box(120, 100, 160, 500)]
    out = columns.join_pieces([*a, *b])
    assert len(out) == 2
    joined = next(q for q in out if q[:, 0].max() > 170)
    assert joined[:, 1].min() < 102 and joined[:, 1].max() > 706


def test_boxes_of_horizontal_text_are_left_alone():
    rows = [box(100, 100 + 60 * i, 500, 140 + 60 * i) for i in range(4)] + [box(600, 100, 640, 140)]
    assert [id(q) for q in columns.join_pieces(rows)] == [id(q) for q in rows]
    # ... also with a tall box above them (a rule, a label at the side)
    tall = box(110, 0, 125, 90)
    assert len(columns.join_pieces([*rows, tall])) == len(rows) + 1


def test_columns_are_read_right_to_left_after_the_title_above_them():
    from reglyph_core.ocr.pipeline import reading_order

    title, foot = box(100, 20, 500, 60), box(100, 900, 500, 940)
    cols = [box(x, 100, x + 40, 800) for x in (100, 200, 300)]
    assert [int(q[0][0]) for q in reading_order([foot, *cols, title])] == [100, 300, 200, 100, 100]


def test_the_cells_of_a_column_are_found_between_its_characters():
    crop = np.full((500, 50, 3), 255, np.uint8)
    for k in range(10):
        crop[8 + 48 * k:8 + 48 * k + 38, 5:45] = 20
    g = columns.find_grid(crop)
    assert g.clear and g.count == 10
    assert abs(g.pitch - 48) < 1
    assert all(g.cell(k)[0] <= 9 + 48 * k and g.cell(k)[1] >= 45 + 48 * k for k in range(10))


# ------------------------------------------------------------------ two readings of a column

GRID = Grid(0.0, 10.0, 5, True)
INK = np.ones((50, 10), bool)


def down(text):
    return [(c, 10.0 * i, 10.0 * i + 10, 0.9, None) for i, c in enumerate(text) if c != " "]


def upright(text, conf=0.9):
    return [(c, i + 0.5, conf) for i, c in enumerate(text) if c != " "]


def text_of(got):
    return "".join(c for c, *_ in got)


def test_what_one_reading_missed_comes_from_the_other_and_is_marked():
    got = columns.merge(down(" 申請人 "), upright("一申請人。"), GRID, INK)
    assert text_of(got) == "一申請人。"
    assert [flagged for *_, flagged, _alts in got] == [True, False, False, False, True]
    assert got[0][3] < 0.8


def test_an_empty_cell_gets_no_character():
    ink = INK.copy()
    ink[40:] = False
    assert text_of(columns.merge(down("甲申請人 "), upright("甲申請人。"), GRID, ink)) == "甲申請人"


def test_a_turned_stroke_is_the_numeral_and_marks_are_written_the_usual_way():
    assert text_of(columns.merge(down("|申請人︒"), upright("一申請人 "), GRID, INK)) == "一申請人。"


def test_half_a_bracket_is_completed_only_where_one_cell_is_left():
    assert text_of(columns.merge(down("「本人 甲"), upright(" 本人 甲"), GRID, INK)) == "「本人」甲"
    assert text_of(columns.merge(down(" 本人）甲"), upright(" 本人 甲"), GRID, INK)) == "（本人）甲"
    assert text_of(columns.merge(down("「本人  "), upright(" 本人  "), GRID, INK)) == "「本人"  # which of the two?
    assert text_of(columns.merge(down("「本人」 "), upright(" 本人  "), GRID, INK)) == "「本人」"


def test_text_lying_on_its_side_is_no_vertical_writing():
    # turned it reads well; its cells, upright, are other characters or none
    assert columns.merge(down("申請人姓名"), upright("王田口一 "), GRID, INK) is None
    assert columns.merge(down("12345"), upright("12345"), GRID, INK) is None


# ------------------------------------------------------------------ a page through the app's requests

@pytest.fixture(scope="module")
def page(tmp_path_factory):
    """A title over three columns, as a scanned PDF; and each column's cells (pt, y down)."""
    sys.path.insert(0, str(ROOT / "tools" / "gen_testset"))
    try:
        from gen_vertical import degrade, draw_column
    finally:
        sys.path.pop(0)
    import random

    import cv2

    from reglyph_core.render.text_renderer import FaceRef, RenderParams, composite, render

    tmp = tmp_path_factory.mktemp("vertical")
    img = np.full((1250, 900, 3), 255, np.uint8)
    p = RenderParams(FaceRef(str(SERIF), 0), SIZE)
    img = composite(img, render(TITLE, p), p, (300, 110))
    gray, cells = img[:, :, 0].astype(np.float32), []
    for i, t in enumerate(COLUMNS):
        cells.append(draw_column(gray, (SERIF, 0), t, SIZE, 720 - 90 * i, 200))
    out = degrade(gray, random.Random(3), DPI, 0.0)
    png = write_png(tmp / "page.png", cv2.cvtColor(out, cv2.COLOR_GRAY2BGR))
    d = pymupdf.open()
    k = 72 / DPI
    pg = d.new_page(width=900 * k, height=1250 * k)
    pg.insert_image(pg.rect, filename=str(png))
    d.save(tmp / "page.pdf")
    return tmp / "page.pdf", png, [[[v * k for v in c] for c in col] for col in cells], 1250 * k


def middle(cell, height):
    return (cell[0] + cell[2]) / 2, height - (cell[1] + cell[3]) / 2


@reads
def test_a_scan_with_columns_through_click_search_correction_and_refused_edits(tmp_path, page):
    pdf, _png, cells, H = page
    c = _client(tmp_path)
    try:
        doc = ok(c.call("session.open", path=str(pdf)))["doc_id"]
        # a click on one character, before the page was read: the whole column
        x, y = middle(cells[1][9], H)
        r = ok(c.call("ocr.at", doc_id=doc, page=0, x=x, y=y, timeout=300))
        assert (r["reason"], r["line"]["text"], r["line"]["orientation"]) == ("ok", COLUMNS[1], 90)
        # each character's box is on its cell
        for ch, cell in zip(r["line"]["chars"], cells[1], strict=True):
            ys = [p[1] for p in ch["quad"]]
            assert min(ys) < middle(cell, H)[1] < max(ys)

        lines = ok(c.call("ocr.page", doc_id=doc, page=0, timeout=300))["lines"]
        assert [ln["text"] for ln in lines] == [TITLE, *COLUMNS]
        # beside a column, but not between it and the next
        r = ok(c.call("ocr.at", doc_id=doc, page=0, x=x + 0.6 * SIZE * 72 / DPI, y=y))
        assert r["cached"] and r["line"]["text"] == COLUMNS[1]

        m = ok(c.call("ocr.find", doc_id=doc, query="戶籍謄本", timeout=300))["matches"]
        assert len(m) == 1 and m[0]["line"]["text"] == COLUMNS[2]
        x0, y0, x1, y1 = m[0]["rect"]
        want = cells[2][COLUMNS[2].index("戶籍謄本"):]
        assert abs(y1 - (H - want[0][1])) < 3 and abs(y0 - (H - want[3][3])) < 3
        assert abs(x0 - want[0][0]) < 3 and abs(x1 - want[0][2]) < 3

        # not edited yet, and said so
        line = lines[2]
        why = "vertical text in a picture cannot be edited yet"
        r = ok(c.call("raster.check", doc_id=doc, page=0, line=line))
        assert (r["editable"], r["reason"]) == (False, why)
        for method in ("raster.preview", "raster.commit"):
            r = c.call(method, doc_id=doc, page=0, line=line, text=line["text"][:-1], timeout=300)
            assert r["error"]["message"] == why
        r = ok(c.call("raster.replace_all", doc_id=doc, text="謄本", dry_run=False, timeout=300,
                      matches=[{k: m[0][k] for k in ("page", "line", "start", "end", "uncertain")}]))
        assert [x["status"] for x in r["results"]] == ["vertical"] and r["changes"] is None

        # a corrected reading keeps its characters one below the other
        right = COLUMNS[1].replace("他人", "代理人")
        new = ok(c.call("ocr.correct", doc_id=doc, page=0, line=line, text=right, timeout=300))["line"]
        tops = [ch["quad"][0][1] for ch in new["chars"]]
        assert new["text"] == right and tops == sorted(tops, reverse=True)
        assert all(q[1][0] > q[0][0] and q[3][1] < q[0][1] for q in (ch["quad"] for ch in new["chars"]))
    finally:
        c.close()


@reads
def test_an_image_saved_as_pdf_can_be_searched_down_its_columns(tmp_path, page):
    _pdf, png, cells, _H = page
    c = _client(tmp_path)
    try:
        doc = ok(c.call("session.open", path=str(png)))["doc_id"]
        out = tmp_path / "out.pdf"
        ok(c.call("session.save_as", doc_id=doc, path=str(out), text_layer="read", timeout=300))
        with pymupdf.open(out) as d:
            k = d[0].rect.width / (900 * 72 / DPI)
            hits = d[0].search_for("戶籍謄本")
            assert len(hits) == 1
            want = cells[2][COLUMNS[2].index("戶籍謄本"):]
            r = pymupdf.Rect(want[0][0], want[0][1], want[3][2], want[3][3]) * k
            assert (hits[0] & r).get_area() > 0.7 * r.get_area()
            assert COLUMNS[0] in d[0].get_text("text").replace("\n", "")
    finally:
        c.close()
