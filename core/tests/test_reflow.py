"""Pushing text on to the next lines of its paragraph in a picture (ADR 0022, step 3)."""

from __future__ import annotations

import cv2
import numpy as np
import pymupdf
import pytest

from reglyph_core.render import reflow
from reglyph_core.render.reflow import Cells, Frame, Stop, lay_out
from reglyph_core.text.paragraph import Row, even, find, joined, pieces

from .test_raster_phase6 import ok, write_png
from .test_vertical_scan import SERIF, _serif_client, reads

S = 20.0  # the size of the characters in the made-up lines


def row(text, line, left=0.0, wide=None, size=S, lead=1.5):
    n = sum(1.0 if ord(c) > 0x2E7F else 0.5 for c in text) if wide is None else wide
    return Row(text, left * S, (left + n) * S, line * lead * S, size)


FULL = "申請人應於期限內繳納各項費用並檢附收"  # 18 characters: a full line here


# ------------------------------------------------------------------ which lines make a paragraph

def test_lines_that_run_to_the_edge_are_one_paragraph_up_to_the_short_one():
    rows = [row(FULL[:16], 0, left=2), row(FULL, 1), row(FULL, 2), row("據影本。", 3), row(FULL[:16], 4, left=2), row(FULL, 5)]
    p = find(rows, 2)
    assert p.lines == (0, 1, 2, 3) and p.left == 0 and p.right == 18 * S and abs(p.pitch - 1.5 * S) < 0.01
    assert find(rows, 0) == find(rows, 3) == p
    assert find(rows, 4).lines == (4, 5)


def test_a_gap_another_size_or_a_new_item_ends_it():
    rows = [row(FULL, 0), row(FULL, 1), row(FULL, 2.8), row(FULL, 3.8)]
    assert find(rows, 1).lines == (0, 1)
    assert find([row(FULL, 0, size=1.5 * S), row(FULL, 1), row(FULL, 2)], 1).lines == (1, 2)
    assert find([row(FULL, 0), row(FULL[:-1] + "。", 1), row("二、" + FULL[2:], 2), row(FULL, 3)], 1).lines == (0, 1)
    # the same number in the middle of a sentence is no new item
    assert find([row(FULL, 0), row(FULL, 1), row("二、" + FULL[2:], 2), row(FULL, 3)], 1).lines == (0, 1, 2, 3)


@pytest.mark.parametrize("rows", [
    [row("姓名：王小明", 0), row("地址：臺北市中正區某路一號", 1), row("電話：無", 2)],  # a form
    [row("戶籍登記申請書", 0, left=5), row("中華民國", 1, left=6.5), row("某年", 2, left=7.5)],  # centred
    [row(FULL, 0)],
    [row(FULL, 0), row("只有一行到底", 1)],  # nothing says that the long one ends at an edge
])
def test_what_cannot_be_told_is_not_guessed_at(rows):
    assert all(find(rows, k) is None for k in range(len(rows)))


def test_words_leave_a_ragged_edge():
    text = ["The application must be signed by the owner", "and returned within ten days of this", "notice to the office which keeps records",
            "for five years."]
    rows = [Row(t, 0.0, 9.5 * len(t), 30.0 * k, S) for k, t in enumerate(text)]
    assert find(rows, 1).lines == (0, 1, 2, 3)


def test_the_pieces_of_a_line_are_put_together_and_cells_of_a_table_are_not():
    rows = [row("登記」", 0, left=7), row("戶籍（謄本）", 0), row("所有權狀", 1), row("另一格", 1, left=9)]
    assert sorted(pieces(rows)) == [[1, 0], [2], [3]]


def test_a_full_stop_read_by_itself_does_not_make_the_line_small_print():
    line, stop = [[10, 100], [210, 104], [210, 134], [10, 130]], [[214, 118], [226, 118], [226, 130], [214, 130]]
    q = joined([line, stop])
    assert q[0] == [10, 100] and q[3] == [10, 130]
    assert np.allclose(q[1:3], [[226, 104.32], [226, 134.32]])  # the line's own edges, as far as the stop goes
    assert np.allclose(joined([stop, [[x + 220, y] for x, y in line]])[0], [214, 99.68])
    assert joined([line, [[x + 210, y] for x, y in line]]) == [[10, 100], [420, 104], [420, 134], [10, 130]]


def test_lines_stand_at_an_even_distance_unless_they_do_not():
    assert np.allclose(even([0, 31, 60, 89, 120], S), [0, 30, 60, 90, 120], atol=0.6)
    assert even([0, 30, 70], S) == [0, 30, 70]


