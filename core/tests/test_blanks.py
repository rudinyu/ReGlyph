"""Finding the blanks of a form, and placing a text added there (ADR 0009)."""

from __future__ import annotations

import cv2
import numpy as np
import pymupdf
import pytest

from reglyph_core.ocr.blanks import find
from reglyph_core.rpc import protocol as P
from reglyph_core.rpc.server import RequestContext, RpcFailure, Server, suggest_place

H = 20  # height of the text


def page(*texts, rules=(), tilt=0):
    """A grey page with blocks for texts (x, baseline, width) and rules (x0, y, x1); the text boxes."""
    img = np.full((600, 900), 250, np.uint8)
    boxes = []
    for x, y, w in texts:
        for k in range(x, x + w, H):
            cv2.rectangle(img, (k + 2, y - H), (min(k + H - 3, x + w), y), 30, 3)
        boxes.append((x, y - H, x + w, y))
    for x0, y, x1 in rules:
        cv2.line(img, (x0, y), (x1, y + tilt), 60, 2)
    return img, boxes


def kinds(img, boxes, **kw):
    return [(b.kind, [round(v) for v in b.box]) for b in find(img, boxes, **kw)]


def test_the_blank_above_a_line_beside_its_label():
    got = kinds(*page((50, 100, 100), (500, 100, 200), rules=[(155, 102, 495)], tilt=3))
    assert [k for k, _ in got] == ["rule"]
    x0, y0, x1, y1 = got[0][1]
    assert abs(x0 - 155) <= 3 and abs(x1 - 495) <= 3 and 99 <= y1 <= 104 and 15 <= y1 - y0 <= 25


def test_a_label_standing_on_the_end_of_the_line_is_left_out():
    (kind, box), = kinds(*page((50, 100, 100), (420, 98, 80), rules=[(155, 103, 500)]))
    assert kind == "rule" and abs(box[2] - 420) <= 3


def test_short_lines_within_one_piece_of_text():
    img, boxes = page((50, 100, 20), (120, 100, 20), (190, 100, 20), rules=[(75, 102, 115), (145, 102, 185)])
    got = kinds(img, [(50, 80, 210, 100)])  # the date is found as one piece
    assert [k for k, _ in got] == ["rule", "rule"]


def test_a_stroke_in_a_large_title_is_no_field():
    """The upper stroke of 訂, in a title 1.5 times the size of the other text: as long as a line
    to write on would be in that text, with nothing above it."""
    img, boxes = page((50, 200, 100), (50, 260, 100), (50, 320, 100))
    title = (50, 60, 230, 90)
    for k in range(50, 230, 30):
        cv2.rectangle(img, (k + 2, 72), (k + 26, 90), 30, 3)
    cv2.line(img, (110, 66), (139, 66), 30, 3)
    assert not [k for k, _ in kinds(img, [title, *boxes]) if k == "rule"]


def test_what_is_filled_in_or_no_field_is_not_offered():
    assert not [k for k, _ in kinds(*page((50, 100, 100), (250, 98, 100), rules=[(155, 102, 495)])) if k == "rule"]
    assert kinds(*page((50, 100, 100), rules=[(50, 300, 850)])) == []  # a rule with no label
    assert kinds(*page((50, 100, 800), rules=[(50, 106, 850)])) == []  # underlined text
    img, boxes = page((50, 100, 100), rules=[(155, 102, 495)])
    assert kinds(img, boxes, avoid=[(300, 50, 400, 150)]) == []  # a seal
    assert find(img, []) == []


def test_the_edge_of_a_photo_is_no_line_to_write_on():
    img, boxes = page((250, 100, 100), rules=[(50, 102, 200)])
    cv2.rectangle(img, (50, 112), (200, 260), 120, -1)
    photo = (50, 100, 200, 260)
    assert [k for k, _ in kinds(img, boxes)] == ["rule"]
    assert kinds(img, boxes, pictures=[photo]) == []
    assert [k for k, _ in kinds(img, [*boxes, (80, 180, 160, 200)], pictures=[photo])] == ["rule"]  # a form's own picture
    assert [k for k, _ in kinds(img, boxes, pictures=[(50, 101, 200, 104)])] == ["rule"]  # the line is a picture
    assert [k for k, _ in kinds(img, boxes, pictures=[(400, 100, 550, 260)])] == ["rule"]


@pytest.mark.parametrize("rotation", [0, 180])
def test_a_photo_on_a_native_page(tmp_path, rotation):
    from reglyph_core.session.edit_session import EditSession
    from reglyph_core.workers.ocr import OcrJob, blanks

    photo = np.full((300, 300, 3), 255, np.uint8)
    cv2.rectangle(photo, (4, 4), (295, 295), (60, 60, 60), 8)
    d = pymupdf.open()
    p = d.new_page(width=400, height=300)
    p.insert_image((40, 90, 140, 190), stream=cv2.imencode(".png", photo)[1].tobytes())
    for y in (92, 108) if not rotation else (188, 203):  # beside the edge that is seen as the upper one
        p.insert_text((155, y), "Name of the product", fontsize=14)
    p.insert_text((40, 250), "Signature", fontsize=14)
    p.draw_line((110, 252), (300, 252))
    p.set_rotation(rotation)
    d.save(tmp_path / "f.pdf")
    s = EditSession(tmp_path / "f.pdf", tmp_path / "work")
    try:
        found = blanks(OcrJob(str(tmp_path / "f.pdf"), 0, None, None), [list(t["rect"]) for t in s.text_looks(0)])["fields"]
    finally:
        s.close()
    rects = [(min(x for x, _ in f["quad"]), min(y for _, y in f["quad"])) for f in found if f["kind"] == "rule"]
    assert not [r for r in rects if r[0] < 60], rects
    assert rotation or [r for r in rects if abs(r[1] - 48) < 3]  # the line to sign on still is one


