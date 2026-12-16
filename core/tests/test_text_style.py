"""PDF text at another size, and text boxes with line wrapping."""

from __future__ import annotations

import json
import os
import zipfile
from pathlib import Path

import pymupdf
import pypdfium2 as pdfium
import pytest

from reglyph_core.document.pdf.editor import TextStyle
from reglyph_core.session.edit_session import EditSession, SessionError
from reglyph_core.text.wrap import wrap

SANS = Path(os.environ.get("REGLYPH_TEST_FONT_DIR", Path.home() / "Library" / "Fonts")) / "SourceHanSansTC-Regular.otf"
LINE = "Total 1234 units of paper"


def make(path, content: str, rotate: int = 0):
    d = pymupdf.open()
    page = d.new_page(width=400, height=300)
    page.insert_text((1, 1), " ", fontname="helv")
    d.update_stream(page.get_contents()[0], content.encode())
    page.set_rotation(rotate)
    d.save(path)
    d.close()
    return path


def chars(doc, pno=0):
    """(char, x, baseline from the top, right edge, width and height of an em) of what is drawn."""
    return [(chr(c[0]), c[2][0], c[2][1], c[3][2], s["size"], c[3][3] - c[3][1]) for s in doc[pno].get_texttrace() for c in s["chars"]]


def text_at(doc, y, tol=1.0):
    return "".join(c[0] for c in chars(doc) if abs(c[2] - y) < tol).strip()


@pytest.fixture
def sess(tmp_path):
    opened = []

    def go(content, **kw):
        s = EditSession(make(tmp_path / f"d{len(opened)}.pdf", content, **kw), tmp_path / f"w{len(opened)}")
        opened.append(s)
        return s

    yield go
    for s in opened:
        s.close()


BODY = f"BT /helv 12 Tf 50 200 Td ({LINE}) Tj 0 -60 Td (Below the line) Tj ET"


def pick(s, word, mode="word"):
    """Select ``word`` (or its line) by a point in its first letter."""
    r = s.doc[0].search_for(word)[0]
    m = s.doc[0].transformation_matrix
    p = pymupdf.Point(r.x0 + 2, (r.y0 + r.y1) / 2) * ~m
    return s.select(0, p.x, p.y, mode)


@pytest.mark.parametrize("state", ["", "80 Tz ", "0.5 Tc 2 Tw ", "cm "])
def test_width_and_height_scale_only_the_selection(sess, state):
    if state.endswith("cm "):  # stretched by the page's own matrix
        body = f"q 1.2 0 0 1.5 0 0 cm {BODY.replace('50 200 Td', '40 130 Td')} Q"
    else:
        body = BODY.replace("50 200 Td", state + "50 200 Td")
    s = sess(body)
    before = chars(s.doc)
    sel = pick(s, "1234")
    assert sel.text == "1234"
    res, _ = s.commit(sel, "1234", "align_left", True, style={"width": 1.5, "height": 2.0})
    assert res["status"] == "ok"
    after = chars(s.doc)
    assert [c[0] for c in after] == [c[0] for c in before]
    at = LINE.index("1234")
    for i, (a, b) in enumerate(zip(before, after)):
        if not at <= i < at + 4:
            assert a[1:] == pytest.approx(b[1:], abs=0.02), (i, a, b)
    x0 = before[at][1]
    for i in range(at, at + 4):
        assert after[i][1] - x0 == pytest.approx(1.5 * (before[i][1] - x0), abs=0.05)
        assert after[i][2] == pytest.approx(before[i][2], abs=0.01)  # same baseline
        assert after[i][5] == pytest.approx(2 * before[i][5], rel=0.01)


def test_ink_really_grows(sess):
    s = sess("BT /helv 20 Tf 50 150 Td (H) Tj ET")

    def ink():
        import numpy as np
        pix = s.doc[0].get_pixmap(dpi=288, alpha=False)
        on = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.w, 3)[..., 0] < 128
        ys, xs = on.any(1).nonzero()[0], on.any(0).nonzero()[0]
        return xs[-1] - xs[0] + 1, ys[-1] - ys[0] + 1

    w, h = ink()
    s.commit(pick(s, "H"), "H", "align_left", style={"width": 2.0, "height": 1.5})
    w2, h2 = ink()
    assert w2 == pytest.approx(2 * w, rel=0.06) and h2 == pytest.approx(1.5 * h, rel=0.06)


