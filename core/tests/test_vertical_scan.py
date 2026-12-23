"""Vertical Chinese in scans (ADR 0022): columns are found, read, searched, copied and edited."""

from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np
import pymupdf
import pytest

from reglyph_core.ocr import columns
from reglyph_core.ocr.columns import Grid
from reglyph_core.ocr.models import find_models
from reglyph_core.render.column_edit import Column, NotCells, measure, plan

from .test_delete_line import _client
from .test_raster_phase6 import ok, write_png
from .test_rpc import Client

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
def test_a_scan_with_columns_through_click_search_and_correction(tmp_path, page):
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

        line = lines[2]
        assert ok(c.call("raster.check", doc_id=doc, page=0, line=line))["editable"]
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


# ------------------------------------------------------------------ the cells of an edit

def column(n, cells=None, unread=()):
    return Column(100.0, 200, 0.0, 22, 10.0, 48.0, tuple(cells or range(n)), tuple(10 + 48 * k for k in range(n + 1)), unread)


def test_same_length_changes_only_the_cells_that_differ():
    p = plan(column(5), "甲乙丙丁戊", "甲乙子丁戊")
    assert (p.runs, p.drawn, p.gone, p.shift) == ([(0, 2, 0), (3, 5, 0)], [2], [(2, 3)], 0)


def test_longer_and_shorter_move_what_follows_as_one_piece():
    p = plan(column(5), "甲乙丙丁戊", "甲乙子丑丙丁戊")
    assert (p.runs, p.at, p.drawn, p.gone, p.shift) == ([(0, 2, 0), (2, 5, 2)], [0, 1, 2, 3, 4, 5, 6], [2, 3], [], 2)
    p = plan(column(5), "甲乙丙丁戊", "甲丁戊")
    assert (p.runs, p.at, p.drawn, p.gone, p.shift) == ([(0, 1, 0), (3, 5, -2)], [0, 1, 2], [], [(1, 3)], -2)


def test_a_character_typed_where_the_reading_left_one_out_takes_its_cell():
    col = column(5, (0, 1, 3, 4), unread=((2, False),))  # 甲乙[丙]丁戊
    p = plan(col, "甲乙丁戊", "甲乙丙丁戊")
    assert (p.runs, p.at, p.drawn, p.gone, p.shift) == ([(0, 2, 0), (3, 5, 0)], [0, 1, 2, 3, 4], [2], [(2, 3)], 0)
    p = plan(col, "甲乙丁戊", "甲乙丙子丁戊")  # one more than was left out
    assert (p.runs, p.at, p.gone, p.shift) == ([(0, 2, 0), (3, 5, 1)], [0, 1, 2, 3, 4, 5], [(2, 3)], 1)
    p = plan(col, "甲乙丁戊", "甲乙丙子戊")  # with the character after it changed too
    assert (p.runs, p.at, p.gone, p.shift) == ([(0, 2, 0), (4, 5, 0)], [0, 1, 2, 3, 4], [(2, 4)], 0)
    # not typed: it stays, and moves along
    p = plan(col, "甲乙丁戊", "甲子乙丁戊")
    assert (p.runs, p.gone, p.shift) == ([(0, 1, 0), (1, 5, 1)], [], 1)
    # a mark left out is not taken for the character put in beside it, nor an empty cell for either
    mark = column(5, (0, 1, 3, 4), unread=((2, True),))
    assert plan(mark, "甲乙丁戊", "甲乙丙丁戊").gone == [] and plan(mark, "甲乙丁戊", "甲乙、丁戊").gone == [(2, 3)]
    assert plan(column(5, (0, 1, 3, 4)), "甲乙丁戊", "甲乙丙丁戊").shift == 1


def test_half_of_a_shared_cell_is_not_changed():
    col = column(4, (0, 1, 1, 2))  # two digits side by side in one cell
    assert plan(col, "第12條", "第12項").drawn == [3]
    with pytest.raises(NotCells):
        plan(col, "第12條", "第13條")
    assert plan(col, "第12條", "第二條").gone == [(1, 2)]


