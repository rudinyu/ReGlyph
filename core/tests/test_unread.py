"""Print the reading left out of a horizontal line in a picture: it is kept, and moves with the
characters beside it, whatever is put in or taken out before it (ADR 0002)."""

from __future__ import annotations

import cv2
import numpy as np
import pytest

from reglyph_core.render.raster_edit import LineGeometry, apply
from reglyph_core.render.text_renderer import FaceRef, RenderParams, composite, render

from .test_raster_phase6 import SANS, ok, write_png
from .test_vertical_scan import Client, Page, reads

pytestmark = pytest.mark.skipif(not SANS.exists(), reason="test font missing")
AT = (90.3, 100.6)
LINE = "申請期限為公告後三個月內辦理登記"


def fit(size, blur=0.6, tone=60):
    return RenderParams(FaceRef(str(SANS)), size, color=(tone,) * 3, blur_sigma=blur)


def scan(text, size=46, x=0.0):
    p = fit(size, 0.0, 25)
    img = composite(np.full((170, 1150, 3), 255, np.uint8), render(text, p), p, (AT[0] + x, AT[1]))[:, :, 0]
    img = cv2.GaussianBlur(img.astype(np.float32), (0, 0), 0.6) * 0.9 + 20
    img += np.random.default_rng(5).normal(0, 3, img.shape)
    return np.repeat(np.clip(img, 0, 255).astype(np.uint8)[:, :, None], 3, axis=2)


def reading(text, missed=(), size=46):
    """The line as read, without the characters (indexes) ``missed``: its text and geometry."""
    r = render(text, fit(size))
    top, low = AT[1] - 0.88 * size, AT[1] + 0.12 * size
    chars = tuple((c, (AT[0] + a, top, AT[0] + b, low), 0.99)
                  for i, (c, a, b) in enumerate(zip(text, r.char_x, [*r.char_x[1:], r.advance])) if i not in missed)
    x1 = AT[0] + r.advance
    return "".join(c for c, *_ in chars), LineGeometry(((AT[0], top), (x1, top), (x1, low), (AT[0], low)), chars)


def edit(text, missed, a, b, size=46, mode="align_left", img=None, **kw):
    old, geo = reading(text, missed, size)
    assert a in old
    return apply(scan(text, size) if img is None else img, geo, old, old.replace(a, b, 1), fit(size), AT, mode,
                 span=True, fine=True, **kw)


def shows(out, text, size=46, x=0.0):
    """Every character of ``text`` is where it would be printed (give or take 0.4 of one: the
    editor's own spacing), and there is no more ink than that."""
    p = fit(size)
    r = render(text, p)
    dark = 255 - out[:, :, 0].astype(np.float32)
    for c, at in zip(text, r.char_x):
        if c.isspace():
            continue
        one = render(c, p)
        ys, xs = np.nonzero(one.coverage > 0.3)
        want = cv2.copyMakeBorder(one.coverage[ys.min():ys.max() + 1, xs.min():xs.max() + 1].astype(np.float32),
                                  2, 2, 2, 2, cv2.BORDER_CONSTANT)
        x0, y0 = int(AT[0] + x + at - one.origin[0] + xs.min()) - 2, int(AT[1] - one.origin[1] + ys.min()) - 2
        m = int(0.4 * size)
        got = dark[y0 - 3:y0 + want.shape[0] + 4, max(0, x0 - m):x0 + want.shape[1] + m]
        assert cv2.matchTemplate(got, want, cv2.TM_CCOEFF_NORMED).max() > 0.75, f"{c} is not there"
    ink = [np.clip(255 - i[:, :, 0].astype(np.float32) - 40, 0, None).sum() for i in (out, scan(text, size, x))]
    assert ink[0] == pytest.approx(ink[1], rel=0.06)


def at(text, *chars):
    return [text.index(c) for c in chars]


# ------------------------------------------------------------------ it moves along