def test_the_gap_between_two_texts_of_a_row():
    img, boxes = page((50, 100, 100), (400, 100, 100), (50, 200, 100), (165, 200, 100))
    assert kinds(img, boxes) == [("gap", [150, 80, 400, 100])]


def place(pt, fields=(), texts=(), **kw):
    return suggest_place(pt, list(fields), [dict(seen=t, rect=t) for t in texts], lambda t: None, **kw)


def test_where_a_text_starts():
    label, field = [50, 82, 150, 100], ("rule", [155, 82, 495, 102])
    got = place((300, 95), [field], [label])
    assert got["field"] == field[1] and got["size"] == pytest.approx(20)
    assert 155 < got["x"] < 165 and 96 < got["y"] < 102  # at the left end, just above the line
    got = place((300, 95), [], [label])
    assert got["x"] == 300 and got["y"] == pytest.approx(98.4) and got["field"] is None  # level with the row
    got = place((300, 400), [], [label])
    assert 400 < got["y"] < 410
    assert place((10, 20))["size"] == 12


def test_a_mark_apart_from_its_line_is_not_what_the_text_is_like():
    got = place((200, 95), [], [[50, 82, 150, 100], [155, 88, 159, 98], [50, 182, 150, 200]])
    assert got["beside"]["seen"] == [50, 82, 150, 100]


@pytest.fixture
def server(tmp_path, monkeypatch):
    monkeypatch.setenv("REGLYPH_FONT_SCAN", "0")
    s = Server(cache_dir=tmp_path / "cache" / "tiles", workers=1)
    yield s
    s.pool.shutdown(wait=False, cancel_futures=True)
    s.requests.shutdown(wait=False)


@pytest.mark.parametrize("rotation", [0, 90])
def test_a_native_form_through_the_requests(server, tmp_path, rotation):
    from reglyph_core.fonts.index import bundled_font_dir

    if not any(bundled_font_dir().glob("*.otf")):
        pytest.skip("bundled fonts not fetched")
    server.fonts.dirs = [bundled_font_dir()]
    server.fonts.rebuild()
    d = pymupdf.open()
    p = d.new_page(width=400, height=300)
    p.insert_text((40, 100), "Name of the owner", fontsize=14, color=(0, 0, 0.5))
    p.draw_line((165, 102), (350, 102))
    p.insert_text((40, 200), "Another line of text", fontsize=14)
    p.set_rotation(rotation)
    d.save(tmp_path / "f.pdf")
    if rotation:  # the places the app sends are those of the page as it is seen
        ctx = RequestContext(server, None)
        doc = server.rpc_session_open(P.OpenParams(path=str(tmp_path / "f.pdf")), ctx)
        a, b, c, e, f, g = doc.pages[0].to_user
        assert doc.pages[0].w == 300 and doc.pages[0].h == 400
        assert (round(a * 200 + c * 40 + f), round(b * 200 + e * 40 + g)) == (40, 200)  # 100 from the top, seen from the side
        return
    ctx = RequestContext(server, None)
    doc = server.rpc_session_open(P.OpenParams(path=str(tmp_path / "f.pdf")), ctx).doc_id
    at = {"doc_id": doc, "page": 0}
    field, = server.rpc_insert_fields(P.TextObjectsParams(**at), ctx).fields
    assert field.kind == "rule" and abs(field.rect[1] - 198) < 2 and field.rect[2] > 340
    s = server.rpc_insert_suggest(P.InsertSuggestParams(**at, x=250, y=203), ctx)
    assert s.field == pytest.approx(field.rect) and not s.seal
    assert s.box.size == 14 and s.box.font == "Helvetica" and s.box.color == pytest.approx([0, 0, 0.5], abs=0.01)
    seen = server.rpc_insert_preview(P.InsertPreviewParams(**at, box=s.box, text="Ann"), ctx)
    assert seen.status == "ok" and seen.file
    done = server.rpc_insert_commit(P.InsertCommitParams(**at, box=s.box, text="Ann"), ctx)
    assert done.status == "ok" and done.changes.history.edits[0].engine == "insert"
    assert server.rpc_insert_fields(P.TextObjectsParams(**at), ctx).fields == []  # it is filled in now
    hit = server.rpc_edit_select(P.SelectParams(**at, x=s.box.x + 3, y=s.box.y + 3), ctx)
    assert hit.selection is None and hit.added.text == "Ann" and hit.added.edit_id == done.edit_id
    with pytest.raises(RpcFailure):
        server.rpc_insert_commit(P.InsertCommitParams(**at, box=s.box, text=" "), ctx)