@pytest.mark.parametrize("layout", ["align_left", "align_right", "align_center"])
def test_a_long_text_wraps_in_its_box(sess, tmp_path, layout):
    s = sess("BT /helv 12 Tf 150 250 Td (Amount) Tj 0 -150 Td (Below) Tj ET")
    sel = pick(s, "Amount")
    new = "The amount due is 12345 and must be paid at once"
    res, _ = s.commit(sel, new, layout, style={"box_width_pt": 90.0})
    assert res["status"] == "ok" and res["lines"] >= 3
    drawn = [c for c in chars(s.doc) if c[2] < 190]
    rows = sorted({round(c[2], 1) for c in drawn})
    assert len(rows) == res["lines"] and "".join(c[0] for c in drawn) == new
    steps = {round(b - a, 1) for a, b in zip(rows, rows[1:])}
    assert len(steps) == 1 and 13 < steps.pop() < 20
    x0, x1 = sel.rect[0], sel.rect[2]
    for y in rows:
        ink = [c for c in drawn if abs(c[2] - y) < 0.1 and c[0] != " "]
        a, b = ink[0][1], ink[-1][3]
        assert b - a <= 90.5
        assert {"align_left": a - x0, "align_right": b - x1,
                "align_center": (a + b - x0 - x1) / 2}[layout] == pytest.approx(0, abs=0.6)
    assert text_at(s.doc, 200) == "Below"
    # the saved file says the same to another reader, and passes the app's own check
    out = tmp_path / "out.pdf"
    s.save_as(out)
    with pdfium.PdfDocument(str(out)) as d:
        assert "".join(d[0].get_textpage().get_text_range().split()) == (new + "Below").replace(" ", "")
    assert s.verify_saved(out)["ok"]


def test_text_after_the_box_stays_and_lines_into_other_text_are_refused(sess):
    s = sess("BT /helv 12 Tf 50 200 Td (Total 1234 units) Tj 0 -16 Td (The next line here) Tj ET")
    sel = pick(s, "1234")
    style = {"box_width_pt": 30.0}
    res, rep = s.commit(sel, "12 34 56 78", "align_left", style=style)
    assert res["status"] == "overflow" and res["overflow_axis"] == "y" and res["overflow_pt"] > 3
    assert not rep.page_revs and not s.records
    before = {c[0]: c for c in chars(s.doc) if c[0] in "un"}
    res, _ = s.commit(sel, "12 34 56 78", "align_left", True, style=style)
    assert res["status"] == "ok"
    after = [c for c in chars(s.doc) if c[0] == "u"]
    assert after[0][1:] == pytest.approx(before["u"][1:], abs=0.02)


def test_tall_text_into_the_line_above_is_refused(sess):
    s = sess("BT /helv 12 Tf 50 200 Td (The line above) Tj 0 -15 Td (Total 1234) Tj ET")
    res, _ = s.commit(pick(s, "1234"), "1234", "align_left", style={"height": 2.5})
    assert res["status"] == "overflow" and res["overflow_axis"] == "y"


def test_typed_line_breaks_and_line_distance_of_the_page(sess):
    s = sess("BT /helv 12 Tf 50 250 Td (Name) Tj 0 -21 Td (Address) Tj 0 -100 Td (End) Tj ET")
    res, _ = s.commit(pick(s, "Address"), "Road 1\nCity\n\nLand", "align_left", style={"box_width_pt": 200.0})
    assert res["status"] == "ok" and res["lines"] == 4
    assert [text_at(s.doc, 71 + 21 * k) for k in (0, 1, 3)] == ["Road 1", "City", "Land"]