MARKED = "申請、期限為公告，三個月內"
MOVES = {
    "in the middle": (LINE, "後", "期限", "期之限"),
    "in the middle, shorter": (LINE, "後", "期限", "期"),
    "nearer the end": (LINE, "登", "期限", "期之限"),
    "the first": (LINE, "申", "期限", "期之限"),
    "the last": (LINE, "記", "期限", "期之限"),
    "two side by side": (LINE, "後三", "期限", "期之限"),
    "two side by side, shorter": (LINE, "後三", "期限", "期"),
    "two apart": (LINE, "後登", "期限", "期之限"),
    "an enumeration comma": (MARKED, "、", "申請", "申報請"),
    "a comma": (MARKED, "，", "期限", "期"),
    "a digit": ("申請編號 123456 號辦理", "4", "申請", "申報請"),
    "a letter": ("Order Balance Report", "a", "Order", "Orders"),
    "beside the change": (LINE, "後", "告", "告示"),
    "after what is put in": (LINE, "後", "公告", "佈"),
}


@pytest.mark.parametrize("size", [46, 26])
@pytest.mark.parametrize("name", MOVES)
def test_a_character_left_out_moves_with_its_neighbours(name, size):
    text, missed, a, b = MOVES[name]
    o, out = edit(text, at(text, *missed), a, b, size, allow_overflow=True)
    assert o.status == "ok"
    shows(out, text.replace(a, b, 1), size)


@pytest.mark.parametrize("mode, share", [("align_right", 1.0), ("align_center", 0.5)])
def test_it_moves_whichever_side_the_line_grows_to(mode, share):
    o, out = edit(LINE, at(LINE, "請"), "三個", "三四個", mode=mode, allow_overflow=True)
    assert o.status == "ok"
    shows(out, LINE.replace("三個", "三四個"), x=-46 * share)


def test_light_print_on_a_dark_ground():
    o, out = edit(LINE, at(LINE, "後"), "期限", "期之限", img=255 - scan(LINE), inverted=True)
    assert o.status == "ok"
    shows(255 - out, LINE.replace("期限", "期之限"))


def test_what_stands_before_the_change_keeps_its_pixels():
    img = scan(LINE)
    _, out = edit(LINE, at(LINE, "後"), "月內", "月期內", img=img)
    end = int(AT[0] + 46 * LINE.index("個"))
    assert (out[:, :end] == img[:, :end]).all()


def test_the_line_above_keeps_its_feet():
    """The box of a line, as it is found, often takes in the feet of the line above."""
    p, high = fit(46, 0.6, 40), 6
    above = composite(np.full((170, 1150, 3), 255, np.uint8), render("書畫章東單第" * 2, p), p, (AT[0], AT[1] - 47))
    img = np.minimum(scan(LINE), above)
    old, geo = reading(LINE, at(LINE, "後"))
    geo = LineGeometry(tuple((x, y - high * (k < 2)) for k, (x, y) in enumerate(geo.quad)),
                       tuple((c, (q[0], q[1] - high, *q[2:]), conf) for c, q, conf in geo.chars))
    feet = above[:, :, 0] < 200
    assert feet[int(geo.quad[0][1]) + 1:].sum() > 50  # they do reach in
    o, out = apply(img, geo, old, old.replace("期限", "期之限"), fit(46), AT, "align_left", True, span=True, fine=True)
    assert o.status == "ok"
    changed = np.abs(out[:58].astype(int) - img[:58]).max(axis=2) > 40
    assert not changed.any()  # neither taken away nor copied along


def test_the_room_beside_the_line_is_that_of_the_whole_line():
    """One character more does not fit before what is printed 20 px after the line."""
    img = scan(LINE)
    x = int(AT[0] + 46 * len(LINE)) + 20
    img[65:105, x:x + 40] = 30
    o, out = edit(LINE, at(LINE, "後"), "期限", "期之限", img=img)
    assert o.status == "overflow" and out is None and 20 < o.overflow_px < 46


# ------------------------------------------------------------------ typed back

@pytest.mark.parametrize("missed, a, b, want", [
    ("後", "公告", "公告後", LINE),
    ("後", "限為公告", "限改為公告後", LINE.replace("限為", "限改為")),
    ("申", "請期", "申請期", LINE),
    ("記", "理登", "理登記", LINE),
    ("後", "公告", "公告前", LINE.replace("告後", "告前後")),  # another one: both are there
])
def test_typed_back_it_is_there_once(missed, a, b, want):
    o, out = edit(LINE, at(LINE, missed), a, b)
    assert o.status == "ok"
    shows(out, want)