def drawn_column(gaps):
    """Blocks of 38 px one below the other at ``gaps``, and what a reading would say of them."""
    img, chars, y = np.full((700, 200, 3), 250, np.uint8), [], 20
    for g in gaps:
        for k in range(4):  # strokes, not a block
            img[y:y + 38, 80 + 10 * k:80 + 10 * k + 8] = 30
        chars.append(("甲", (80.0, float(y), 118.0, y + 38.0), 0.9))
        y += g
    return img, [[78, 18], [120, 18], [120, y - gaps[-1] + 40], [78, y - gaps[-1] + 40]], chars


def test_a_column_is_measured_or_refused():
    col = measure(*drawn_column([46] * 10))
    assert col.cells == tuple(range(10)) and abs(col.pitch - 46) < 1
    assert all(20 + 46 * k + 36 <= col.cuts[k + 1] <= 20 + 46 * (k + 1) for k in range(9))  # cut on paper
    # a mark read twice: too many characters for the cells; read right, but with the boxes it had, one in each
    img, quad, chars = drawn_column([46] * 10)
    c, (x0, y0, x1, y1), conf = chars[4]
    halves = [("，", (x0, y0, x1, y0 + 19), conf), ("，", (x0, y0 + 19, x1, y1), conf)]
    assert measure(img, quad, [*chars[:4], *halves, *chars[5:]]).cells[4:6] == (4, 4)
    off = (c, (x0, y0 - 24, x1, y1 - 24), conf)
    assert measure(img, quad, [*chars[:4], off, *chars[5:]]).cells == tuple(range(10))
    with pytest.raises(NotCells):  # one character too few, and it is not clear which
        measure(img, quad, [*chars[:4], off, *chars[6:]])
    with pytest.raises(NotCells):
        measure(*drawn_column([46, 70, 41, 90, 52, 46, 99, 44, 63, 46]))


def test_strokes_that_stand_out_of_the_frame_belong_to_the_column():
    img, quad, chars = drawn_column([46] * 10)  # print from 80 to 118
    for off in (-4, -2, 0, 2, 4):  # the frame it was read in, up to a tenth of its width aside
        col = measure(img, [[x + off, y] for x, y in quad], chars)
        assert col.x - col.half <= 80 and col.x + col.half >= 118, off
    # but not a rule or a neighbour beyond clear paper
    img[:, 124:127] = 30
    col = measure(img, quad, chars)
    assert 118 <= col.x + col.half <= 124


def test_a_frame_that_leans_by_a_hair_stands_upright():
    img, quad, chars = drawn_column([46] * 10)
    lean = lambda px: [[x + (px if k > 1 else 0), y] for k, (x, y) in enumerate(quad)]
    assert measure(img, lean(1), chars).slope == measure(img, lean(-1), chars).slope == 0
    assert measure(img, lean(6), chars).slope > 0.01  # a page that does lean


# ------------------------------------------------------------------ editing through the app's requests

def _serif_client(tmp_path):
    """A core that has the face the page is printed in."""
    c = Client(tmp_path / "cache" / "tiles", {"REGLYPH_FONT_DIRS": str(SERIF.parent)})
    c.wait(lambda m: m.get("method") == "core.ready", 60)
    ok(c.call("fonts.rebuild", timeout=120))
    return c