def test_undo_toggle_and_later_edits_survive(sess):
    s = sess("BT /helv 12 Tf 50 250 Td (Amount) Tj 0 -150 Td (Below 55) Tj ET")
    new = "one two three four five six seven eight nine ten eleven twelve"
    a, _ = s.commit(pick(s, "Amount"), new, "align_left", style={"box_width_pt": 60.0})
    assert a["status"] == "ok" and a["lines"] > 5  # more operators than a fallback font adds
    s.commit(pick(s, "Below"), "After", "align_left")
    s.set_enabled(a["edit_id"], False)
    assert s.doc[0].get_text().split() == ["Amount", "After", "55"]
    assert [e["status"] for e in s.history()["edits"]] == ["disabled", "ok"]
    s.set_enabled(a["edit_id"], True)
    assert s.doc[0].get_text().split() == [*new.split(), "After", "55"]
    for _ in range(4):
        s.undo()
    assert s.doc[0].get_text().split() == ["Amount", "Below", "55"]


def test_resizing_twice_builds_on_what_is_seen(sess):
    s = sess("BT /helv 12 Tf 50 200 Td (Word) Tj ET")
    w = chars(s.doc)[-1][3] - 50
    for _ in range(2):
        s.commit(pick(s, "Word"), "Word", "align_left", style={"width": 1.5, "height": 1.0})
    assert chars(s.doc)[-1][3] - 50 == pytest.approx(w * 2.25, rel=0.01)


def test_preview_leaves_the_document_alone(sess, tmp_path):
    s = sess(BODY)
    before = chars(s.doc)
    p = s.preview(pick(s, "1234"), "1234", "align_left", 2.0, tmp_path / "pv", True,
                  style={"width": 2.0, "height": 2.0})
    assert p["status"] == "ok" and p["h"] > 40
    assert chars(s.doc) == before


def test_a_project_keeps_the_size_and_older_versions_refuse_it(sess, tmp_path):
    s = sess(BODY)
    plain = s.save_project(tmp_path / "plain")
    s.commit(pick(s, "1234"), "1234", "align_left", True, style={"width": 1.5, "height": 1.2})
    styled = s.save_project(tmp_path / "styled")

    def manifest(p):
        with zipfile.ZipFile(p) as z:
            return json.loads(z.read("manifest.json"))["format_version"]

    assert manifest(plain) == 1 and manifest(styled) == 2
    _, recs = EditSession.read_project(styled)
    assert recs[0].style == {"width": 1.5, "height": 1.2}
    bad = tmp_path / "bad.zip"
    with zipfile.ZipFile(styled) as z, zipfile.ZipFile(bad, "w") as o:
        for n in z.namelist():
            o.writestr(n, z.read(n).replace(b'"width": 1.5', b'"width": 1e9'))
    with pytest.raises(SessionError):
        EditSession.read_project(bad)


def test_slanted_text_is_refused(sess):
    s = sess("BT /helv 12 Tf 0.866 0.5 -0.5 0.866 100 100 Tm (Slanted) Tj ET")
    sel = s.select(0, 103, 106, "word")
    assert sel.text == "Slanted"
    res, _ = s.commit(sel, "Slanted", "align_left", style={"width": 2.0})
    assert res["status"] == "unsupported" and "slant" in res["detail"]


# ---------------------------------------------------------------- text that runs up or down

TEXT = "中華民國一百號"
TM = {"vertical": "1 0 0 1 {x} 350", "down": "0 -1 1 0 {x} 350", "up": "0 1 -1 0 {x} 60"}


def make_vertical(path, kind, state="", texts=((250, TEXT), (200, "第二段文字")), rotate=0):
    """Columns in a real vertical font, or lines of horizontal text turned by 90 degrees."""
    d = pymupdf.open()
    page = d.new_page(width=300, height=400)
    xref = page.insert_font(fontname="H", fontfile=str(SANS))
    font = pymupdf.Font(fontfile=str(SANS))
    page.insert_text((10, 10), " ", fontname="H")
    if kind == "vertical":
        d.xref_set_key(xref, "Encoding", "/Identity-V")
    out = ""
    for x, t in texts:
        hexa = "".join(f"{font.has_glyph(ord(c)):04X}" for c in t)
        out += f"BT {state} /H 16 Tf {TM[kind].format(x=x)} Tm <{hexa}> Tj ET "
    d.update_stream(page.get_contents()[0], out.encode())
    page.set_rotation(rotate)
    d.save(path)
    d.close()
    return path