@pytest.mark.parametrize("text, k", [("登記謄本本人申請", 4), ("登記謄本本人申請", 3), ("Order Balance Report", 7)])
def test_typed_back_beside_one_like_it(text, k):
    old, geo = reading(text, [k])
    o, out = apply(scan(text), geo, old, text, fit(46), AT, "align_left", span=True, fine=True)
    assert o.status == "ok"
    shows(out, text)


def test_a_number_reads_as_typed():
    text = "申請編號 123456 號辦理"
    old, geo = reading(text, at(text, "4"))
    for new in (text, text.replace("123456", "123956")):  # the digit left out, or another one in its place
        o, out = apply(scan(text), geo, old, new, fit(46), AT, "align_left", span=True, fine=True)
        assert o.status == "ok"
        shows(out, new)


def test_a_letter_doubled_beside_one_not_read_is_put_in():
    """The other letters stand where they were read: what is there is not the one typed."""
    text = "Order Balance Report"
    o, out = edit(text, [text.index("l")], "Baance", "Baaance")
    assert o.status == "ok"
    shows(out, "Order Baalance Report")


def test_where_it_belongs_must_be_known():
    """公告三 replaced, with 後 printed within: before or after 甲, or gone with them?"""
    for new in ("甲", ""):
        o, out = edit(LINE, at(LINE, "後"), "公告三", new)
        assert o.status == "unread" and out is None and "correct the reading" in o.detail
    o, out = edit(LINE, at(LINE, "後"), "告三", "乙丁")  # as many as before: each in its place
    assert o.status == "ok"
    shows(out, LINE.replace("告後三", "乙後丁"))


# ------------------------------------------------------------------ what is a character left out

def pieces(text, missed=(), img=None, size=46):
    from reglyph_core.render.unread import find

    _, geo = reading(text, missed, size)
    return find(scan(text, size) if img is None else img, geo.quad, geo.chars, fit(size))


@pytest.mark.parametrize("size", [46, 26])
@pytest.mark.parametrize("text", [LINE, MARKED, "申請編號 123456 號，共 3 件", "Order Balance: 1,234.50 (Total)", "三川八二一十"])
def test_nothing_is_missing_in_a_line_read_whole(text, size):
    assert pieces(text, size=size) == []


def dust(img):
    rng = np.random.default_rng(1)
    for x, y in zip(rng.integers(90, 830, 60), rng.integers(62, 106, 60)):
        img[y:y + 2, x:x + 2] = 60


def rule(img):
    img[108:111, 40:900] = 30  # an underline touching the line's box


def table(img):
    img[20:140, 60:63] = img[20:140, 838:841] = img[20:23, 60:840] = img[137:140, 60:840] = 30


def stamp(img):
    cv2.circle(img, (520, 85), 60, (60, 60, 220), 5)
    cv2.rectangle(img, (828, 66), (850, 100), (60, 60, 220), -1)


def neighbour(img):
    img[118:160] = scan("辦理登記之申請期限為公告後三個月")[62:104]
    img[8:50] = scan("辦理登記之申請期限為公告後三個月")[62:104]


def sign(img):
    cv2.circle(img, (int(AT[0]) + 46 * 16 + 75, 84), 16, (30, 30, 30), 3)  # a mark well after the text


@pytest.mark.parametrize("add", [dust, rule, table, stamp, neighbour, sign])
def test_other_marks_are_not_characters(add):
    img = scan(LINE)
    add(img)
    assert pieces(LINE, img=img) == []
    if add is not stamp:  # and the one left out is still told from them
        k = LINE.index("後")
        got = pieces(LINE, [k], img)
        assert len(got) == 1 and abs((got[0].x0 + got[0].x1) / 2 - (AT[0] + 46 * (k + 0.5))) < 5 and got[0].at == k


@pytest.mark.parametrize("k", [2, 3, 6])
def test_a_letter_in_pieces_is_one_letter(k):
    """Hairlines break in a scan, and letters touch: a part left by itself is not one more."""
    text = "Order Subtotal Report"
    img = scan(text)
    r = render(text, fit(46))
    x0, x1 = AT[0] + r.char_x[k], AT[0] + r.char_x[k + 1]
    cut = int(x0 + 0.3 * (x1 - x0))
    img[50:125, cut - 2:cut + 3] = 250
    img[88:91, int(x1) - 5:int(x1) + 6] = 50
    assert pieces(text, img=img) == []


