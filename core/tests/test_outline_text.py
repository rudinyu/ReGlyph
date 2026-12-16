"""Text a page draws as shapes: found, paired with the characters read, and edited."""

from __future__ import annotations

import json
import os
import zipfile
from pathlib import Path

import numpy as np
import pymupdf
import pytest

from reglyph_core.document.pdf import outline_text as ot
from reglyph_core.ocr.models import find_models
from reglyph_core.session.edit_session import EditSession, SessionError

from .test_rpc import Client

SANS = Path(os.environ.get("REGLYPH_TEST_FONT_DIR", Path.home() / "Library" / "Fonts")) / "SourceHanSansTC-Regular.otf"
pytestmark = pytest.mark.skipif(not SANS.exists(), reason="test font missing")
FACE = [str(SANS), 0, "SourceHanSansTC-Regular"]
SIZE = 20.0


def drawn(text: str, x: float = 100, y: float = 200, size: float = SIZE, one_path: bool = False, op: str = "f",
          tail: str = ""):
    """(content that draws ``text`` as shapes, its characters with their quads)."""
    out, chars = [], []
    for c in text:
        adv, box, path = ot.font_glyph(str(SANS), 0, c)
        if path:
            pts = [(o, tuple(v * size + (x if i % 2 == 0 else y) for i, v in enumerate(n))) for o, n in path]
            out.append(ot._path_text(pts).decode())
        chars.append([c, [[x, y + 0.85 * size], [x + adv * size, y + 0.85 * size], [x + adv * size, y - 0.1 * size],
                          [x, y - 0.1 * size]], 0.99])
        x += adv * size
    body = " ".join(out) + f" {op}" if one_path else "\n".join(f"{o} {op}" for o in out)
    return body + "\n" + tail, chars


def record(chars):
    a, b = chars[0][1], chars[-1][1]
    return {"quad": [a[0], b[1], b[2], a[3]], "chars": chars, "faces": [FACE]}


@pytest.fixture
def sess(tmp_path):
    opened = []

    def go(content, rotate=0):
        d = pymupdf.open()
        page = d.new_page(width=400, height=300)
        page.insert_text((1, 1), " ", fontname="helv")
        d.update_stream(page.get_contents()[0], content.encode())
        page.set_rotation(rotate)
        f = tmp_path / f"d{len(opened)}.pdf"
        d.save(f)
        d.close()
        s = EditSession(f, tmp_path / f"w{len(opened)}")
        opened.append(s)
        return s

    yield go
    for s in opened:
        s.close()


def pixels(doc, dpi=144):
    p = doc[0].get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY)
    return np.frombuffer(p.samples, np.uint8).reshape(p.h, p.w).astype(int)


def edit(s, chars, new, layout="align_left", allow=False, style=None):
    old = "".join(c for c, *_ in chars)
    return s.outline_commit(0, record(chars), old, new, layout, allow, style)[0]


def same(a, b, tol=30):
    return (np.abs(a - b) > tol).mean() < 2e-4


@pytest.mark.parametrize("one_path", [False, True])
@pytest.mark.parametrize("new", ["@2222.10", "@345.67", "@9.10", "@999.1", "@1999.10", "總計999.10"])
def test_the_new_text_looks_as_if_it_had_been_drawn_so(sess, new, one_path):
    body, chars = drawn("@999.10", one_path=one_path)
    s = sess(body)
    assert edit(s, chars, new)["status"] == "ok"
    assert same(pixels(s.doc), pixels(sess(drawn(new)[0]).doc))


def test_undo_and_toggle_restore_the_page(sess):
    body, chars = drawn("@999.10")
    s = sess(body)
    before = s.doc.xref_stream(s.doc[0].get_contents()[0])
    edit(s, chars, "@2222.10")
    after = pixels(s.doc)
    s.undo()
    assert s.doc.xref_stream(s.doc[0].get_contents()[0]) == before
    s.redo()
    assert (pixels(s.doc) == after).all()
    s.set_enabled(s.records[0].id, False)
    assert s.doc.xref_stream(s.doc[0].get_contents()[0]) == before


def test_an_edited_line_can_be_edited_again(sess):
    body, chars = drawn("@999.10")
    s = sess(body)
    edit(s, chars, "@2222.10")
    edit(s, drawn("@2222.10")[1], "@2345.10")
    assert same(pixels(s.doc), pixels(sess(drawn("@2345.10")[0]).doc))