@pytest.fixture
def column(tmp_path):
    if not SANS.exists():
        pytest.skip("test font missing")
    opened = []

    def go(kind, **kw):
        s = EditSession(make_vertical(tmp_path / f"v{len(opened)}.pdf", kind, **kw), tmp_path / f"vw{len(opened)}")
        opened.append(s)
        return s

    yield go
    for s in opened:
        s.close()


def pick_op(s, op, mode="line"):
    b = s.editor.page_model(0).by_op[op][0].bbox
    p = pymupdf.Point((b[0] + b[2]) / 2, (b[1] + b[3]) / 2) * ~s.doc[0].transformation_matrix
    return s.select(0, p.x, p.y, mode)


def cells(s, frame=None):
    """(char, start along the text, line position, em) of every glyph."""
    from reglyph_core.document.pdf.editor import Frame
    m = s.editor.page_model(0)
    f = Frame.of(m.glyphs[0])
    return [(g.char, f.rect(g.bbox)[0], f.base(g), f.em(g)) for g in m.glyphs]


@pytest.mark.parametrize("kind", list(TM))
def test_text_running_down_or_up_can_be_selected(column, kind):
    s = column(kind)
    sel = pick_op(s, 0)
    assert sel.text == TEXT
    x0, y0, x1, y1 = sel.rect
    assert x1 - x0 == pytest.approx(16, abs=0.1) and y1 - y0 == pytest.approx(16 * len(TEXT), abs=0.1)
    assert sel.direction == ((0, 1) if kind == "up" else (0, -1))


@pytest.mark.parametrize("kind", list(TM))
@pytest.mark.parametrize("state", ["", "1.5 Tc", "80 Tz"])
def test_text_running_down_or_up_can_grow(column, kind, state):
    s = column(kind, state=state)
    old = cells(s)
    new = TEXT + TEXT
    res, _ = s.commit(pick_op(s, 0), new)
    assert res["status"] == "ok", res
    now = cells(s)
    assert "".join(c[0] for c in now) == new + "第二段文字"
    step = old[1][1] - old[0][1]
    for i, c in enumerate(now[:len(new)]):
        assert c[1] == pytest.approx(old[0][1] + i * step, abs=0.05) and c[2] == pytest.approx(old[0][2], abs=0.01)
    for a, b in zip(old[len(TEXT):], now[len(new):]):  # the other column does not move
        assert a == (b[0], *(pytest.approx(v, abs=0.02) for v in b[1:]))
    res, _ = s.commit(pick_op(s, 0), new * 2)  # 28 characters of 16 pt on a 400 pt page
    assert res["status"] == "overflow" and res["overflow_axis"] == "x" and res["overflow_pt"] > 5


@pytest.mark.parametrize("kind", list(TM))
def test_text_running_down_or_up_wraps_into_columns(column, kind, tmp_path):
    s = column(kind, texts=((100 if kind == "up" else 250, TEXT),))
    first = cells(s)[0]
    new = TEXT * 3
    res, _ = s.commit(pick_op(s, 0), new, style={"box_width_pt": 16 * 8 + 1})
    assert res["status"] == "ok" and res["lines"] == 3
    now = cells(s)
    assert "".join(c[0] for c in now) == new
    for i, c in enumerate(now):
        assert c[1] == pytest.approx(first[1] + (i % 8) * 16, abs=0.05)
    cols = [now[k][2] for k in (0, 8, 16)]
    assert cols[0] == pytest.approx(first[2], abs=0.01)
    assert cols[1] - cols[0] == pytest.approx(cols[2] - cols[1], abs=0.01) and 18 < cols[1] - cols[0] < 28
    xs = [s.editor.page_model(0).glyphs[k].bbox[0] for k in (0, 8)]
    assert (xs[1] > xs[0]) == (kind == "up")  # columns follow to the left when the text runs down
    out = tmp_path / "o.pdf"
    s.save_as(out)
    assert s.verify_saved(out)["ok"]
    with pdfium.PdfDocument(str(out)) as d:  # another engine puts the ink in the same place
        import numpy as np
        a = np.asarray(d[0].render(scale=2).to_pil().convert("L")) < 128
    pix = pymupdf.open(out)[0].get_pixmap(matrix=pymupdf.Matrix(2, 2), colorspace=pymupdf.csGRAY)
    b = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.w) < 128
    for axis in (0, 1):
        ia, ib = (np.nonzero(v.any(axis))[0] for v in (a, b))
        assert abs(ia[0] - ib[0]) <= 2 and abs(ia[-1] - ib[-1]) <= 2