def test_one_box_that_is_off_leaves_no_gap():
    from reglyph_core.render.unread import find

    text = "三川統一部門"
    _, geo = reading(text)
    chars = [list(c) for c in geo.chars]
    for k, dx in ((3, 14), (4, 2)):  # as recognition gave them: wide, and into the next one
        c, b, conf = chars[k]
        chars[k] = [c, (b[0] + dx, b[1], b[2] + dx, b[3]), conf]
    chars = chars[2:]
    quad = ((chars[0][1][0], geo.quad[0][1]), geo.quad[1], geo.quad[2], (chars[0][1][0], geo.quad[2][1]))
    img = scan(text)
    img[:, :int(chars[0][1][0]) - 2] = 250
    assert find(img, quad, chars, fit(46)) == []


def test_nothing_is_missing_in_what_the_user_typed():
    """A corrected reading: its characters stand anywhere in the stretch it was typed for."""
    from reglyph_core.render.unread import find

    text = "Order Balance Report"
    _, geo = reading(text)
    x0, x1 = geo.quad[0][0], geo.quad[1][0]
    w = (x1 - x0) / len(text)
    chars = [(c, (x0 + w * i, b[1], x0 + w * (i + 1), b[3]), 1.0) for i, (c, b, _) in enumerate(geo.chars)]
    assert find(scan(text), geo.quad, chars, fit(46), range(len(text))) == []


def test_the_boxes_that_fit_the_font_are_taken():
    """The boxes of a number whose neighbours took the ink of a digit not read, and those that did not."""
    from reglyph_core.render.unread import better_apart, find

    text = "Total 1,080.50"
    k = text.index("8")
    _, apart = reading(text, [k])
    chars = list(apart.chars)
    c, b, conf = chars[k]  # the 0 after it stands as wide as both
    r = render(text, fit(46))
    chars[k] = (c, (AT[0] + r.char_x[k], *b[1:]), conf)
    img, q = scan(text), apart.quad
    gap = find(img, q, apart.chars, fit(46))
    assert [u.at for u in gap] == [k]
    assert better_apart(chars, [], apart.chars, gap, fit(46))
    _, whole = reading(text)
    assert not better_apart(whole.chars, [], whole.chars, gap, fit(46))


def test_a_bracket_does_not_take_the_digit_beside_it():
    """Its box is on its ink, at the side of its cell."""
    from reglyph_core.render.unread import find

    text = "申請事務（5202）"
    img, k = scan(text), text.index("5")
    _, geo = reading(text, [k])
    i = text.index("（")
    c, b, conf = geo.chars[i]
    chars = list(geo.chars)
    chars[i] = (c, (b[0] + 0.55 * 46, b[1], b[2], b[3]), conf)
    got = find(img, geo.quad, chars, fit(46))
    assert len(got) == 1 and got[0].at == k


def test_what_may_be_a_character_is_told_only_on_asking():
    from reglyph_core.render.unread import find
    from reglyph_core.session.read_back import unread_touched

    text = "Order Subtotal Report"
    img = scan(text)
    r = render(text, fit(46))
    x0, x1 = AT[0] + r.char_x[2], AT[0] + r.char_x[3]
    cut = int(x0 + 0.3 * (x1 - x0))
    img[50:125, cut - 2:cut + 3] = 250  # a letter in two: broken, or two of them?
    img[88:91, int(x1) - 5:int(x1) + 6] = 50
    _, geo = reading(text)
    assert find(img, geo.quad, geo.chars, fit(46)) == []
    maybe = [u.plain() for u in find(img, geo.quad, geo.chars, fit(46), sure=False)]
    rec = {"quad": geo.quad, "maybe_unread": maybe}
    assert maybe and not unread_touched(img, img, rec)
    after = img.copy()
    after[60:110, 800:] = 250
    assert not unread_touched(img, after, rec)  # somewhere else
    after[60:110, int(maybe[0][0]):] = 250
    assert unread_touched(img, after, rec)
    assert not unread_touched(img, after, {"quad": geo.quad})