# ------------------------------------------------------------------ which character goes on which line

def line(text, n=0):
    k = np.arange(len(text)) * S
    return Cells(text, list(k), list(k + S), list(k + S), [int(v) for v in [*k, len(text) * S]], (0.0, n * 30.0), S,
                 np.zeros((1, 1, 3), np.uint8))


def laid(texts, room, pull=False, first=None):
    cells = [line(t, n) for n, t in enumerate(texts)]
    new = line(first) if first is not None else cells[0]
    got = lay_out(reflow._items(0, new), [new, *cells[1:]], None, [0.0] * len(cells), 0.0, room * S, pull)
    return {n: "".join(i.char for i in items).rstrip() for n, items in got.items()}


def test_what_no_longer_fits_goes_on_from_line_to_line():
    assert laid(["甲乙丙丁戊", "己庚辛壬癸", "子丑"], 5, first="甲新增乙丙丁戊") == {0: "甲新增乙丙", 1: "丁戊己庚辛", 2: "壬癸子丑"}
    assert laid(["甲乙丙丁戊", "己庚", "子丑"], 5, first="甲新乙丙丁戊") == {0: "甲新乙丙丁", 1: "戊己庚"}  # and stops there
    assert laid(["甲乙丙丁戊", "己庚辛壬癸"], 5, first="甲新乙丙丁戊") == {0: "甲新乙丙丁", 1: "戊己庚辛壬", 2: "癸"}


def test_no_mark_starts_a_line_and_no_opening_one_ends_it():
    assert laid(["甲乙丙丁，", "戊"], 5, first="甲新乙丙丁，") == {0: "甲新乙丙", 1: "丁，戊"}
    assert laid(["甲乙丙「丁", "戊"], 5, first="甲新乙丙「丁") == {0: "甲新乙丙", 1: "「丁戊"}


def test_text_is_pulled_back_only_when_asked_for():
    assert laid(["甲乙丙丁戊", "己庚辛壬癸", "子丑"], 5, first="甲乙丙") == {0: "甲乙丙"}
    assert laid(["甲乙丙丁戊", "己庚辛壬癸", "子丑"], 5, True, "甲乙丙") == {0: "甲乙丙己庚", 1: "辛壬癸子丑", 2: ""}


def test_words_and_numbers_stay_whole_with_a_blank_between_them():
    assert laid(["one two", "six"], 7, first="one new two") == {0: "one new", 1: "two six"}
    with pytest.raises(Stop):
        laid(["abcdefghij", "k"], 5)


def test_columns_are_worked_on_turned_and_put_back_where_they_were():
    img = np.random.default_rng(1).integers(0, 255, (40, 30, 3), np.uint8)
    f = Frame(True, 30)
    assert (f.back(f.turn(img)) == img).all()
    q = f.quad([(20, 5), (28, 5), (28, 35), (20, 35)])  # the right-hand column: the first line
    assert q == [(5, 2), (35, 2), (35, 10), (5, 10)]
    assert (f.turn(img)[2:10, 5:35] == np.rot90(img[5:35, 20:28])).all()


# ------------------------------------------------------------------ pages through the app's requests

SIZE, LEAD, CELLS, EDGE = 40, 64, 14, 120
TEXT = ["申請人應於收到通知後三十日", "內繳納規費並檢附戶籍資料及", "身分證影本各一份。"]
TIGHT = ["承辦人員應就申請書所載事項逐", "一核對無誤後才可登記並發給證", "依前項規定辦理者免收費用"]  # the last one indented
FORM = ["姓名：王小明", "地址：中正區某路一號", "電話：無"]


