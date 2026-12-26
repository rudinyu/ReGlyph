"""Text that several operators draw: found, selected and edited as one piece."""

from __future__ import annotations

import json
import os
import zipfile
from pathlib import Path

import pymupdf
import pytest

from reglyph_core.document.pdf.editor import Anchor, EditStatus, PdfEditor
from reglyph_core.session.edit_session import EditRecord, EditSession, SessionError

SANS = Path(os.environ.get("REGLYPH_TEST_FONT_DIR", Path.home() / "Library" / "Fonts")) / "SourceHanSansTC-Regular.otf"
HELV = pymupdf.Font("helv")


def make(path, content: str, font: Path | None = None, rotate: int = 0):
    d = pymupdf.open()
    page = d.new_page(width=400, height=300)
    page.insert_text((1, 1), " ", fontname="helv")
    if font:
        page.insert_font("han", fontfile=str(font))
    d.update_stream(page.get_contents()[0], content.encode())
    page.set_rotation(rotate)
    d.save(path)
    d.close()
    return path


def exploded(text: str, x: float = 50, y: float = 200, size: float = 12, spread: float = 0.0) -> str:
    """Every character in an operator of its own, placed with Td."""
    out, last = [f"BT /helv {size} Tf {x} {y} Td"], 0.0
    for ch in text:
        esc = "\\" + ch if ch in "()\\" else ch
        out.append(f"{last:.4f} 0 Td ({esc}) Tj")
        last = HELV.text_length(ch, size) + spread
    return "\n".join([*out, "ET"])


def chars(doc, pno=0):
    return [(chr(c[0]), round(c[2][0], 2), round(c[2][1], 2)) for s in doc[pno].get_texttrace() for c in s["chars"]]


def line(doc, y, tol=1.0):
    return "".join(c for c, _, cy in sorted(chars(doc), key=lambda v: v[1]) if abs(cy - y) < tol)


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


def found(s, text):
    m, _ = s.find(text)
    return [x.selection for x in m]


def one(s, text):
    sels = found(s, text)
    assert len(sels) == 1, (text, sels)
    return sels[0]


def test_single_glyph_operators_read_and_edit_as_one(sess):
    s = sess(exploded("Total 12,345 due"))
    sel = one(s, "12,345")
    assert sel.end_op == sel.op + 5
    before = {c: x for c, x, _ in chars(s.doc)[-3:]}
    r, _ = s.commit(sel, "12,999", "align_left")
    assert r["status"] == "ok"
    assert line(s.doc, 100) == "Total 12,999 due"
    assert {c: x for c, x, _ in chars(s.doc)[-3:]} == before
    assert "Total 12,999 due" in s.doc[0].get_text()
    s.undo()
    assert line(s.doc, 100) == "Total 12,345 due"
    s.redo()
    assert line(s.doc, 100) == "Total 12,999 due"


@pytest.mark.parametrize("parts", [("@", "999.10"), ("@9", "99.10"), ("@999", ".10")])
def test_amount_split_from_its_sign_grows_by_a_digit(sess, parts):
    w = HELV.text_length(parts[0], 12)
    s = sess(f"BT /helv 12 Tf 50 200 Td ({parts[0]}) Tj {w:.4f} 0 Td ({parts[1]}) Tj ET")
    sel = one(s, "@999.10")
    r, _ = s.commit(sel, "@2222.10", "align_left")
    assert r["status"] == "ok"
    assert line(s.doc, 100) == "@2222.10"
    xs = [x for _, x, _ in chars(s.doc)]
    want = [50 + HELV.text_length("@2222.10"[:i], 12) for i in range(8)]
    assert xs == pytest.approx(want, abs=0.05)


def test_click_on_a_split_amount_selects_the_number(sess):
    w = HELV.text_length("@9", 12)
    s = sess(f"BT /helv 12 Tf 50 200 Td (@9) Tj {w:.4f} 0 Td (99.10) Tj ET")
    sel = s.select(0, 50 + w + 3, 203)
    assert (sel.text, sel.kind) == ("999.10", "number")
    assert s.select(0, 50 + w + 3, 203, "line").text == "@999.10"
    r, _ = s.commit(sel, "2222.10", "align_left")
    assert r["status"] == "ok" and line(s.doc, 100) == "@2222.10"