@pytest.mark.parametrize("kind", list(TM))
def test_width_and_height_are_those_seen(column, kind):
    s = column(kind)
    old = cells(s)
    res, _ = s.commit(pick_op(s, 0), TEXT, style={"width": 1.5, "height": 1.25})
    assert res["status"] == "ok"
    now = cells(s)
    assert now[0][3] == pytest.approx(16 * 1.5, abs=0.05)
    assert now[1][1] - now[0][1] == pytest.approx(16 * 1.25, abs=0.05)
    for a, b in zip(old[len(TEXT):], now[len(TEXT):]):
        assert a == (b[0], *(pytest.approx(v, abs=0.02) for v in b[1:]))


def test_columns_into_the_next_column_are_refused(column):
    s = column("vertical")
    res, _ = s.commit(pick_op(s, 0), TEXT * 4, style={"box_width_pt": 16 * 7 + 1.0})
    assert res["status"] == "overflow" and res["overflow_axis"] == "y"


def test_horizontal_text_below_a_column_stops_it(tmp_path, column):
    s = column("vertical")
    data = s.doc.xref_stream(s.doc[0].get_contents()[0])
    s.close()
    d = pymupdf.open(tmp_path / "v0.pdf")
    page = d[0]
    d.update_stream(page.get_contents()[0], data)
    page.insert_text((220, 200), "Horizontal", fontname="helv", fontsize=12)
    d.save(tmp_path / "mixed.pdf")
    s = EditSession(tmp_path / "mixed.pdf", tmp_path / "mw")
    try:
        ops = [o.ordinal for o in s.editor.page_model(0).ops if s.editor.op_text(0, o.ordinal) == TEXT]
        res, _ = s.commit(pick_op(s, ops[0]), TEXT * 2)
        assert res["status"] == "overflow" and res["overflow_pt"] > 30
    finally:
        s.close()


def test_vertical_undo_and_amend(column):
    s = column("vertical")
    s.commit(pick_op(s, 0), TEXT + "中")
    s.commit(pick_op(s, 0), TEXT + "中華")
    assert len(s.records) == 1 and "".join(c[0] for c in cells(s)).startswith(TEXT + "中華第")
    s.undo()
    s.undo()
    assert "".join(c[0] for c in cells(s)) == TEXT + "第二段文字"


def test_vertical_metrics_arrays():
    from reglyph_core.document.pdf.font_codec import _parse_w2_array
    assert _parse_w2_array("[ 1 [ -900 500 880 -800 400 870 ] 7 8 -500 250 880 ]") == {
        1: (-900, 500, 880), 2: (-800, 400, 870), 7: (-500, 250, 880), 8: (-500, 250, 880)}
    assert _parse_w2_array("[ 1 [ -900 500") == {} and _parse_w2_array("[0 999999999 -1 2 3]") == {}


# ---------------------------------------------------------------- making room, and moving


def at(s, text):
    """Where ``text`` starts and ends (pt) and its baseline."""
    all_ = chars(s.doc)
    k = "".join(c[0] for c in all_).index(text)
    return all_[k][1], all_[k + len(text) - 1][3], all_[k][2]


PUSH = {"push": True}