@pytest.fixture(scope="module", params=["horizontal", "vertical"])
def sheet(request, tmp_path_factory):
    """A paragraph of three lines over clear paper, and a form, scanned; the same as a PDF."""
    import random
    import sys

    from .test_vertical_scan import ROOT

    sys.path.insert(0, str(ROOT / "tools" / "gen_testset"))
    try:
        from gen_vertical import degrade, draw_column
    finally:
        sys.path.pop(0)
    from reglyph_core.render.text_renderer import FaceRef, RenderParams, composite, render

    if not SERIF.exists():
        pytest.skip("needs the bundled fonts")
    tmp, vertical = tmp_path_factory.mktemp("reflow"), request.param == "vertical"
    long, deep = 2 * EDGE + CELLS * SIZE, 1200
    spots = [(t, k, 0) for k, t in enumerate(TEXT)] + [(t, k + 7, 0) for k, t in enumerate(FORM)] \
        + [(t, k + 12, 2 * SIZE * (k == 2)) for k, t in enumerate(TIGHT)]
    if vertical:
        gray = np.full((long, deep), 255, np.float32)
        for t, k, inset in spots:
            draw_column(gray, (SERIF, 0), t, SIZE, deep - 140 - LEAD * k, EDGE + inset)
    else:
        img, p = np.full((deep, long, 3), 255, np.uint8), RenderParams(FaceRef(str(SERIF), 0), SIZE)
        for t, k, inset in spots:
            img = composite(img, render(t, p), p, (EDGE + inset, 140 + LEAD * k))
        gray = img[:, :, 0].astype(np.float32)
    out = cv2.cvtColor(degrade(gray, random.Random(5), 200, 0.0), cv2.COLOR_GRAY2BGR)
    png = write_png(tmp / "page.png", out)
    d = pymupdf.open()
    pg = d.new_page(width=out.shape[1] * 0.36, height=out.shape[0] * 0.36)
    pg.insert_image(pg.rect, filename=str(png))
    d.save(tmp / "page.pdf")
    c = _serif_client(tmp)
    yield c, png, tmp, vertical
    c.close()