def test_new_text_is_one_operator_and_can_be_edited_again(sess):
    s = sess(exploded("Total 12,345 due"))
    s.commit(one(s, "12,345"), "12,999", "align_left")
    sel = one(s, "12,999")
    assert sel.end_op is None
    s.commit(sel, "77,777", "align_left")
    assert len(s.records) == 1 and s.records[0].end_op is not None  # amended, not stacked
    assert line(s.doc, 100) == "Total 77,777 due"
    s.set_enabled(s.records[0].id, False)
    assert line(s.doc, 100) == "Total 12,345 due"


def test_text_around_the_selection_keeps_its_place_when_parts_share_operators(sess):
    a, b = "Sum 12", "345 due"
    s = sess(f"BT /helv 12 Tf 50 200 Td ({a}) Tj {HELV.text_length(a, 12):.4f} 0 Td ({b}) Tj ET")
    before = chars(s.doc)
    s.commit(one(s, "12345"), "999", "align_left")
    after = chars(s.doc)
    assert after[:4] == before[:4] and after[-4:] == before[-4:]
    assert line(s.doc, 100) == "Sum 999 due"


def test_operators_without_a_move_between_them(sess):
    s = sess("BT /helv 12 Tf 50 200 Td (Sum 12) Tj (345) Tj ( due) Tj ET")
    before = chars(s.doc)
    s.commit(one(s, "12345"), "99999", "align_left")
    assert chars(s.doc)[-4:] == before[-4:] and line(s.doc, 100) == "Sum 99999 due"


@pytest.mark.parametrize("layout", ["align_right", "align_center", "align_decimal", "fit_box"])
def test_layouts(sess, layout):
    s = sess(exploded("123.45", x=150, spread=0.3))
    old = chars(s.doc)
    r, _ = s.commit(one(s, "123.45"), "9123.45", layout, allow_overflow=True)
    assert r["status"] == "ok"
    new = chars(s.doc)
    assert "".join(c for c, *_ in new) == "9123.45"
    if layout == "align_decimal":
        assert new[4][1] == pytest.approx(old[3][1], abs=0.05)
    if layout == "align_right":
        assert new[-1][1] == pytest.approx(old[-1][1], abs=0.1)
    if layout == "fit_box":
        assert new[0][1] == pytest.approx(old[0][1], abs=0.05)


def test_size_wrap_move_and_push(sess):
    body = exploded("Total 123 due")
    s = sess(body)
    r, _ = s.commit(one(s, "123"), "123456", "align_left", style={"push": True})
    assert r["status"] == "ok" and r["pushed_pt"] > 0
    assert line(s.doc, 100) == "Total 123456 due"
    s = sess(body)
    r, _ = s.commit(one(s, "123"), "123", "align_left", style={"dy_pt": 40.0})
    assert r["status"] == "ok" and line(s.doc, 140) == "123"
    s = sess(body)
    r, _ = s.commit(one(s, "123"), "123", "align_left", style={"width": 0.8, "height": 1.5})
    assert r["status"] == "ok" and line(s.doc, 100) == "Total 123 due"


WORD = "q 0 0 400 300 re W* n BT /helv 12 Tf 1 0 0 1 {x} 200 Tm 0 g 0 G [({t})] TJ ET Q"


def test_word_style_pieces_each_with_their_own_clip(sess):
    s = sess("\n".join([WORD.format(x=50, t="12"), WORD.format(x=50 + HELV.text_length("12", 12), t="345")]))
    s.commit(one(s, "12345"), "98765", "align_left")
    assert line(s.doc, 100) == "98765"


W = HELV.text_length("12", 12)