class Page:
    """The columns of ``page`` as an image document, and its pixels before and after."""

    def __init__(self, c, path, tmp):
        self.c, self.tmp = c, tmp
        self.doc = ok(c.call("session.open", path=str(path)))["doc_id"]
        self.lines = ok(c.call("ocr.page", doc_id=self.doc, page=0, timeout=300))["lines"]
        self.before = cv2.imread(str(path))
        self.n = 0

    def call(self, method, **kw):
        return ok(self.c.call(method, doc_id=self.doc, timeout=300, **kw))

    def edit(self, i, text, **kw):
        return self.call("raster.commit", page=0, line=self.lines[i], text=text, **kw)

    def put_right(self, i, text):
        if self.lines[i]["text"] != text:
            print("read as", self.lines[i]["text"])
            self.lines[i] = self.call("ocr.correct", page=0, line=self.lines[i], text=text)["line"]

    def leave_out(self, i, ch):
        """The line as if the reading had missed this character."""
        ln = self.lines[i]
        k = ln["text"].index(ch)
        self.lines[i] = {**ln, "text": ln["text"].replace(ch, "", 1), "chars": ln["chars"][:k] + ln["chars"][k + 1:]}

    def after(self):
        self.n += 1
        to = self.tmp / f"after{self.n}.png"
        self.call("session.save_as", path=str(to))
        return cv2.imread(str(to))

    def read(self):
        return [ln["text"] for ln in self.call("ocr.page", page=0)["lines"]]


@pytest.fixture(scope="module")
def opened(tmp_path_factory, page):
    tmp = tmp_path_factory.mktemp("edit")
    c = _serif_client(tmp)
    pages = []

    def fresh():
        for d in pages:  # (the same file opened again would have the edits of the test before)
            d.call("session.close")
        pages[:] = [Page(c, page[1], tmp)]
        assert not pages[0].call("edit.history")["edits"]
        for i in (1, 3):  # 謄 is hard to read and at times left out: put right first, as a user does
            pages[0].put_right(i, COLUMNS[i - 1])
        return pages[0]

    yield fresh
    c.close()


def alike(text):
    """What the reading writes one way or the other, for the same print. 謄 may be left out (once)."""
    return text.replace("内", "內").replace(";", "；").replace("謄", "", 1)


def rows_px(cells, a, b):
    """The rows and columns of the picture that the cells a..b of a column take."""
    k = DPI / 72
    return slice(round(cells[a][1] * k), round(cells[b][3] * k)), slice(round(cells[a][0] * k) - 4, round(cells[a][2] * k) + 4)


def moved_aside(before, after, rows, cols, n):
    """How far to the side each row of the print stands, ``n`` rows further down (None: not there as
    it was). A column read as leaning by a hair moves along that line, so a row may be a pixel off."""
    return [next((h for h in (0, 1, -1) if (after[y + n, cols.start + h:cols.stop + h] == before[y, cols]).all()), None)
            for y in range(rows.start, rows.stop)]


@reads
def test_one_character_for_another_leaves_all_other_pixels_as_they_were(opened, page):
    d, cells = opened(), page[2][0]
    new = COLUMNS[0].replace("地址", "住址")
    r = d.edit(1, new)
    assert r["status"] == "ok"
    ys, xs = np.nonzero((d.after() != d.before).any(axis=2))
    rows, cols = rows_px(cells, COLUMNS[0].index("地"), COLUMNS[0].index("地"))
    slack = 6
    assert len(ys) and rows.start - slack <= ys.min() and ys.max() < rows.stop + slack
    assert cols.start - slack <= xs.min() and xs.max() < cols.stop + slack
    assert d.read()[1] == new
    d.call("edit.undo")
    assert (d.after() == d.before).all() and d.read()[1] == COLUMNS[0]


@reads
def test_longer_and_shorter_move_the_rest_pixel_for_pixel(opened, page):
    d, cells = opened(), page[2]
    longer, shorter = COLUMNS[2].replace("三日", "三十日"), COLUMNS[0].replace("姓名與", "")
    assert d.edit(3, longer)["status"] == "ok"
    assert d.edit(1, shorter)["status"] == "ok"
    out = d.after()
    for col, first, by in ((cells[2], COLUMNS[2].index("日") + 1, 1), (cells[0], COLUMNS[0].index("地") + 1, -3)):
        rows, cols = rows_px(col, first, len(col) - 2)  # (inside the piece that moves)
        cols = slice(cols.start + 4, cols.stop - 4)  # the print; how much paper beside it goes along is no matter
        pitch = (col[-1][1] - col[0][1]) * DPI / 72 / (len(col) - 1)
        tries = [moved_aside(d.before, out, rows, cols, n) for n in range(round(by * pitch) - 2, round(by * pitch) + 3)]
        best = min(tries, key=lambda t: t.count(None))
        # all rows whole, in a few unbroken pieces
        assert None not in best and sum(a != b for a, b in zip(best, best[1:])) <= 6, (best, d.lines[1]["quad"], d.lines[3]["quad"])
        head = rows_px(col, 0, 3)
        assert (out[head] == d.before[head]).all()
    assert (alike(d.read()[1]), alike(d.read()[3])) == (shorter, alike(longer))
    assert (out[:, 610:660] == d.before[:, 610:660]).all()  # the column between them