class Sheet:
    def __init__(self, sheet, name="page.png"):
        self.c, _png, self.tmp, self.vertical = sheet
        self.path = self.tmp / name
        self.doc = ok(self.c.call("session.open", path=str(self.path)))["doc_id"]
        self.before = cv2.imread(str(sheet[1]))

    def call(self, method, **kw):
        return ok(self.c.call(method, doc_id=self.doc, timeout=300, **kw))

    def lines(self):
        return [ln for ln in self.call("ocr.page", page=0)["lines"]]

    def of(self, start):
        return next(ln for ln in self.lines() if ln["text"].startswith(start))

    def after(self):
        to = self.tmp / "after.png"
        self.call("session.save_as", path=str(to))
        return cv2.imread(str(to))

    def region(self, a, b):
        """Lines a..b of the page, whole."""
        n = self.before.shape[1]
        if self.vertical:
            return slice(None), slice(n - 140 - LEAD * b - LEAD // 2, n - 140 - LEAD * a + LEAD // 2)
        return slice(140 + LEAD * a - SIZE, 140 + LEAD * b + SIZE // 2), slice(None)


@pytest.fixture
def opened(sheet):
    s = Sheet(sheet)
    yield s
    s.call("session.close")


@reads
def test_a_longer_text_goes_on_to_the_next_lines_as_one_edit(opened):
    ln = opened.of("申請人")
    text = ln["text"].replace("通知", "補正通知")
    r = opened.call("raster.preview", page=0, line=ln, text=text)
    assert r["can_push"] and not r["can_pull"]
    r = opened.call("raster.preview", page=0, line=ln, text=text, reflow="push")
    assert r["status"] == "ok" and r["file"]
    got = opened.call("raster.commit", page=0, line=ln, text=text, reflow="push")
    assert got["status"] == "ok"
    img = opened.after()
    # nothing below the paragraph changed, nor where the first line starts
    changed = (img != opened.before).any(axis=2)
    assert changed[opened.region(0, 2)].any() and not changed[opened.region(5, 9)].any()
    head = (slice(0, EDGE + 7 * SIZE), slice(None)) if opened.vertical else (slice(None), slice(0, EDGE + 7 * SIZE))
    assert not changed[opened.region(0, 0)][head].any()
    want = "".join(TEXT).replace("通知", "補正通知")
    now = [x["text"] for x in opened.lines()]
    assert want in "".join(now) and all(len(t) <= CELLS + 1 for t in now)
    # one step back
    assert len(opened.call("edit.history")["edits"]) == 1
    opened.call("edit.undo")
    assert (opened.after() == opened.before).all()


@reads
def test_characters_that_move_keep_their_pixels(opened):
    ln = opened.of("申請人")
    text = ln["text"].replace("通知", "補正通知")
    assert opened.call("raster.commit", page=0, line=ln, text=text, reflow="push")["status"] == "ok"
    img = opened.after()
    # the last character of the first line now starts the next but one place further on
    def cell(page, line_, k):
        a, m = EDGE + k * SIZE + 3, 140 + LEAD * line_
        if opened.vertical:
            x = page.shape[1] - m
            return page[a:a + SIZE - 6, x - 17:x + 17]
        return page[m - 32:m + 4, a:a + SIZE - 6]

    was = cell(opened.before, 0, len(TEXT[0]) - 1)
    m = 12
    n = 2  # as many went on as were added
    a, b = EDGE + (n - 1) * SIZE, 140 + LEAD
    if opened.vertical:
        x = img.shape[1] - b
        spot = img[a - m:a + SIZE + m, x - 20 - m:x + 20 + m]
    else:
        spot = img[b - 35 - m:b + 7 + m, a - m:a + SIZE + m]
    ink = (was.max(axis=2) < 140).astype(np.uint8) * 255
    d = cv2.matchTemplate(spot, was, cv2.TM_SQDIFF, mask=cv2.merge([ink] * 3))
    assert d.min() == 0


@reads
def test_a_line_more_is_started_on_clear_paper(opened):
    ln = opened.of("申請人")
    text = ln["text"].replace("通知", "補正或限期繳納之通知")
    assert opened.call("raster.commit", page=0, line=ln, text=text, reflow="push")["status"] == "ok"
    now = [x["text"] for x in opened.lines()]
    assert "".join(TEXT).replace("通知", "補正或限期繳納之通知") in "".join(now) and now[3] == "各一份。"
    # as far from the line above as the others are from each other
    at = [np.mean([p[0 if opened.vertical else 1] for p in x["quad"]]) for x in opened.lines()[:4]]
    assert np.ptp(np.abs(np.diff(at))) < 0.1 * SIZE * 0.36


@reads
def test_room_left_is_filled_from_the_next_line_only_when_asked_for(opened):
    ln = opened.of("申請人")
    text = ln["text"].replace("收到通知後", "")
    r = opened.call("raster.preview", page=0, line=ln, text=text)
    assert r["can_pull"] and not r["can_push"] and r["status"] == "ok"
    assert opened.call("raster.commit", page=0, line=ln, text=text, reflow="pull")["status"] == "ok"
    now = [x["text"] for x in opened.lines()]
    assert "".join(TEXT).replace("收到通知後", "") in "".join(now) and len(now[0]) >= CELLS - 1


@reads
def test_a_form_is_no_paragraph(opened):
    ln = opened.of("地址")
    text = ln["text"] + "二樓之一二三四五六"
    assert not opened.call("raster.preview", page=0, line=ln, text=text)["can_push"]
    r = opened.c.call("raster.preview", doc_id=opened.doc, page=0, line=ln, text=text, reflow="push", timeout=300)
    assert r["error"]["message"] == reflow.NO_PARAGRAPH


@reads
def test_without_room_below_it_says_how_many_characters_are_left_over(opened):
    ln = opened.of("申請人")
    many = "委託書及其他有關文件正本" * 7
    r = opened.call("raster.preview", page=0, line=ln, text=ln["text"][:8] + many + ln["text"][8:], reflow="push")
    assert r["status"] == "overflow" and "for" in r["detail"] and r["overflow_px"] > 0
    assert opened.call("edit.history")["edits"] == []


@reads
def test_the_indent_of_the_next_paragraph_is_no_room(opened):
    ln = opened.of("承辦人員")
    r = opened.call("raster.preview", page=0, line=ln, text=ln["text"].replace("應就", "均應就"), reflow="push")
    assert r["status"] == "overflow" and "1 character" in r["detail"]


@reads
def test_the_hidden_text_of_a_searchable_scan_follows_line_by_line(sheet):
    c, png, tmp, vertical = sheet
    d = pymupdf.open(tmp / "page.pdf")
    pg = d[0]
    pg.insert_font(fontname="s", fontfile=str(SERIF))
    k = 0.36
    for n, t in enumerate(TEXT):
        if vertical:
            x = pg.rect.width - (140 + LEAD * n) * k
            pg.insert_text((x - 7, (EDGE + 5) * k), t, fontname="s", fontsize=SIZE * k, render_mode=3, rotate=270)
        else:
            pg.insert_text((EDGE * k, (140 + LEAD * n) * k), t, fontname="s", fontsize=SIZE * k, render_mode=3)
    d.save(tmp / "searchable.pdf")
    s = Sheet(sheet, "searchable.pdf")
    ln = s.of("申請人")
    text = ln["text"].replace("通知", "補正通知")
    assert s.call("raster.commit", page=0, line=ln, text=text, reflow="push")["status"] == "ok"
    to = tmp / "out.pdf"
    s.call("session.save_as", path=str(to))
    assert s.call("session.verify", path=str(to))["ok"]
    got = "".join("".join(ch["c"] for sp in ln_["spans"] for ch in sp["chars"]) for b in pymupdf.open(to)[0].get_text("rawdict")["blocks"]
                  for ln_ in b.get("lines", ()))
    s.call("session.close")
    assert "補正通知" in got and sorted(got) == sorted("".join(TEXT) + "補正")