@pytest.mark.parametrize("between", [
    "{w} 0 Td 1 0 0 rg",  # another colour
    "{w} 0 Td /helv 11 Tf",
    "{w} 0 Td 1 Tc",
    "{w} 0 Td 1 Tr",
    "{w} 2 Td",  # another line
    "{w2} 0 Td",  # a word space
    "0.3 0 Td",  # drawn again
    "ET 0 0 10 10 re f BT 1 0 0 1 {x} 200 Tm",  # something is drawn in between
    "ET /Span <</MCID 1>> BDC BT 1 0 0 1 {x} 200 Tm",
    "ET q 60 190 80 30 re W n BT 1 0 0 1 {x} 200 Tm",  # another clip
    "1.2 0 0 1 {x} 200 Tm",
], ids=range(11))
def test_what_does_not_go_together(sess, between):
    gap = between.format(w=f"{W:.4f}", w2=f"{W + 3.4:.4f}", x=f"{50 + W:.4f}")
    s = sess(f"BT /helv 12 Tf 1 0 0 1 50 200 Tm (12) Tj {gap} (345) Tj ET")
    assert found(s, "12345") == []
    assert found(s, "345")


def test_redundant_state_between_parts_is_no_hindrance(sess):
    s = sess(f"BT /helv 12 Tf 50 200 Td (12) Tj 0 g 0 Tc /helv 12 Tf {W:.4f} 0 Td (345) Tj ET")
    assert one(s, "12345")


def test_small_jitter_is_accepted_and_text_boxes_join(sess):
    s = sess(f"BT /helv 12 Tf 50 200 Td (12) Tj {W:.4f} 0.3 Td (345) Tj ET")
    assert one(s, "12345")
    assert len(s.text_objects(0)) == 1


def test_replace_all_twice_in_one_run(sess):
    s = sess(exploded("12 and 12 and 12"))
    res, _ = s.replace_all(found(s, "12"), "7", "align_left")
    assert [r["status"] for r in res] == ["ok"] * 3
    assert line(s.doc, 100) == "7 and 7 and 7"
    s.undo()
    assert line(s.doc, 100) == "12 and 12 and 12"


def test_replace_all_where_matches_share_operators(sess):
    parts = ["a1", "2b", "a1", "2b", "a1", "2b"]
    body = "".join(f"({p}) Tj " for p in parts)
    s = sess(f"BT /helv 12 Tf 50 200 Td {body} ET")
    res, _ = s.replace_all(found(s, "12"), "34", "align_left")
    assert [r["status"] for r in res] == ["ok"] * 3
    assert line(s.doc, 100) == "a34ba34ba34b"


def test_dry_run_and_refusal_leave_the_page_alone(tmp_path):
    doc = pymupdf.open(make(tmp_path / "a.pdf", exploded("Total 123 due")))
    ed = PdfEditor(doc)
    x = doc[0].get_contents()[0]
    before = doc.xref_stream(x)
    run = ed.runs(0)[0]
    a = ed.anchor_in(0, run, 6, 9)
    assert ed.replace(a, "124", dry_run=True).status == EditStatus.OK
    assert ed.replace(a, "123456789").status == EditStatus.OVERFLOW
    assert ed.replace(a, "中").status == EditStatus.MISSING_GLYPH
    assert doc.xref_stream(x) == before and not ed.touched_pages()
    assert ed.replace(Anchor(0, a.op, 0, 3, "xyz", a.end_op), "1").status == EditStatus.CONFLICT


@pytest.mark.parametrize("angle", [90, 180, 270])
def test_turned_text(sess, angle):
    m = {90: "0 1 -1 0", 180: "-1 0 0 -1", 270: "0 -1 1 0"}[angle]
    body = exploded("Sum 12345", x=0, y=0).replace("BT /helv 12 Tf 0 0 Td", f"BT /helv 12 Tf {m} 200 150 Tm")
    s = sess(body)
    r, _ = s.commit(one(s, "12345"), "54321", "align_left")
    assert r["status"] == "ok" and "".join(c for c, *_ in chars(s.doc)) == "Sum 54321"


def test_project_with_runs_has_its_own_format(sess, tmp_path):
    s = sess(exploded("Total 12,345 due"))
    s.commit(one(s, "Total"), "Sum", "align_left")
    p = Path(s.save_project(tmp_path / "p"))
    with zipfile.ZipFile(p) as z:
        assert json.loads(z.read("manifest.json"))["format_version"] == 4
    _, recs = EditSession.read_project(p)
    s2 = sess(exploded("Total 12,345 due"))
    s2.load_records(recs)
    assert chars(s2.doc) == chars(s.doc) and line(s2.doc, 100) == "Sum 12,345 due"


