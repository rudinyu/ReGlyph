"""Text added to a page where there was none (ADR 0009)."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import cv2
import numpy as np
import pymupdf
import pytest

from reglyph_core.document.pdf.added_text import MARK, AddedText, strip_marked
from reglyph_core.fonts.index import FontIndex, bundled_font_dir
from reglyph_core.session.edit_session import EditSession, SessionError

pytestmark = pytest.mark.skipif(not any(bundled_font_dir().glob("*.otf")), reason="bundled fonts not fetched")
SANS = "NotoSansCJKtc-Regular"


@pytest.fixture(scope="module")
def fonts(tmp_path_factory):
    idx = FontIndex(tmp_path_factory.mktemp("idx") / "f.sqlite", [bundled_font_dir()])
    idx.rebuild()
    return idx


def _native(path, rotation=0, tail=b""):
    d = pymupdf.open()
    p = d.new_page(width=400, height=300)
    p.insert_text((40, 60), "Name:", fontsize=12)
    p.insert_text((40, 100), "Total 123", fontsize=12)
    if tail:
        x = d.get_new_xref()
        d.update_object(x, "<<>>")
        d.update_stream(x, tail)
        d.xref_set_key(p.xref, "Contents", "[" + " ".join(f"{v} 0 R" for v in (*p.get_contents(), x)) + "]")
    p.set_rotation(rotation)
    d.save(path)
    return path


def _scan(path):
    img = np.full((1200, 1600, 3), 250, np.uint8)
    cv2.line(img, (200, 400), (900, 400), (40, 40, 40), 3)
    d = pymupdf.open()
    d.new_page(width=384, height=288).insert_image(pymupdf.Rect(0, 0, 384, 288), stream=cv2.imencode(".png", img)[1].tobytes())
    d.save(path)
    return path


@pytest.fixture
def session(tmp_path, fonts):
    made = []

    def make(path, **kw):
        s = EditSession(path, tmp_path / "work", font_index=fonts, **kw)
        made.append(s)
        return s

    yield make
    for s in made:
        s.close()


def _pixels(page, zoom=2.0):
    pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
    return np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.w, pix.n).astype(int)


def _ink(a, b):
    """The box (points, as the page is seen) in which two renderings differ."""
    ys, xs = np.nonzero(np.abs(a - b).max(axis=2) > 40)
    return xs.min() / 2, ys.min() / 2, xs.max() / 2, ys.max() / 2


def box(x, y, **kw):
    return {"x": x, "y": y, "size": 12, "font": SANS, **kw}


def test_text_is_added_to_a_scan_as_real_text_and_the_picture_stays(session, tmp_path):
    s = session(_scan(tmp_path / "a.pdf"))
    image = s.doc.xref_stream(s.doc[0].get_images()[0][0])
    before = _pixels(s.doc[0])
    res, rep = s.insert_commit(0, box(60, 195, color=[0, 0, 0.6]), "測試 Co. 123")
    assert res["status"] == "ok" and rep.page_revs == {0: 1}
    x0, y0, x1, y1 = _ink(before, _pixels(s.doc[0]))
    assert 59 <= x0 <= 62 and 92 <= y1 <= 96 and 80 <= y0 <= 85  # on its baseline, 288 - 195 down the page
    out = s.save_as(tmp_path / "out.pdf")
    assert out["edits"] == 1 and not out["conflicts"]
    assert s.verify_saved(tmp_path / "out.pdf")["ok"]
    with pymupdf.open(tmp_path / "out.pdf") as d:
        assert "測試 Co. 123" in d[0].get_text()
        assert d.xref_stream(d[0].get_images()[0][0]) == image
        assert MARK not in d[0].read_contents()


def test_the_preview_is_what_is_written(session, tmp_path):
    s = session(_native(tmp_path / "a.pdf"))
    r = s.insert_preview(0, box(80, 240), "王小明", 2.0, tmp_path / "p")
    assert r["status"] == "ok" and s.doc[0].get_text().count("王") == 0
    s.insert_commit(0, box(80, 240), "王小明")
    x0, _y0, _x1, y1 = r["rect"]
    clip = pymupdf.Rect(x0, 300 - y1, r["rect"][2], 300 - r["rect"][1])
    pix = s.doc[0].get_pixmap(matrix=pymupdf.Matrix(2, 2), clip=clip, alpha=False)
    assert pix.tobytes("png") == open(r["file"], "rb").read()


@pytest.mark.parametrize("font", [SANS, "LiberationSans"])
def test_each_preview_shows_the_characters_typed_since(session, tmp_path, font):
    s = session(_native(tmp_path / "a.pdf"))
    for text in ("1", "12", "12ab", "Z"):
        shown = s.insert_preview(0, box(80, 240, font=font), text, 2.0, tmp_path / "p")
        fresh = session(tmp_path / "a.pdf").insert_preview(0, box(80, 240, font=font), text, 2.0, tmp_path / "p")
        assert open(shown["file"], "rb").read() == open(fresh["file"], "rb").read(), text


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_text_stands_upright_on_a_turned_page(session, tmp_path, rotation):
    s = session(_native(tmp_path / "a.pdf", rotation))
    page = s.doc[0]
    before = _pixels(page)
    seen = pymupdf.Point(100, 150)  # as the page is seen
    p = seen * page.derotation_matrix * ~pymupdf.Matrix(page.transformation_matrix)
    s.insert_commit(0, box(p.x, p.y, size=20), "HHHHHH")
    x0, y0, x1, y1 = _ink(before, _pixels(s.doc[0]))
    assert 99 <= x0 <= 104 and 148 <= y1 <= 152 and x1 - x0 > 3 * (y1 - y0)


@pytest.mark.parametrize("tail", [b"q 3 0 0 3 50 50 cm 1 0 0 rg", b"Q Q 0.5 0 0 0.5 0 0 cm", b"2 0 0 2 9 9 cm 3 Tr"])
def test_what_the_page_leaves_behind_does_not_reach_the_text(session, tmp_path, tail):
    s = session(_native(tmp_path / "a.pdf", tail=tail))
    before = _pixels(s.doc[0])
    s.insert_commit(0, box(200, 100, size=20), "HHHH")
    after = _pixels(s.doc[0])
    x0, y0, x1, y1 = _ink(before, after)
    assert 199 <= x0 <= 204 and 198 <= y1 <= 202 and y1 - y0 < 18
    assert after.min() < 60 and abs(after[..., 0] - after[..., 2]).max() < 10  # black, not the page's red


def test_edits_of_the_page_do_not_notice_added_text(session, tmp_path):
    s = session(_native(tmp_path / "a.pdf"))
    s.insert_commit(0, box(80, 240), "123")
    assert len(s.text_objects(0)) == 3
    sel = s.select(0, 85, 203)
    assert sel.text == "123" and sel.op == 1
    res, _ = s.commit(sel, "456")
    assert res["status"] == "ok"
    s.insert_commit(0, box(80, 150), "more")
    text = s.doc[0].get_text()
    assert "Total 456" in text and "123" in text and "more" in text
    s.undo(), s.undo(), s.undo()
    assert s.doc[0].read_contents() == pymupdf.open(tmp_path / "a.pdf")[0].read_contents()
    s.redo(), s.redo(), s.redo()
    assert s.doc[0].get_text() == text
    assert s.save_as(tmp_path / "out.pdf")["edits"] == 3 and s.verify_saved(tmp_path / "out.pdf")["ok"]


def test_added_text_can_be_found_changed_moved_and_turned_off(session, tmp_path):
    s = session(_native(tmp_path / "a.pdf"))
    k = s.insert_commit(0, box(80, 240), "first")[0]["edit_id"]
    hit = s.added_at(0, 90, 243)
    assert hit["edit_id"] == k and hit["text"] == "first" and s.added_at(0, 300, 20) is None
    res, _ = s.insert_commit(0, dict(hit["box"], x=200, y=100), "second", edit_id=k)
    assert res["edit_id"] == k and len(s.records) == 1
    assert "first" not in s.doc[0].get_text() and s.added_at(0, 210, 103)["text"] == "second"
    s.set_enabled(k, False)
    assert "second" not in s.doc[0].get_text() and s.added_at(0, 210, 103) is None
    s.undo()
    s.undo()
    assert "first" in s.doc[0].get_text()
    with pytest.raises(SessionError):
        s.insert_commit(0, box(1, 1), "x", edit_id="nope")


def test_lines_break_at_the_width_and_where_asked(session, tmp_path):
    s = session(_native(tmp_path / "a.pdf"))
    r = s.insert_preview(0, box(40, 200, width=60), "一二三四五六七八\nA", 2.0, tmp_path / "p")
    assert r["lines"] == 3
    r = s.insert_preview(0, box(40, 200), "一二三四五六七八\r\nA", 2.0, tmp_path / "p")
    assert r["lines"] == 2


def test_a_project_keeps_added_text_and_older_versions_refuse_it(session, tmp_path):
    s = session(_native(tmp_path / "a.pdf"))
    s.insert_commit(0, box(80, 240, width=100, color=[1, 0, 0]), "王小明")
    f = s.save_project(tmp_path / "p.reglyph")
    with zipfile.ZipFile(f) as z:
        assert json.loads(z.read("manifest.json"))["format_version"] == 7
        row = json.loads(z.read("edits.jsonl"))
    _m, records = EditSession.read_project(f)
    t = session(tmp_path / "a.pdf")
    t.load_records(records)
    assert (_pixels(t.doc[0]) == _pixels(s.doc[0])).all()
    row["box"]["size"] = "big"
    with zipfile.ZipFile(tmp_path / "bad.reglyph", "w") as z, zipfile.ZipFile(f) as good:
        z.writestr("manifest.json", good.read("manifest.json"))
        z.writestr("edits.jsonl", json.dumps(row))
    with pytest.raises(SessionError):
        EditSession.read_project(tmp_path / "bad.reglyph")


def test_a_page_that_inherits_its_resources_gets_its_own(session, tmp_path):
    f = _native(tmp_path / "a.pdf")
    d = pymupdf.open(f)
    page = d[0]
    parent = int(d.xref_get_key(page.xref, "Parent")[1].split()[0])
    kind, v = d.xref_get_key(page.xref, "Resources")
    d.xref_set_key(parent, "Resources", v)
    d.xref_set_key(page.xref, "Resources", "null")
    d.save(tmp_path / "b.pdf")
    s = session(tmp_path / "b.pdf")
    before = s.doc[0].get_text()
    assert "Name:" in before
    s.insert_commit(0, box(80, 240), "王")
    assert "Name:" in s.doc[0].get_text() and "王" in s.doc[0].get_text()


def test_the_ocr_reads_the_page_without_added_text(session, tmp_path):
    s = session(_scan(tmp_path / "a.pdf"))
    assert s.page_state(0) == ""
    s.insert_commit(0, box(60, 195), "王小明")
    assert s.page_state(0) == "" and s.page_is_scan(0)  # what was read stays valid
    with pymupdf.open(s.work_path) as d:
        assert "王" in d[0].get_text()
        strip_marked(d, 0)
        assert "王" not in d[0].get_text()
        assert (_pixels(d[0]) == _pixels(pymupdf.open(tmp_path / "a.pdf")[0])).all()


def test_what_cannot_be_added_is_refused(session, tmp_path):
    s = session(_native(tmp_path / "a.pdf"))
    for bad in ({}, box(1, float("nan")), box(1, 1, size=0), box(1, 1, color=[2, 0, 0]), box(1, 1, width=-1), None):
        with pytest.raises((SessionError, ValueError)):
            s.insert_commit(0, bad, "x")
    with pytest.raises(SessionError):
        s.insert_commit(0, box(1, 1), "  \n ")
    r, _ = s.insert_commit(0, box(80, 240), "a\U0001f600")
    assert r["status"] == "missing_glyph" and r["missing"] == ["\U0001f600"] and not s.records
    cv2.imwrite(str(tmp_path / "i.png"), np.full((50, 50, 3), 255, np.uint8))
    with pytest.raises(SessionError):
        session(tmp_path / "i.png").insert_commit(0, box(1, 1), "x")


def test_places_are_checked():
    assert AddedText.of({"x": 1, "y": 2, "size": 3}).plain()["color"] == [0.0, 0.0, 0.0]


def test_copies_that_a_worker_has_open_do_not_stop_edits(session, tmp_path, monkeypatch):
    """Render workers keep the last documents open, and Windows deletes no open file."""
    s = session(_native(tmp_path / "a.pdf"))
    held = []
    real = Path.unlink

    def unlink(self, missing_ok=False):
        if any(not f.closed and Path(f.name) == self for f in held):
            raise PermissionError(32, "used by another process", str(self))
        return real(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", unlink)
    box = {"x": 60, "size": 12, "font": "", "color": [0, 0, 0], "width": None, "formula": "", "hide": None}
    for k in range(6):
        _r, report = s.insert_commit(0, {**box, "y": 200 - 20 * k}, f"line {k}", None)
        assert report is not None
        held.append(open(s.work_path, "rb"))  # noqa: SIM115
    assert len(list((tmp_path / "work").glob("*.pdf"))) == 6
    for f in held:
        f.close()
    s.insert_commit(0, {**box, "y": 20}, "last", None)
    assert len(list((tmp_path / "work").glob("*.pdf"))) == 2  # the rest is gone now