@pytest.mark.parametrize("content", [
    "BT /helv 12 Tf 50 200 Td (Total 1234 units left) Tj 0 -60 Td (Below) Tj ET",
    "BT /helv 12 Tf 50 200 Td (Total 1234) Tj ( units left) Tj 0 -60 Td (Below) Tj ET",
    "BT /helv 12 Tf 50 200 Td (Total ) Tj (1234) Tj ET BT /helv 12 Tf 1 0 0 1 109 200 Tm (units ) Tj ET "
    "BT /helv 12 Tf 1 0 0 1 138 200 Tm (left) Tj ET BT /helv 12 Tf 50 140 Td (Below) Tj ET",
    # the text that follows is drawn first
    "BT /helv 12 Tf 1 0 0 1 109 200 Tm (units left) Tj ET BT /helv 12 Tf 50 200 Td (Total 1234) Tj ET "
    "BT /helv 12 Tf 50 140 Td (Below) Tj ET",
])
def test_longer_text_moves_what_follows_on(sess, content, tmp_path):
    s = sess(content)
    old = {t: at(s, t) for t in ("Total", "1234", "units", "left", "Below")}
    sel = pick(s, "1234")
    assert s.commit(sel, "123456789", "align_left")[0]["status"] == "overflow"  # only when asked to
    res, _ = s.commit(sel, "123456789", "align_left", style=PUSH)
    assert res["status"] == "ok" and res["pushed_pt"] > 30
    now = {t: at(s, t) for t in ("Total", "123456789", "units", "left", "Below")}
    for t in ("Total", "Below"):
        assert now[t] == pytest.approx(old[t], abs=0.02)
    for t in ("units", "left"):
        assert now[t][0] - old[t][0] == pytest.approx(res["pushed_pt"], abs=0.05)
    gap = old["units"][0] - old["1234"][1]
    assert now["units"][0] - now["123456789"][1] == pytest.approx(gap, abs=0.05)
    out = tmp_path / "p.pdf"
    s.save_as(out)
    assert s.verify_saved(out)["ok"]
    s.undo()
    assert at(s, "units") == pytest.approx(old["units"], abs=0.02)


def test_text_that_fits_moves_nothing_and_is_recorded_plainly(sess):
    s = sess("BT /helv 12 Tf 50 200 Td (Total 1234) Tj 200 0 Td (Next) Tj ET")
    res, _ = s.commit(pick(s, "1234"), "123456789", "align_left", style=PUSH)
    assert res["status"] == "ok" and res["pushed_pt"] == 0 and s.records[0].style is None


def test_another_column_is_not_moved(sess):
    s = sess("BT /helv 12 Tf 50 200 Td (Total 1234) Tj 100 0 Td (Next) Tj ET")
    res, _ = s.commit(pick(s, "1234"), "1234567890123456", "align_left", style=PUSH)
    assert res["status"] == "overflow" and res["pushed_pt"] == 0


def test_no_room_even_after_moving_is_still_refused(sess):
    s = sess("BT /helv 12 Tf 50 200 Td (Total 1234 units) Tj 120 0 Td (Next) Tj ET")
    res, rep = s.commit(pick(s, "1234"), "1234567890123", "align_left", style=PUSH)
    assert res["status"] == "overflow" and 1 < res["overflow_pt"] < 40 and not rep.page_revs


def test_pushing_again_starts_from_the_original(sess):
    s = sess("BT /helv 12 Tf 50 200 Td (1234 units) Tj ET")
    old = at(s, "units")
    s.commit(pick(s, "1234"), "123456", "align_left", style=PUSH)
    s.commit(pick(s, "123456"), "12345", "align_left", style=PUSH)
    assert len(s.records) == 1
    digit = 12 * 0.556
    assert at(s, "units")[0] - old[0] == pytest.approx(digit, abs=0.05)
    s.commit(pick(s, "12345"), "123", "align_left", style=PUSH)
    assert at(s, "units") == pytest.approx(old, abs=0.02)


@pytest.mark.parametrize("kind", list(TM))
def test_a_column_makes_room_too(column, kind):
    s = column(kind)
    old = cells(s)
    sel = pick_op(s, 0)
    part = type(sel)(**{**sel.__dict__, "start": 2, "end": 4, "text": TEXT[2:4]})
    res, _ = s.commit(part, "民國民國", "align_left", style=PUSH)
    assert res["status"] == "ok" and res["pushed_pt"] == pytest.approx(32, abs=0.1)
    now = cells(s)
    assert "".join(c[0] for c in now) == "中華民國民國一百號第二段文字"
    for i in range(9):
        assert now[i][1] == pytest.approx(old[0][1] + 16 * i, abs=0.05) and now[i][2] == pytest.approx(old[0][2])
    for a, b in zip(old[7:], now[9:]):
        assert b[1:] == pytest.approx(a[1:], abs=0.02)