def test_project_with_a_damaged_run_is_refused(sess, tmp_path):
    s = sess(exploded("12,345"))
    s.commit(one(s, "12,345"), "12,999", "align_left")
    s.records[0] = EditRecord(**{**s.records[0].__dict__, "end_op": "x"})
    p = s.save_project(tmp_path / "p")
    with pytest.raises(SessionError):
        EditSession.read_project(p)


def test_project_without_runs_keeps_the_old_format(sess, tmp_path):
    s = sess("BT /helv 12 Tf 50 200 Td (Total 123) Tj ET")
    s.commit(one(s, "123"), "124", "align_left")
    with zipfile.ZipFile(s.save_project(tmp_path / "p")) as z:
        assert json.loads(z.read("manifest.json"))["format_version"] == 1


PUSH = {"push": True}


def at_right_edge(text: str, parts: list[str] | None = None, right: float = 399.0) -> str:
    """``text`` ending at the right edge of the page, in one operator or in ``parts``."""
    x = right - HELV.text_length(text, 12)
    out, last = [f"BT /helv 12 Tf {x:.4f} 200 Td"], 0.0
    for p in parts or [text]:
        out.append(f"{last:.4f} 0 Td ({p}) Tj")
        last = HELV.text_length(p, 12)
    return " ".join([*out, "ET"])


@pytest.mark.parametrize("parts", [["@999.10"], ["@", "999.10"], ["@", "9", "9", "9", ".", "1", "0"]])
def test_amount_at_the_right_edge_grows_left_and_takes_its_sign_along(sess, parts):
    s = sess(at_right_edge("@999.10", parts))
    old = chars(s.doc)
    sel = s.select(0, old[1][1] + 3, 203)
    assert sel.text == "999.10"
    r, _ = s.commit(sel, "2222.10", None, style=PUSH)
    digit = HELV.text_length("2", 12)
    assert r["status"] == "ok" and r["pushed_pt"] == pytest.approx(-digit, abs=0.05)
    new = chars(s.doc)
    assert line(s.doc, 100) == "@2222.10"
    assert new[-1][1] == pytest.approx(old[-1][1], abs=0.05)  # the right edge stays
    at = {c: x for c, x, _ in new}
    assert at["@"] == pytest.approx(old[0][1] - digit, abs=0.05)
    # the same from the record, and again for a longer amount in its place
    s.set_enabled(s.records[0].id, False)
    assert chars(s.doc) == old
    s.set_enabled(s.records[0].id, True)
    assert chars(s.doc) == new
    r, _ = s.commit(s.select(0, new[-1][1] + 1, 203), "3333.10", None, style=PUSH)
    assert r["status"] == "ok" and line(s.doc, 100) == "@3333.10"
    assert chars(s.doc)[-1][1] == pytest.approx(old[-1][1], abs=0.05)


def test_what_stands_apart_on_the_left_stays_and_stops_the_move(sess):
    x = 399 - HELV.text_length("@999.10", 12)
    label = f"BT /helv 12 Tf {x - 20 - HELV.text_length('Price', 12):.4f} 200 Td (Price) Tj ET "
    s = sess(label + at_right_edge("@999.10"))
    old = chars(s.doc)
    r, _ = s.commit(one(s, "999.10"), "2222.10", "align_right", style=PUSH)
    assert r["status"] == "ok" and chars(s.doc)[:5] == old[:5]
    s = sess(label + at_right_edge("@999.10"))
    r, _ = s.commit(one(s, "999.10"), "999999999.10", "align_right", style=PUSH)
    assert r["status"] == "overflow"


def test_words_at_the_right_edge_do_not_move_the_line(sess):
    s = sess(at_right_edge("some long words here"))
    r, _ = s.commit(one(s, "here"), "herewith", None, style=PUSH)
    assert r["status"] == "overflow"