@reads
def test_a_character_the_reading_left_out_is_not_put_in_twice(opened, page):
    cells, k = page[2][2], COLUMNS[2].index("謄")
    pitch = (cells[-1][1] - cells[0][1]) * DPI / 72 / (len(cells) - 1)

    def moved(out, before, a, b, by):
        rows, cols = rows_px(cells, a, b)
        # the print: the paper around it may go with either cell, or stay
        rows, cols = slice(rows.start + 3, rows.stop - 3), slice(cols.start + 4, cols.stop - 4)
        return any(None not in moved_aside(before, out, rows, cols, n)
                   for n in range(round(by * pitch) - 2, round(by * pitch) + 3))

    below = slice(rows_px(cells, len(cells) - 1, len(cells) - 1)[0].stop + 8, None), rows_px(cells, k, k)[1]
    # typed with everything else as it was: what follows stays, and nothing is added below
    d = opened()
    d.leave_out(3, "謄")
    assert d.edit(3, COLUMNS[2])["status"] == "ok"
    out = d.after()
    assert moved(out, d.before, 0, k - 1, 0) and moved(out, d.before, k + 1, k + 1, 0)
    assert (out[below] == d.before[below]).all()
    # typed with another change: one cell longer, not two
    d = opened()
    d.leave_out(3, "謄")
    assert d.edit(3, COLUMNS[2].replace("三日", "三十日"))["status"] == "ok"
    assert moved(d.after(), d.before, k + 1, k + 1, 1)
    # not typed: it moves along as it is; the same after its reading was put right
    for correct in (False, True):
        d = opened()
        d.leave_out(3, "謄")
        if correct:
            d.put_right(3, COLUMNS[2])
        assert d.edit(3, d.lines[3]["text"].replace("三日", "三十日"))["status"] == "ok"
        assert moved(d.after(), d.before, COLUMNS[2].index("日") + 1, k + 1, 1), correct


@reads
def test_marks_stand_where_vertical_text_has_them(opened, page):
    d, cells = opened(), page[2]
    new = COLUMNS[2].replace("後三日", "後，「三日」")  # the comma stands in the first column, the brackets in the second
    assert d.edit(3, new)["status"] == "ok"
    out = d.after()

    def place(img, cell):
        ys, xs = np.nonzero(img[cell].min(axis=2) < 130)
        return ys.min(), ys.max(), xs.min(), xs.max()

    for ch, col in (("，", 0), ("「", 1), ("」", 1)):
        k, own = new.index(ch), COLUMNS[col].index(ch)
        here = place(out, rows_px(cells[2], k, k))
        there = place(d.before, rows_px(cells[col], own, own))
        assert np.allclose(here, there, atol=3), (ch, here, there)
    assert alike(d.read()[3]).replace("「", "").replace("」", "") == alike(new).replace("「", "").replace("」", "")


@reads
def test_a_column_is_erased_and_its_neighbours_stay(opened, page):
    d, cells = opened(), page[2][1]
    assert d.edit(2, "")["status"] == "ok"
    out = d.after()
    rows, cols = rows_px(cells, 0, len(cells) - 1)
    assert out[rows, cols].min() > 180
    other = np.ones(out.shape[:2], bool)
    other[:, cols.start - 8:cols.stop + 8] = False
    assert (out[other] == d.before[other]).all()