@pytest.mark.parametrize("layout", ["align_right", "align_decimal"])
def test_layouts_keep_their_side(sess, layout):
    body, chars = drawn("999.10")
    s = sess(body)
    assert edit(s, chars, "2222.10", layout)["status"] == "ok"
    digit = ot.font_glyph(str(SANS), 0, "2")[0] * SIZE
    assert same(pixels(s.doc), pixels(sess(drawn("2222.10", x=100 - digit)[0]).doc))


def test_amount_at_the_right_edge_grows_left(sess):
    width = sum(ot.font_glyph(str(SANS), 0, c)[0] for c in "@999.10") * SIZE
    body, chars = drawn("@999.10", x=399 - width)
    s = sess(body)
    assert edit(s, chars, "@2222.10")["status"] == "ok"
    assert s.records[0].layout == "align_right"
    digit = ot.font_glyph(str(SANS), 0, "2")[0] * SIZE
    assert same(pixels(s.doc), pixels(sess(drawn("@2222.10", x=399 - width - digit)[0]).doc))


def test_what_is_beside_the_line_is_respected(sess):
    body, chars = drawn("備註", tail="")
    s = sess(body + "0.5 w 145 180 m 145 230 l S\n")  # a table rule right after it
    assert edit(s, chars, "備註欄位")["status"] == "overflow" and not s.records
    assert edit(s, chars, "備註欄位", allow=True)["status"] == "ok"
    s = sess("0.9 g 90 190 150 30 re f 0 g\n" + body)  # on a tinted ground: not in the way
    assert edit(s, chars, "備註欄位")["status"] == "ok"
    s = sess(body + "BT /helv 12 Tf 150 200 Td (next) Tj ET")
    assert edit(s, chars, "備註欄位")["status"] == "overflow"


def test_colour_and_other_shapes_stay(sess):
    body, chars = drawn("12.50")
    other, _ = drawn("other line", y=100)
    s = sess(f"1 0 0 rg {body} 0 0 1 rg {other} 0 1 0 rg 20 20 30 30 re f")
    assert edit(s, chars, "12.75")["status"] == "ok"
    want, _ = drawn("12.75")
    t = sess(f"1 0 0 rg {want} 0 0 1 rg {other} 0 1 0 rg 20 20 30 30 re f")
    a, b = (np.frombuffer(x.doc[0].get_pixmap(dpi=144).samples, np.uint8).astype(int) for x in (s, t))
    assert (np.abs(a - b) > 40).mean() < 2e-4


@pytest.mark.parametrize("cm", ["0.1 0 0 0.1 0 0", "1 0 0 -1 0 300", "0 1 -1 0 300 0"])
def test_under_another_matrix(sess, cm):
    """Scaled, upside down (as many programs write pages), and turned."""
    m = pymupdf.Matrix(*map(float, cm.split()))
    body, chars = drawn("@999.10", x=100, y=200)
    s = sess(f"q {cm} cm q {ot._cm(~m).decode()} {body} Q Q")
    assert edit(s, chars, "@2222.10")["status"] == "ok"
    assert same(pixels(s.doc), pixels(sess(drawn("@2222.10")[0]).doc))


def test_text_running_up_the_page(sess):
    body, chars = drawn("@999.10", x=50, y=-200)
    turn = pymupdf.Matrix(0, 1, -1, 0, 0, 0)
    s = sess(f"q {ot._cm(turn).decode()} {body} Q")
    chars = [[c, [list(pymupdf.Point(*p) * turn) for p in q], v] for c, q, v in chars]
    assert edit(s, chars, "@2222.10")["status"] == "ok"
    want, _ = drawn("@2222.10", x=50, y=-200)
    assert same(pixels(s.doc), pixels(sess(f"q {ot._cm(turn).decode()} {want} Q").doc))


@pytest.mark.parametrize("rotate", [0, 90, 180])
def test_moving_is_meant_as_seen_on_the_screen(sess, rotate):
    body, chars = drawn("123")
    s = sess(body, rotate)
    a = pixels(s.doc)
    assert edit(s, chars, "123", style={"dx_pt": 30.0, "dy_pt": 20.0})["status"] == "ok"
    b = pixels(s.doc)
    ya, xa = np.nonzero(a < 128)
    yb, xb = np.nonzero(b < 128)
    assert (xb.min() - xa.min(), yb.min() - ya.min()) == pytest.approx((60, 40), abs=1)