def test_a_click_just_beside_text_takes_it(sess):
    s = sess("BT /helv 12 Tf 50 200 Td (@999.10) Tj ET")
    end = 50 + HELV.text_length("@999.10", 12)
    assert s.select(0, end + 2, 203).text == "999.10"
    assert s.select(0, end + 12, 203) is None


@pytest.mark.skipif(not SANS.exists(), reason="needs Source Han Sans TC")
def test_split_text_takes_missing_characters_from_an_installed_font(tmp_path):
    from reglyph_core.fonts.index import FontIndex

    index = FontIndex(tmp_path / "fonts.sqlite", [SANS.parent])
    index.rebuild()
    s = EditSession(make(tmp_path / "f.pdf", exploded("Total 12,345 due")), tmp_path / "w", font_index=index)
    try:
        old = chars(s.doc)
        r, _ = s.commit(one(s, "12,345"), "\u4e00\u4e8c", "align_left")
        assert r["status"] == "ok" and r["fallback_font"]
        assert "Total \u4e00\u4e8c" in line(s.doc, 100, 3) and chars(s.doc)[-3:] == old[-3:]
    finally:
        s.close()


def amounts(*lines: tuple[str, float, float], extra: str = "") -> str:
    """(text, right edge, height on the page) each on a line of its own, and other content."""
    return extra + "\n".join(f"BT /helv 12 Tf {x - HELV.text_length(t, 12):.4f} {y} Td ({t}) Tj ET" for t, x, y in lines)


def grow(s, text="@999.10", new="2222.10", layout=None):
    """Change the number in ``text``; (layout used, right edge moved, first character moved, result)."""
    old = chars(s.doc)
    at = next(i for i in range(len(old)) if "".join(c for c, *_ in old[i:i + len(text)]) == text)
    k = at + text.index("9")
    sel = s.select(0, old[k][1] + 3, 300 - old[k][2] + 3)
    r, _ = s.commit(sel, new, layout, style=PUSH)
    if r["status"] != "ok":
        return r["layout"], None, None, r
    row = sorted(c[1] for c in chars(s.doc) if abs(c[2] - old[k][2]) < 1)
    was = sorted(c[1] for c in old if abs(c[2] - old[k][2]) < 1)
    return r["layout"], round(row[-1] - was[-1], 1), round(row[0] - was[0], 1), r


DIGIT = round(HELV.text_length("2", 12), 1)
RIGHT, LEFT, LEFT_DOT = ("align_left", DIGIT, 0.0), ("align_right", 0.0, -DIGIT), ("align_decimal", 0.0, -DIGIT)


@pytest.mark.parametrize("extra,want", [
    ("", RIGHT),  # nothing there
    ("1 w 203 150 m 203 250 l S\n", LEFT_DOT),  # a table rule
    ("0.5 w 100 190 103 20 re S\n", LEFT_DOT),  # the cell it is in
    ("BT /helv 12 Tf 203 200 Td (x1) Tj ET\n", LEFT_DOT),  # text
    ("1 w 203 150 m 203 190 l S 100 195 m 300 195 l S\n", RIGHT),  # rules that are not beside it
    ("1 w 230 150 m 230 250 l S\n", RIGHT),  # far enough away
], ids=["free", "rule", "cell", "text", "elsewhere", "far"])
def test_an_amount_grows_to_the_side_with_room(sess, extra, want):
    assert grow(sess(amounts(("@999.10", 200, 200), extra=extra)))[:3] == want


def test_figures_in_a_column_keep_their_right_end(sess):
    column = amounts(("@999.10", 200, 200), ("@12.50", 200, 180), ("1,250.00", 200, 220))
    assert grow(sess(column))[3]["suggested"] == "2,222.10"  # as the 1,250.00 of its column
    layout, right, first, r = grow(sess(column), new="2,222.10")
    assert r["status"] == "ok"
    assert (layout, right, first) == ("align_decimal", 0.0, -round(HELV.text_length("2,", 12), 1))
    s = sess("BT /helv 12 Tf 150 200 Td (@999.10) Tj ET BT /helv 12 Tf 150 180 Td (12.50) Tj ET")
    assert grow(s)[:3] == RIGHT  # set to the left: they start together