def test_moved_text_leaves_the_rest_alone(sess, tmp_path):
    s = sess(BODY)
    old = {t: at(s, t) for t in ("Total", "1234", "units", "Below")}
    res, _ = s.commit(pick(s, "1234"), "1234", "align_left", style={"dx_pt": 40.0, "dy_pt": -70.0})
    assert res["status"] == "ok"
    # (drawn in the same order, so still found by the same text)
    x0, x1, y = at(s, "1234")
    assert (x0, x1, y) == pytest.approx((old["1234"][0] + 40, old["1234"][1] + 40, old["1234"][2] - 70), abs=0.02)
    for t in ("Total", "units", "Below"):
        assert at(s, t) == pytest.approx(old[t], abs=0.02)
    s.save_as(tmp_path / "m.pdf")
    assert not s.verify_saved(tmp_path / "m.pdf")["outside"]


def test_moving_onto_text_or_off_the_page_is_refused(sess):
    s = sess(BODY)
    sel = pick(s, "1234")
    assert s.commit(sel, "1234", "align_left", style={"dx_pt": -30.0, "dy_pt": 60.0})[0]["status"] == "overflow"
    assert s.commit(sel, "1234", "align_left", style={"dx_pt": -30.0})[0]["status"] == "overflow"  # on "Total"
    assert s.commit(sel, "1234", "align_left", style={"dx_pt": 900.0})[0]["status"] == "overflow"


@pytest.mark.parametrize("kind", list(TM))
@pytest.mark.parametrize("rotate", [0, 90])
def test_a_column_moves_as_dragged_on_the_screen(column, kind, rotate):
    s = column(kind, rotate=rotate, texts=((150, TEXT),))
    turn = s.doc[0].rotation_matrix

    def seen():
        m = s.editor.page_model(0)
        c = [pymupdf.Rect(g.bbox) * turn for g in m.glyphs]
        return [((r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2) for r in c]

    old = seen()
    res, _ = s.commit(pick_op(s, 0), TEXT, style={"dx_pt": 20.0, "dy_pt": 15.0})
    assert res["status"] == "ok", res
    for a, b in zip(old, seen()):
        assert b == pytest.approx((a[0] + 20, a[1] + 15), abs=0.05)


# ---------------------------------------------------------------- breaking lines


def lines(text, box, wide=1.0):
    return [text[a:b] for a, b in wrap(text, [wide] * len(text), box)]


def test_latin_words_and_numbers_stay_whole():
    assert lines("pay 12,345.67 now", 10) == ["pay ", "12,345.67 ", "now"]
    assert lines("abcdefgh", 3) == ["abc", "def", "gh"]


def test_chinese_breaks_anywhere_but_not_before_a_mark():
    assert lines("合計金額新臺幣", 3) == ["合計金", "額新臺", "幣"]
    assert lines("合計金，額", 3) == ["合計", "金，額"]
    assert lines("合計（金額）", 3) == ["合計", "（金", "額）"]


@pytest.mark.skipif(not SANS.exists(), reason="test font missing")
def test_a_wrapped_chinese_text_passes_the_saved_file_check(tmp_path):
    """Text extraction puts a blank where a Chinese line was broken."""
    d = pymupdf.open()
    page = d.new_page(width=400, height=300)
    page.insert_font(fontname="H", fontfile=str(SANS))
    page.insert_text((50, 60), "備註急件三日內送達", fontname="H", fontsize=12)
    d.save(tmp_path / "c.pdf")
    s = EditSession(tmp_path / "c.pdf", tmp_path / "w")
    try:
        res, _ = s.commit(s.select(0, 55, 244, "line"), "備註急件三日內送達急件備註", "align_left",
                          style={"box_width_pt": 50.0})
        assert res["status"] == "ok" and res["lines"] == 4, res
        s.save_as(tmp_path / "o.pdf")
        assert s.verify_saved(tmp_path / "o.pdf")["ok"]
    finally:
        s.close()


def test_no_character_is_lost_and_damage_is_refused():
    for box in (0.5, 1, 4, 7, None):
        assert "".join(lines("a  b 中文，（混排）text 123", box)) == "a  b 中文，（混排）text 123"
    for bad in ({"width": "2"}, {"height": float("nan")}, {"box_width_pt": -1}, {"dx_pt": 1e9}, {"push": 1}):
        with pytest.raises(ValueError):
            TextStyle.of(bad)