def test_resizing_stands_on_the_baseline(sess):
    body, chars = drawn("123")
    s = sess(body)
    ya, xa = np.nonzero(pixels(s.doc) < 128)
    assert edit(s, chars, "123", style={"width": 1.5, "height": 2.0})["status"] == "ok"
    yb, xb = np.nonzero(pixels(s.doc) < 128)
    assert np.ptp(xb) / np.ptp(xa) == pytest.approx(1.5, abs=0.04)
    assert np.ptp(yb) / np.ptp(ya) == pytest.approx(2.0, abs=0.1) and abs(yb.max() - ya.max()) <= 2


def test_refusals(sess, tmp_path):
    body, chars = drawn("@999.10")
    s = sess(body)
    far = [[c, [[x, y - 120] for x, y in q], v] for c, q, v in chars]
    assert s.outline_check(0, record(far)) == ot.NO_SHAPES
    assert s.outline_check(0, record(chars)) == ""
    assert s.outline_check(0, record(drawn("@999.10 and more")[1])) == ot.NOT_APART
    with pytest.raises(SessionError, match="no shape and no font"):
        edit(s, chars, "@\U0001F600")
    x1 = chars[-1][1][1][0]
    clipped = sess(f"q 90 180 {x1 - 90:.2f} 60 re W n {body} Q")
    with pytest.raises(SessionError, match="cut off"):
        edit(clipped, chars, "@2222.10")
    assert not s.records and not clipped.records


def test_project_and_saved_copy(sess, tmp_path):
    body, chars = drawn("@999.10")
    s = sess(body)
    edit(s, chars, "@2222.10")
    p = Path(s.save_project(tmp_path / "p"))
    with zipfile.ZipFile(p) as z:
        assert json.loads(z.read("manifest.json"))["format_version"] == 5
    _, recs = EditSession.read_project(p)
    s2 = sess(body)
    s2.load_records(recs)
    assert (pixels(s2.doc) == pixels(s.doc)).all()
    s.save_as(tmp_path / "out.pdf")
    assert s.verify_saved(tmp_path / "out.pdf")["ok"]
    s3 = sess(drawn("something else", y=60)[0])  # a project on a file it was not made for
    s3.load_records(recs)
    assert s3.statuses[recs[0].id] == "conflict"


@pytest.mark.skipif(find_models() is None, reason="needs the OCR models")
@pytest.mark.parametrize("picture", [False, True])
def test_from_the_click_to_the_edit(tmp_path, picture):
    d = pymupdf.open()
    page = d.new_page(width=400, height=300)
    page.insert_text((1, 1), " ", fontname="helv")
    d.update_stream(page.get_contents()[0], drawn("Total @999.10")[0].encode())
    if picture:
        page.insert_image(pymupdf.Rect(10, 10, 60, 40), pixmap=pymupdf.Pixmap(pymupdf.csRGB, 50, 30, b"\x40" * 4500, False))
    d.save(tmp_path / "a.pdf")
    fonts = tmp_path / "fonts"
    fonts.mkdir()
    (fonts / SANS.name).symlink_to(SANS)
    c = Client(tmp_path / "cache" / "tiles", {"REGLYPH_FONT_DIRS": str(fonts)})
    try:
        c.wait(lambda m: m.get("method") == "core.ready")
        c.call("fonts.rebuild", timeout=120)

        def ok(method, **kw):
            m = c.call(method, timeout=240, **kw)
            assert "result" in m, m
            return m["result"]

        doc = ok("session.open", path=str(tmp_path / "a.pdf"))["doc_id"]
        assert ok("edit.select", doc_id=doc, page=0, x=180, y=207)["selection"] is None
        line = ok("ocr.at", doc_id=doc, page=0, x=180, y=207)["line"]
        assert "999.10" in line["text"]
        check = ok("raster.check", doc_id=doc, page=0, line=line)
        assert check["editable"], check
        args = dict(doc_id=doc, page=0, line=line, text=line["text"].replace("999.10", "2222.10"))
        pv = ok("raster.preview", **args)
        assert pv["status"] == "ok" and Path(pv["file"]).exists()
        r = ok("raster.commit", **args)
        assert r["status"] == "ok" and r["changes"]["history"]["edits"][0]["engine"] == "outline"
        assert "2222.10" in ok("ocr.at", doc_id=doc, page=0, x=180, y=207)["line"]["text"]
        assert ok("ocr.at", doc_id=doc, page=0, x=350, y=20)["line"] is None
        ok("edit.undo", doc_id=doc)
        assert "@999.10" in ok("ocr.at", doc_id=doc, page=0, x=180, y=207)["line"]["text"]
    finally:
        c.close()