@pytest.mark.parametrize("text", ["Total @999.10", "Total 999.10"])
def test_text_on_the_left_is_not_moved_while_there_is_room_on_the_right(sess, text):
    assert grow(sess(amounts((text, 200, 200), ("@12.50", 200, 180))), text)[:3] == RIGHT
    rule = "1 w 203 150 m 203 250 l S\n"
    used, right, first, r = grow(sess(amounts((text, 200, 200), extra=rule)), text)  # only then
    assert (used, right, first) == LEFT_DOT and r["pushed_pt"] < 0


def test_with_text_on_both_sides_what_follows_makes_room(sess):
    around = "BT /helv 12 Tf 203 200 Td (x1) Tj ET BT /helv 12 Tf 110 200 Td (Total) Tj ET\n"
    s = sess(amounts(("@999.10", 200, 200), extra=around))
    assert grow(s)[0] == "align_decimal"  # "Total" stands apart: the @ has room
    s = sess(amounts(("ab 999.10", 200, 200), extra="BT /helv 12 Tf 203 200 Td (x1) Tj ET\n"))
    used, _, first, r = grow(s, "ab 999.10")
    assert (used, first) == ("align_left", 0.0) and r["pushed_pt"] > 0


def test_a_number_too_long_for_the_page_is_refused(sess):
    s = sess(amounts(("@999.10", 200, 200)))
    r = grow(s, new="9" * 70)[3]
    assert r["status"] == "overflow" and not s.records


@pytest.mark.parametrize("layout,want", [("align_left", RIGHT), ("align_right", LEFT)])
def test_the_side_asked_for_is_used(sess, layout, want):
    column = [("@999.10", 200, 200), ("@12.50", 200, 180)]
    assert grow(sess(amounts(*column)), layout=layout)[:3] == want
    edge = sess(amounts(("@999.10", 399, 200)))  # no way out to the other side
    r = grow(edge, layout=layout)[3]
    assert r["status"] == ("overflow" if layout == "align_left" else "ok")


def test_another_side_the_second_time(sess):
    s = sess(amounts(("@999.10", 200, 200)))
    assert grow(s)[:3] == RIGHT
    x = [c for c in chars(s.doc) if c[0] == "2"][0][1]
    end = max(c[1] for c in chars(s.doc))
    r, _ = s.commit(s.select(0, x + 3, 203), "33333.10", "align_right", style=PUSH)
    assert r["status"] == "ok" and line(s.doc, 100) == "@33333.10"
    assert max(c[1] for c in chars(s.doc)) == pytest.approx(end, abs=0.05)


@pytest.mark.parametrize("before,after,yes", [
    ("", "", True), ("@", "", True), ("¥", "", True), ("￥ ", "", True), ("CN¥", "", True), ("NT$", "", True), ("HK$ ", "", True),
    ("R$", "", True), ("₩", "", True), ("₹", "", True), ("€", "", True), ("฿", "", True), ("USD ", "", True), ("≈ $", "", True),
    ("±", "%", True), ("【", "】", True), ("新臺幣", "元整", True), ("人民币 ", "元", True), ("×", "", True),
    ("Total ", "", False), ("合計：", "", False), ("• ", "", False), ("", " each", False), ("", " 個", False), ("No.", "", False),
])
def test_signs_an_amount_may_carry(before, after, yes):
    from reglyph_core.session.edit_session import is_amount_sign

    assert is_amount_sign(before, after) is yes


@pytest.mark.parametrize("sign", ["\\245", "\\200", "\\243", "#", "CN\\245", "\\261"])  # ¥ € £ # CN¥ ±
def test_more_signs_make_room_on_the_left(sess, sign):
    shown = sign.replace("\\245", "¥").replace("\\200", "€").replace("\\243", "£").replace("\\261", "±")
    width = HELV.text_length(shown + "999.10", 12)
    s = sess(f"1 w 203 150 m 203 250 l S BT /helv 12 Tf {200 - width:.4f} 200 Td ({sign}) Tj (999.10) Tj ET")
    old = chars(s.doc)
    k = next(i for i, c in enumerate(old) if c[0] == "9")
    sel = s.select(0, old[k][1] + 3, 203)
    r, _ = s.commit(sel, sel.text.replace("999", "2222"), None, style=PUSH)
    new = chars(s.doc)
    assert r["status"] == "ok" and line(s.doc, 100).endswith("2222.10")
    assert max(c[1] for c in new) == pytest.approx(old[-1][1], abs=0.05)
    assert min(c[1] for c in new) == pytest.approx(old[0][1] - HELV.text_length("2", 12), abs=0.05)