@reads
def test_the_characters_chosen_get_another_colour(opened, page):
    d, cells = opened(), page[2][0]
    k = COLUMNS[0].index("姓名")
    assert d.edit(1, COLUMNS[0], colors=[{"start": k, "end": k + 2, "color": [0.8, 0.0, 0.0]}])["status"] == "ok"
    out = d.after().astype(int)
    red = (out[:, :, 2] - out[:, :, 0]) > 60
    ys = np.nonzero(red)[0]
    rows, _ = rows_px(cells, k, k + 1)
    assert red.sum() > 200 and rows.start - 4 <= ys.min() and ys.max() <= rows.stop + 4


@reads
def test_no_room_below_is_said_and_can_be_allowed(tmp_path, opened, page):
    # the line of a table right below the third column: it is neither read as part of it nor drawn over
    _pdf, png, cells, _H = page
    img = cv2.imread(str(png))
    rows, _ = rows_px(cells[2], len(cells[2]) - 1, len(cells[2]) - 1)
    img[rows.stop + 14:rows.stop + 17, 100:590] = 20
    path = write_png(tmp_path / "tight.png", img)
    d = Page(opened().c, path, tmp_path)
    line = next(i for i, ln in enumerate(d.lines) if ln["text"].startswith("三、"))
    new = COLUMNS[2].replace("三日", "三十五日")
    r = d.edit(line, new)
    assert d.lines[line]["text"] == COLUMNS[2]
    assert r["status"] == "overflow" and not d.call("edit.history")["edits"]
    r = d.edit(line, new, allow_overflow=True)
    assert r["status"] == "ok" and d.call("edit.history")["edits"]


@reads
def test_found_text_is_replaced_and_converted_in_columns_too(opened):
    d = opened()
    m = d.call("ocr.find", query="本人", recognise=True)["matches"]
    keys = ("page", "line", "start", "end", "uncertain")
    r = d.call("raster.replace_all", text="當事人", dry_run=False, matches=[{k: x[k] for k in keys} for x in m])
    assert [x["status"] for x in r["results"]] == ["ok"] * len(m) and r["changes"]
    assert alike(d.read()[2]) == COLUMNS[1].replace("本人", "當事人")
    d.call("edit.undo")

    r = d.call("ocr.find", convert="tw2s", recognise=True)
    m = [x for x in r["matches"] if x["line"]["orientation"] == 90 and not x["uncertain"]]
    assert len({x["line"]["text"] for x in m}) == 3
    done = d.call("raster.replace_all", text="", dry_run=False, matches=[{k: x[k] for k in keys} for x in m],
                  texts=[x["replacement"] for x in m])
    assert {x["status"] for x in done["results"]} == {"ok"}
    now = d.read()
    assert "国民身分证" in now[1] and "委托书" in now[2] and "核发户籍" in now[3]


@reads
def test_a_scanned_pdf_with_an_edited_column_is_saved_and_its_hidden_text_follows(tmp_path, page):
    c = _serif_client(tmp_path)
    try:
        scan, out = tmp_path / "scan.pdf", tmp_path / "out.pdf"
        with pymupdf.open(page[0]) as was:  # a picture with invisible text over it, as a scanner writes it
            for t, col in zip(COLUMNS, page[2]):
                size = (col[-1][3] - col[0][1]) / len(t)
                was[0].insert_text((col[0][0] + 0.15 * size, col[0][1]), t, fontsize=size, fontname="F9",
                                   fontfile=str(SERIF), rotate=270, render_mode=3)
            assert len(was[0].search_for("戶籍謄本")) == 1
            was.save(scan)
        d = Page.__new__(Page)
        d.c, d.doc = c, ok(c.call("session.open", path=str(scan)))["doc_id"]
        d.lines = d.call("ocr.page", page=0)["lines"]
        new = COLUMNS[2].replace("謄本", "資料影本")
        r = d.edit(3, new)
        assert (r["status"], r["detail"]) == ("ok", "")
        # what a column cannot do yet is said
        r = c.call("raster.commit", doc_id=d.doc, page=0, line=d.lines[2], text=COLUMNS[1], timeout=300,
                   style={"dx_pt": 10})
        assert "error" in r and "column" in r["error"]["message"]
        saved = d.call("session.save_as", path=str(out))
        assert not saved["conflicts"]
        with pymupdf.open(out) as got:
            hits = got[0].search_for("資料影本")
            assert len(hits) == 1 and not got[0].search_for("戶籍謄本")
            assert hits[0].height > 2 * hits[0].width  # down the page
            assert len(got[0].search_for("國民身分證")) == 1
        doc = ok(c.call("session.open", path=str(out)))["doc_id"]
        again = ok(c.call("ocr.page", doc_id=doc, page=0, timeout=300))["lines"]
        assert new in [ln["text"] for ln in again]
    finally:
        c.close()