def test_an_edit_made_before_it_was_looked_for_replays_as_it_was():
    img = scan(LINE)
    o, now = edit(LINE, at(LINE, "後"), "期限", "期之限", img=img)
    o, then = edit(LINE, at(LINE, "後"), "期限", "期之限", img=img, unread=())
    assert o.status == "ok" and (now != then).any()
    whole = [edit(LINE, [], "期限", "期之限", img=img, **kw)[1] for kw in ({}, {"unread": ()})]
    assert (whole[0] == whole[1]).all()


# ------------------------------------------------------------------ moved and coloured lines

@pytest.mark.parametrize("a, b", [("期限", "期之限"), ("期限", "期")])
def test_a_line_moved_as_well(a, b):
    from reglyph_core.render.raster_move import Transform, apply_moved

    from reglyph_core.render.unread import find

    old, geo = reading(LINE, at(LINE, "後"))
    img = scan(LINE)
    o, out = apply_moved(img, geo, old, old.replace(a, b), fit(46), AT, "align_left", Transform(dx=30, dy=0), span=True,
                         fine=True, unread=find(img, geo.quad, geo.chars, fit(46)))
    assert o.status == "ok"
    shows(out, LINE.replace(a, b), x=30)


def test_only_the_chosen_characters_are_coloured():
    from reglyph_core.render.recolor import part_spans

    new = LINE.replace("後", "").replace("期限", "期之限")
    o, out = edit(LINE, at(LINE, "後"), "期限", "期之限")
    spans = part_spans(out, reading(LINE)[1].quad, o.parts)
    assert sorted(spans) == list(range(len(new)))
    shown = LINE.replace("期限", "期之限")
    for i, (x0, x1) in spans.items():
        k = i if i < shown.index("後") else i + 1  # 後 stands between
        assert (x0 + x1) / 2 == pytest.approx(AT[0] + 46 * (k + 0.5), abs=12), new[i]


# ------------------------------------------------------------------ through the app's requests

@pytest.fixture(scope="module")
def client(tmp_path_factory):
    c = Client(tmp_path_factory.mktemp("unread") / "cache" / "tiles", {"REGLYPH_FONT_DIRS": str(SANS.parent)})
    c.wait(lambda m: m.get("method") == "core.ready", 60)
    ok(c.call("fonts.rebuild", timeout=120))
    yield c
    c.close()


@pytest.fixture
def opened(client, tmp_path):
    img = np.full((400, 1240, 3), 252, np.uint8)
    img[60:230, 40:1190] = scan(LINE)
    png = tmp_path / "scan.png"
    write_png(png, img)
    d = Page(client, png, tmp_path)
    d.put_right(0, LINE)
    yield d
    d.call("session.close")


@reads
@pytest.mark.parametrize("missed, a, b", [("後", "期限", "期之限"), ("後", "期限", "期"), ("登", "期限", "期之限"),
                                          ("申", "期限", "期之限"), ("記", "期限", "期之限")])
def test_the_page_reads_right_after_the_edit(opened, missed, a, b):
    opened.leave_out(0, missed)
    r = opened.edit(0, opened.lines[0]["text"].replace(a, b))
    assert r["status"] == "ok"
    opened.after()
    assert "".join(opened.read()).replace(" ", "").replace("内", "內") == LINE.replace(a, b)


@reads
def test_what_cannot_be_placed_is_said(opened):
    opened.leave_out(0, "後")
    text = opened.lines[0]["text"]
    r = opened.edit(0, text.replace("公告三", "甲"))
    assert r["status"] == "unread" and not opened.call("edit.history")["edits"]
    m = {"page": 0, "line": opened.lines[0], "start": text.index("公告三"), "end": text.index("公告三") + 3}
    r = opened.call("raster.replace_all", matches=[m], text="甲")
    assert [x["status"] for x in r["results"]] == ["unread"]


@reads
def test_a_reproduction_leaves_its_place_blank(opened):
    opened.leave_out(0, "後")
    fonts = [c["postscript_name"] for c in opened.call("fonts.match", page=0, line=opened.lines[0])["candidates"][:2]]
    r = opened.call("render.fit", page=0, line=opened.lines[0], fonts=fonts)
    dark = (cv2.imread(r["file"], 0) < 128).sum(axis=0)
    gaps = np.diff(np.flatnonzero(dark))
    assert 40 < gaps.max() < 70 and abs(r["tracking_pt"]) < 0.5