# ---------------------------------------------------------------- the box and the text in it


@pytest.mark.parametrize("grow,align,longer,want", [
    (None, None, True, ["align_left", "align_right"]), (None, None, False, ["align_left"]),
    ("left", None, True, ["align_right"]), ("right", "align_right", True, ["align_left"]),  # two things, not one
    ("left", "align_left", True, ["align_right"]), ("left", "align_left", False, ["align_left"]),
    ("right", "align_right", False, ["align_right"]), (None, "align_right", True, ["align_right", "align_left"]),
    (None, "align_center", True, ["align_center"]), ("left", "fit_box", True, ["fit_box"]),
])
def test_direction_and_alignment_are_told_apart(grow, align, longer, want):
    from reglyph_core.session.placing import Place

    assert Place(None, grow, align).candidates(longer) == want


def ends(s, y=100):
    row = [c for c in chars(s.doc) if abs(c[2] - y) < 1 and c[0] != " "]
    return round(min(c[1] for c in row), 1), round(max(c[1] + HELV.text_length(c[0], 12) for c in row), 1)


@pytest.mark.parametrize("grow", [None, "left", "right"])
@pytest.mark.parametrize("align", [None, "align_left", "align_center", "align_right"])
def test_a_shorter_text_stands_where_it_is_aligned_whatever_the_direction(sess, grow, align):
    from reglyph_core.session.placing import Place

    s = sess("BT /helv 12 Tf 150 200 Td (123456) Tj ET")
    x0, x1 = ends(s)
    r, _ = s.commit(one(s, "123456"), "999", Place(None, grow, align), style=PUSH)
    a, b = ends(s)
    assert r["status"] == "ok"
    if align == "align_right":
        assert b == pytest.approx(x1, abs=0.11)
    elif align == "align_center":
        assert (a + b) / 2 == pytest.approx((x0 + x1) / 2, abs=0.11)
    else:
        assert a == pytest.approx(x0, abs=0.11)


@pytest.mark.parametrize("align", [None, "align_left", "align_right"])
def test_a_longer_text_goes_the_way_asked_for_whatever_the_alignment(sess, align):
    from reglyph_core.session.placing import Place

    for grow, side in (("left", 1), ("right", 0)):
        s = sess("BT /helv 12 Tf 150 200 Td (123) Tj ET")
        before = ends(s)
        s.commit(one(s, "123"), "123456", Place(None, grow, align), style=PUSH)
        assert ends(s)[side] == pytest.approx(before[side], abs=0.11)


def test_lines_of_a_text_box_stand_at_any_side_of_a_box_that_grows_to_either(sess, tmp_path):
    from reglyph_core.session.placing import Place

    width = 100.0
    for grow in ("left", "right"):
        for align in ("align_left", "align_center", "align_right"):
            s = sess("BT /helv 12 Tf 150 200 Td (one two) Tj ET")
            x0, x1 = ends(s)
            left = x1 - width if grow == "left" else x0
            r, _ = s.commit(one(s, "one two"), "one two three four five", Place(None, grow, None),
                            style={"box_width_pt": width, "align": align})
            assert r["status"] == "ok" and r["lines"] == 2
            for y in (100, 100 + 12 * 1.3):
                a, b = ends(s, y)
                got = {"align_left": a - left, "align_right": left + width - b,
                       "align_center": (a + b) / 2 - left - width / 2}[align]
                assert got == pytest.approx(0, abs=0.2), (grow, align, y)
    p = s.save_project(tmp_path / "p")  # "right" and "align_right": older versions would draw it otherwise
    with zipfile.ZipFile(p) as z:
        assert json.loads(z.read("manifest.json"))["format_version"] == 6
    assert EditSession.read_project(Path(p))[1][0].style["align"] == "align_right"