@reads
def test_a_dark_column_with_light_print_is_judged_as_it_is_edited(tmp_path, opened, page):
    path = write_png(tmp_path / "dark.png", 255 - cv2.imread(str(page[1])))
    d = Page(opened().c, path, tmp_path)
    line = next(i for i, ln in enumerate(d.lines) if ln["text"].startswith("三、"))
    assert d.call("raster.check", page=0, line=d.lines[line])["editable"]
    new = d.lines[line]["text"].replace("三日", "五日")
    assert d.edit(line, new)["status"] == "ok"
    assert alike(d.read()[line]) == alike(new)


def test_a_table_line_below_a_column_is_not_its_last_mark():
    img, quad, _chars = drawn_column([46] * 10)
    foot = int(quad[2][1])
    img[foot + 10:foot + 13] = 30
    q = np.array(quad, np.float32)
    assert np.allclose(columns.with_end_marks(img, q), q)
    img[foot + 2:foot + 8, 100:112] = 30  # ... and a mark before the line is still found
    assert columns.with_end_marks(img, q)[2, 1] > foot + 5


@reads
def test_a_new_character_the_matched_face_lacks_is_drawn_in_another(tmp_path):
    """Of horizontal lines too: it was left out without a word."""
    from fontTools import subset
    from fontTools.ttLib import TTFont

    from reglyph_core.render.text_renderer import FaceRef, RenderParams, composite, render

    text, new = "本公司設立於台北市", "本公司設立於高雄市"
    fonts = tmp_path / "fonts"
    fonts.mkdir()
    font = TTFont(SERIF)
    s = subset.Subsetter(subset.Options(name_IDs=["*"]))
    s.populate(text=text + "，。之一二三")
    s.subset(font)
    for n in font["name"].names:
        n.string = n.toUnicode().replace("Noto Serif CJK TC", "Few Glyphs").replace("NotoSerifCJKtc", "FewGlyphs")
    font.save(fonts / "few.otf")
    (fonts / "all.otf").symlink_to(SERIF.parent / "NotoSansCJKtc-Regular.otf")
    p = RenderParams(FaceRef(str(SERIF), 0), 46)
    img = np.random.default_rng(1).normal(247, 2, (200, 700, 3)).clip(0, 255).astype(np.uint8)
    png = write_png(tmp_path / "line.png", composite(img, render(text, p), p, (80, 120)))
    c = Client(tmp_path / "cache" / "tiles", {"REGLYPH_FONT_DIRS": str(fonts)})
    try:
        c.wait(lambda m: m.get("method") == "core.ready", 60)
        ok(c.call("fonts.rebuild", timeout=120))
        doc = ok(c.call("session.open", path=str(png)))["doc_id"]
        line = ok(c.call("ocr.page", doc_id=doc, page=0, timeout=300))["lines"][0]
        assert line["text"] == text
        r = ok(c.call("raster.commit", doc_id=doc, page=0, line=line, text=new, timeout=300,
                      fonts=["FewGlyphs-Regular", "NotoSansCJKtc-Regular"]))
        assert r["status"] == "ok"
        assert ok(c.call("ocr.page", doc_id=doc, page=0, timeout=300))["lines"][0]["text"] == new
    finally:
        c.close()
