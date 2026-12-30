"""A part copied, cut or erased beyond a scan's own page (``session.clipboard``):
from one page to another, and on pages of PDF text."""

from __future__ import annotations

import cv2
import numpy as np
import pymupdf
import pytest

from reglyph_core.fonts.index import bundled_font_dir

from .test_raster_phase6 import ok
from .test_rpc import Client


def _ink(path, pno: int, rect, scale: float = 2.0) -> int:
    """Dark pixels in ``rect`` (MuPDF page space) of a page of a saved file."""
    with pymupdf.open(str(path)) as d:
        pix = d[pno].get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=pymupdf.Rect(rect), alpha=False)
        a = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, pix.n)
        return int((a.min(axis=2) < 110).sum())


def _user(page_h: float, r):
    """MuPDF page space (top-left origin) -> PDF user space, for an unrotated page."""
    x0, y0, x1, y1 = r
    return [x0, page_h - y1, x1, page_h - y0]


def _text_pdf(path):
    d = pymupdf.open()
    for n in range(2):
        p = d.new_page(width=400, height=300)
        p.insert_text((50, 80), f"Hello World Foo {n}", fontsize=16)
        p.insert_text((50, 130), "Hallo line", fontsize=16)  # "line" below "World"
        p.insert_text((150, 130), "here", fontsize=16)
        p.draw_line((40, 150), (360, 150), color=(0, 0, 0), width=1.5)  # a table's rule
        if n == 0:
            img = np.full((60, 120, 3), 245, np.uint8)
            cv2.rectangle(img, (20, 15), (100, 45), (20, 20, 20), -1)
            p.insert_image(pymupdf.Rect(250, 180, 370, 240), stream=cv2.imencode(".png", img)[1].tobytes())
    d.save(str(path))
    return path


def _scan_pdf(path):
    d = pymupdf.open()
    for n in range(2):
        img = np.full((600, 800, 3), 246, np.uint8)
        if n == 0:
            cv2.putText(img, "4096", (60, 160), cv2.FONT_HERSHEY_SIMPLEX, 2.5, (25, 25, 25), 6)
        p = d.new_page(width=384, height=288)
        p.insert_image(p.rect, stream=cv2.imencode(".png", img)[1].tobytes())
    d.save(str(path))
    return path


def _words(path, pno):
    with pymupdf.open(str(path)) as d:
        return [(w[4], round(w[0])) for w in d[pno].get_text("words")]


def test_a_part_of_pdf_text_is_erased_its_neighbours_and_rules_kept_and_undone(tmp_path):
    src = _text_pdf(tmp_path / "text.pdf")
    c = Client(tmp_path / "cache" / "tiles")
    try:
        c.wait(lambda m: m.get("method") == "core.ready")
        doc = ok(c.call("session.open", path=str(src)))["doc_id"]
        before = _words(src, 0)
        x_world = next(x for w, x in before if w == "World")
        # "World" and "line" (two lines, one box), the rule under them, half the picture
        box = _user(300, (x_world - 2, 55, 135, 160))
        pv = ok(c.call("raster.clip_preview", doc_id=doc, page=0, src=box, dst=box, erase=True))
        assert pv["status"] == "ok" and pv["file"]
        r = ok(c.call("raster.clip_commit", doc_id=doc, page=0, src=box, dst=box, erase=True))
        assert r["status"] == "ok", r
        pic = _user(300, (240, 170, 300, 250))  # the left of the picture
        assert ok(c.call("raster.clip_commit", doc_id=doc, page=0, src=pic, dst=pic, erase=True))["status"] == "ok"
        out = tmp_path / "out.pdf"
        ok(c.call("session.save_as", doc_id=doc, path=str(out)))
        after = dict(_words(out, 0))
        assert "World" not in after and "line" not in after
        assert after["Hello"] == dict(before)["Hello"] and after["Foo"] == dict(before)["Foo"]  # in place
        assert after["Hallo"] == dict(before)["Hallo"] and after["here"] == dict(before)["here"]
        assert _ink(out, 0, (40, 148, 360, 152)) > 300  # the rule stays
        assert _ink(out, 0, (252, 183, 298, 237)) == 0  # that part of the picture is paper
        assert _ink(out, 0, (310, 195, 345, 225)) > 100  # the rest of it is not
        assert _words(out, 1) == _words(src, 1)  # the other page is untouched
        v = ok(c.call("session.verify", doc_id=doc, path=str(out), timeout=120))
        assert v["ok"], v
        ok(c.call("edit.undo", doc_id=doc))
        ok(c.call("edit.undo", doc_id=doc))
        again = tmp_path / "again.pdf"
        ok(c.call("session.save_as", doc_id=doc, path=str(again)))
        assert _words(again, 0) == before
    finally:
        c.close()


def test_pdf_text_is_cut_to_another_page_in_one_step(tmp_path):
    src = _text_pdf(tmp_path / "text.pdf")
    c = Client(tmp_path / "cache" / "tiles")
    try:
        c.wait(lambda m: m.get("method") == "core.ready")
        doc = ok(c.call("session.open", path=str(src)))["doc_id"]
        part = _user(300, (45, 60, 120, 88))  # "Hello"
        dst = _user(300, (45, 200, 120, 228))  # low on page 2, where nothing is
        pv = ok(c.call("raster.clip_preview", doc_id=doc, page=1, from_page=0, src=part, dst=dst, cut=True))
        assert pv["status"] == "ok" and pv["file"]
        r = ok(c.call("raster.clip_commit", doc_id=doc, page=1, from_page=0, src=part, dst=dst, cut=True))
        assert r["status"] == "ok", r
        assert set(r["changes"]["page_revs"]) == {"0", "1"}
        out = tmp_path / "out.pdf"
        ok(c.call("session.save_as", doc_id=doc, path=str(out)))
        assert "Hello" not in dict(_words(out, 0))  # cut from page 1
        assert _ink(out, 1, (45, 200, 120, 228)) > 150  # and shown on page 2
        assert _ink(out, 0, (45, 60, 120, 88)) == 0
        v = ok(c.call("session.verify", doc_id=doc, path=str(out), timeout=120))
        assert v["ok"], v
        ok(c.call("edit.undo", doc_id=doc))  # one step undoes both pages
        again = tmp_path / "again.pdf"
        ok(c.call("session.save_as", doc_id=doc, path=str(again)))
        assert _words(again, 0) == _words(src, 0) and _ink(again, 1, (45, 200, 120, 228)) == 0
    finally:
        c.close()


def test_a_scan_is_cut_to_another_page_and_its_copy_does_not_follow_later_edits(tmp_path):
    src = _scan_pdf(tmp_path / "scan.pdf")
    c = Client(tmp_path / "cache" / "tiles")
    try:
        c.wait(lambda m: m.get("method") == "core.ready")
        doc = ok(c.call("session.open", path=str(src)))["doc_id"]
        k = 384 / 800  # pixels -> points
        part = _user(288, (50 * k, 95 * k, 300 * k, 175 * k))  # "4096"
        dst = _user(288, (50 * k, 395 * k, 300 * k, 475 * k))
        r = ok(c.call("raster.clip_commit", doc_id=doc, page=1, from_page=0, src=part, dst=dst, cut=True))
        assert r["status"] == "ok", r
        out = tmp_path / "out.pdf"
        ok(c.call("session.save_as", doc_id=doc, path=str(out)))
        assert _ink(out, 0, (50 * k, 95 * k, 300 * k, 175 * k)) == 0  # paper where it was
        moved = _ink(out, 1, (50 * k, 395 * k, 300 * k, 475 * k))
        assert moved > 500
        # a copy from page 1 to page 2 of what is now paper there changes nothing on page 2
        ok(c.call("edit.undo", doc_id=doc))
        r = ok(c.call("raster.clip_commit", doc_id=doc, page=1, from_page=0, src=part, dst=dst))
        assert r["status"] == "ok"
        box = _user(288, (40 * k, 85 * k, 310 * k, 185 * k))
        ok(c.call("raster.clip_commit", doc_id=doc, page=0, src=box, dst=box, erase=True))  # page 1 erased after
        out2 = tmp_path / "out2.pdf"
        ok(c.call("session.save_as", doc_id=doc, path=str(out2)))
        assert _ink(out2, 0, (50 * k, 95 * k, 300 * k, 175 * k)) == 0
        assert abs(_ink(out2, 1, (50 * k, 395 * k, 300 * k, 475 * k)) - moved) < moved * 0.1  # the copy kept
    finally:
        c.close()


def test_a_scan_part_is_pasted_on_a_page_of_pdf_text(tmp_path):
    d = pymupdf.open()
    img = np.full((600, 800, 3), 246, np.uint8)
    cv2.putText(img, "4096", (60, 160), cv2.FONT_HERSHEY_SIMPLEX, 2.5, (25, 25, 25), 6)
    d.new_page(width=384, height=288).insert_image(pymupdf.Rect(0, 0, 384, 288),
                                                   stream=cv2.imencode(".png", img)[1].tobytes())
    d.new_page(width=384, height=288).insert_text((40, 60), "Total", fontsize=14)
    src = tmp_path / "mixed.pdf"
    d.save(str(src))
    c = Client(tmp_path / "cache" / "tiles")
    try:
        c.wait(lambda m: m.get("method") == "core.ready")
        doc = ok(c.call("session.open", path=str(src)))["doc_id"]
        k = 384 / 800
        part = _user(288, (50 * k, 95 * k, 300 * k, 175 * k))
        dst = _user(288, (100, 150, 100 + 250 * k, 150 + 80 * k))
        r = ok(c.call("raster.clip_commit", doc_id=doc, page=1, from_page=0, src=part, dst=dst))
        assert r["status"] == "ok", r
        out = tmp_path / "out.pdf"
        ok(c.call("session.save_as", doc_id=doc, path=str(out)))
        assert _ink(out, 1, (100, 150, 100 + 250 * k, 150 + 80 * k)) > 300
        assert _ink(out, 1, (150, 100, 300, 140)) == 0  # paper is transparent: nothing as a box
        assert "Total" in dict(_words(out, 1))
        v = ok(c.call("session.verify", doc_id=doc, path=str(out), timeout=120))
        assert v["ok"], v
    finally:
        c.close()


def test_pdf_text_moved_on_its_own_page_is_kept_in_a_project(tmp_path):
    src = _text_pdf(tmp_path / "text.pdf")
    c = Client(tmp_path / "cache" / "tiles")
    try:
        c.wait(lambda m: m.get("method") == "core.ready")
        doc = ok(c.call("session.open", path=str(src)))["doc_id"]
        part = _user(300, (135, 60, 168, 88))  # "Foo"
        dst = _user(300, (135, 250, 168, 278))
        assert ok(c.call("raster.clip_commit", doc_id=doc, page=0, src=part, dst=dst, cut=True))["status"] == "ok"
        proj = ok(c.call("project.save", doc_id=doc, path=str(tmp_path / "p.reglyph")))["path"]
    finally:
        c.close()
    c = Client(tmp_path / "cache2" / "tiles")
    try:
        c.wait(lambda m: m.get("method") == "core.ready")
        doc = ok(c.call("project.open", path=proj, timeout=300))["info"]["doc_id"]
        out = tmp_path / "out.pdf"
        ok(c.call("session.save_as", doc_id=doc, path=str(out)))
        words = dict(_words(out, 0))
        assert words["World"] == dict(_words(src, 0))["World"]
        assert _ink(out, 0, (135, 250, 168, 278)) > 80 and _ink(out, 0, (135, 60, 165, 88)) == 0
        # pasted PDF to PDF it is still text (its font is not installed here: drawn as it was)
        with pymupdf.open(str(out)) as o:
            foo = [w for w in o[0].get_text("words") if w[4] == "Foo"]
        assert len(foo) == 1 and 245 < foo[0][3] < 285

    finally:
        c.close()


def _shown_ink(path, pno: int, shown_rect, scale: float = 2.0) -> int:
    """Dark pixels in a box of the page as it is shown (turned with the page)."""
    with pymupdf.open(str(path)) as d:
        pix = d[pno].get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=pymupdf.Rect(shown_rect), alpha=False)
        a = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, pix.n)
        return int((a.min(axis=2) < 110).sum())


def _user_of_shown(path, pno: int, shown_rect):
    """A box of the page as shown -> user space."""
    with pymupdf.open(str(path)) as d:
        p = d[pno]
        r = pymupdf.Rect(pymupdf.Rect(shown_rect) * p.derotation_matrix * ~p.transformation_matrix).normalize()
        return [r.x0, r.y0, r.x1, r.y1]


def test_turned_pages_copy_and_erase_as_they_are_shown(tmp_path):
    """Page 1 is PDF text turned 90°, page 2 a scan turned 270°: a part copied from one
    looks on the other as it looked where it was, and erasing works on either."""
    d = pymupdf.open()
    p = d.new_page(width=400, height=300)
    p.insert_text((50, 80), "Hello World", fontsize=16)
    p.set_rotation(90)
    img = np.full((600, 800, 3), 246, np.uint8)
    cv2.putText(img, "4096", (60, 160), cv2.FONT_HERSHEY_SIMPLEX, 2.5, (25, 25, 25), 6)
    q = d.new_page(width=384, height=288)
    q.insert_image(q.rect, stream=cv2.imencode(".png", img)[1].tobytes())
    q.set_rotation(270)
    src = tmp_path / "turned.pdf"
    d.save(str(src))
    with pymupdf.open(str(src)) as t:
        hello = next(pymupdf.Rect(w[:4]) for w in t[0].get_text("words") if w[4] == "Hello")
        hello_shown = pymupdf.Rect(hello * t[0].rotation_matrix).normalize() + (-2, -2, 2, 2)
    c = Client(tmp_path / "cache" / "tiles")
    try:
        c.wait(lambda m: m.get("method") == "core.ready")
        doc = ok(c.call("session.open", path=str(src)))["doc_id"]
        # "Hello" (shown upright on page 1) copied to page 2, low on it as it is shown
        part = _user_of_shown(src, 0, hello_shown)
        land = pymupdf.Rect(20, 300, 20 + hello_shown.width, 300 + hello_shown.height)
        dst = _user_of_shown(src, 1, land)
        pv = ok(c.call("raster.clip_preview", doc_id=doc, page=1, from_page=0, src=part, dst=dst))
        # the page turns its horizontal text on its side: the copy, as shown, is taller than wide
        assert pv["status"] == "ok" and pv["h"] > pv["w"]
        assert ok(c.call("raster.clip_commit", doc_id=doc, page=1, from_page=0, src=part, dst=dst))["status"] == "ok"
        # the scan's "4096" (as shown on page 2) erased
        with pymupdf.open(str(src)) as t:
            num = pymupdf.Rect(50 * 384 / 800, 95 * 288 / 600, 300 * 384 / 800, 175 * 288 / 600)
            num_shown = pymupdf.Rect(num * t[1].rotation_matrix).normalize()
        box = _user_of_shown(src, 1, num_shown)
        assert ok(c.call("raster.clip_commit", doc_id=doc, page=1, src=box, dst=box, erase=True))["status"] == "ok"
        # page 1's "World" erased
        with pymupdf.open(str(src)) as t:
            world = next(pymupdf.Rect(w[:4]) for w in t[0].get_text("words") if w[4] == "World")
            world_shown = pymupdf.Rect(world * t[0].rotation_matrix).normalize() + (-1, -1, 1, 1)
        wbox = _user_of_shown(src, 0, world_shown)
        assert ok(c.call("raster.clip_commit", doc_id=doc, page=0, src=wbox, dst=wbox, erase=True))["status"] == "ok"
        out = tmp_path / "out.pdf"
        ok(c.call("session.save_as", doc_id=doc, path=str(out)))
        assert [w for w, _ in _words(out, 0)] == ["Hello"]
        assert _shown_ink(out, 1, num_shown) == 0
        pasted = _shown_ink(out, 1, land)
        assert pasted > 100
        # as it was shown: the copy's ink runs up and down, as "Hello" did on page 1
        with pymupdf.open(str(out)) as o:
            pix = o[1].get_pixmap(matrix=pymupdf.Matrix(2, 2), clip=land, alpha=False)
            a = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, pix.n).min(axis=2) < 110
            ys, xs = np.nonzero(a)
            assert np.ptp(ys) > 1.3 * np.ptp(xs)
        v = ok(c.call("session.verify", doc_id=doc, path=str(out), timeout=120))
        assert v["ok"], v
    finally:
        c.close()


def test_comments_fields_and_stamps_in_the_part_are_taken_off(tmp_path):
    """A comment, a form field and a stamp drawn from a form, all inside the part, go;
    the page's own text there goes too; a form drawn on two pages and a comment only
    partly in the part stay. Undo brings them back."""
    stamp = pymupdf.open()
    sp = stamp.new_page(width=200, height=50)
    sp.insert_text((10, 30), "Stamp Text", fontsize=14)
    d = pymupdf.open()
    p = d.new_page(width=400, height=400)
    p.insert_text((50, 80), "Body", fontsize=14)
    p.insert_text((50, 350), "Keep", fontsize=14)
    p.show_pdf_page(pymupdf.Rect(100, 150, 300, 200), stamp, 0)
    p.add_text_annot((300, 120), "a note")
    p.add_freetext_annot(pymupdf.Rect(200, 60, 390, 90), "half out", fontsize=10)
    w = pymupdf.Widget()
    w.field_type, w.field_name, w.rect, w.field_value = pymupdf.PDF_WIDGET_TYPE_TEXT, "f1", pymupdf.Rect(50, 220, 150, 240), "abc"
    p.add_widget(w)
    q = d.new_page(width=400, height=400)
    q.show_pdf_page(pymupdf.Rect(100, 150, 300, 200), stamp, 0)  # page 2 has its own copy of the stamp
    src = tmp_path / "objects.pdf"
    d.save(str(src))
    box = [40, 400 - 300, 330, 400 - 40]  # user space (y up): from y=40 to y=300 in MuPDF space
    c = Client(tmp_path / "cache" / "tiles")
    try:
        c.wait(lambda m: m.get("method") == "core.ready")
        doc = ok(c.call("session.open", path=str(src)))["doc_id"]
        r = ok(c.call("raster.clip_commit", doc_id=doc, page=0, src=box, dst=box, erase=True))
        assert r["status"] == "ok", r
        out = tmp_path / "out.pdf"
        ok(c.call("session.save_as", doc_id=doc, path=str(out)))
        with pymupdf.open(str(out)) as o:
            texts = o[0].get_text()
            assert "Body" not in texts and "Stamp" not in texts and "abc" not in texts
            assert "Keep" in texts
            kinds = sorted(a.type[1] for a in o[0].annots())
            assert kinds == ["FreeText"]  # the comment half out of the part stays
            assert not list(o[0].widgets())
            assert "Stamp Text" in o[1].get_text()
        v = ok(c.call("session.verify", doc_id=doc, path=str(out), timeout=120))
        assert v["ok"], v
        ok(c.call("edit.undo", doc_id=doc))
        back = tmp_path / "back.pdf"
        ok(c.call("session.save_as", doc_id=doc, path=str(back)))
        with pymupdf.open(str(back)) as o:
            texts = o[0].get_text()
            assert "Body" in texts and "Stamp Text" in texts
            assert len(list(o[0].annots())) == 2 and len(list(o[0].widgets())) == 1
    finally:
        c.close()


@pytest.mark.skipif(not any(bundled_font_dir().glob("*.otf")), reason="bundled fonts not fetched")
def test_pdf_text_in_an_installed_font_is_pasted_as_text_that_can_be_edited(tmp_path):
    """Text in a font the app has is written again as added text on the other page, in
    the same font, size and colour, where it stands; the rule beside it comes as a line."""
    font = next(bundled_font_dir().glob("NotoSansCJKtc-Regular.otf"), None) or next(bundled_font_dir().glob("*.otf"))
    d = pymupdf.open()
    for _ in range(2):
        p = d.new_page(width=400, height=300)
    p = d[0]
    p.insert_font(fontname="noto", fontfile=str(font))
    p.insert_text((50, 80), "Copy me", fontsize=18, fontname="noto", color=(0.8, 0, 0))
    p.draw_line((50, 95), (200, 95), color=(0, 0, 1), width=2)
    src = tmp_path / "font.pdf"
    d.save(str(src))
    c = Client(tmp_path / "cache" / "tiles", {"REGLYPH_FONT_DIRS": str(bundled_font_dir())})
    try:
        c.wait(lambda m: m.get("method") == "core.ready")
        c.call("fonts.rebuild", timeout=120)
        doc = ok(c.call("session.open", path=str(src)))["doc_id"]
        part = _user(300, (40, 55, 210, 100))
        dst = _user(300, (40, 155, 210, 200))
        r = ok(c.call("raster.clip_commit", doc_id=doc, page=1, from_page=0, src=part, dst=dst))
        assert r["status"] == "ok", r
        out = tmp_path / "out.pdf"
        ok(c.call("session.save_as", doc_id=doc, path=str(out)))
        with pymupdf.open(str(out)) as o:
            line = [s for b in o[1].get_text("dict")["blocks"] for l in b.get("lines", ()) for s in l["spans"]
                    if s["text"].strip()]
            drawings = o[1].get_drawings()
        assert len(line) == 1 and line[0]["text"].replace("\xa0", " ") == "Copy me"
        assert abs(line[0]["size"] - 18) < 0.1 and line[0]["color"] == 0xCC0000
        assert abs(line[0]["origin"][0] - 50) < 0.5 and abs(line[0]["origin"][1] - 180) < 0.5
        assert any(abs(dr["rect"].y0 - 195) < 2 and dr["color"] == (0.0, 0.0, 1.0) for dr in drawings)  # a line still
        hit = ok(c.call("edit.select", doc_id=doc, page=1, x=80, y=300 - 175))
        assert hit["added"] and hit["added"]["text"] == "Copy me", hit
        v = ok(c.call("session.verify", doc_id=doc, path=str(out), timeout=120))
        assert v["ok"], v
    finally:
        c.close()


def _searchable_scan(path):
    """A scan with an invisible OCR text layer (as a scanner's or Acrobat's searchable PDF):
    page 1 reads "4096" and, further right on the line, "Total"; page 2 is a blank scan,
    page 3 PDF text."""
    k = 384 / 800
    d = pymupdf.open()
    for n in range(2):
        img = np.full((600, 800, 3), 246, np.uint8)
        if n == 0:
            cv2.putText(img, "4096", (60, 160), cv2.FONT_HERSHEY_SIMPLEX, 2.5, (25, 25, 25), 6)
            cv2.putText(img, "Total", (560, 160), cv2.FONT_HERSHEY_SIMPLEX, 1.5, (25, 25, 25), 4)
        p = d.new_page(width=384, height=288)
        p.insert_image(p.rect, stream=cv2.imencode(".png", img)[1].tobytes())
        if n == 0:  # the text's boxes stand out above and below the ink framed
            p.insert_text((60 * k, 160 * k), "4096", fontsize=40, render_mode=3)
            p.insert_text((560 * k, 160 * k), "Total", fontsize=24, render_mode=3)
    d.new_page(width=384, height=288).insert_text((40, 60), "Sum", fontsize=14)
    d.save(str(path))
    return path


def _read(path, pno, rect):
    """The text in ``rect`` (MuPDF page space) and whether all of it is invisible."""
    with pymupdf.open(str(path)) as d:
        page = d[pno]
        text = page.get_text(clip=pymupdf.Rect(rect)).strip()
        shown = [s for s in page.get_texttrace() if pymupdf.Rect(s["bbox"]).intersects(pymupdf.Rect(rect))
                 and s["type"] != 3 and s.get("opacity", 1) > 0]
        return text, not shown


def test_a_searchable_scans_invisible_text_goes_with_the_part(tmp_path):
    src = _searchable_scan(tmp_path / "searchable.pdf")
    k = 384 / 800
    here = (50 * k, 95 * k, 300 * k, 175 * k)  # "4096", framed by its ink
    there = (50 * k, 395 * k, 300 * k, 475 * k)
    c = Client(tmp_path / "cache" / "tiles")
    try:
        c.wait(lambda m: m.get("method") == "core.ready")
        doc = ok(c.call("session.open", path=str(src)))["doc_id"]
        part, dst = _user(288, here), _user(288, there)

        def save(name):
            out = tmp_path / name
            ok(c.call("session.save_as", doc_id=doc, path=str(out)))
            return out

        # copied on its own page: the text is where the part lands too, still invisible, and
        # "Total" beside it is not copied
        r = ok(c.call("raster.clip_commit", doc_id=doc, page=0, src=part, dst=dst))
        assert r["status"] == "ok", r
        out = save("copy.pdf")
        assert _read(out, 0, here) == ("4096", True)
        assert _read(out, 0, there) == ("4096", True)
        with pymupdf.open(str(out)) as d:
            assert d[0].get_text().split().count("Total") == 1
        assert abs(_ink(out, 0, there) - _ink(out, 0, here)) < _ink(out, 0, here) * 0.2  # no visible text drawn
        # cut on its own page: gone from where it was; undo brings it back
        ok(c.call("edit.undo", doc_id=doc))
        ok(c.call("raster.clip_commit", doc_id=doc, page=0, src=part, dst=dst, cut=True))
        out = save("cut.pdf")
        assert _read(out, 0, here)[0] == "" and _read(out, 0, there)[0] == "4096"
        ok(c.call("edit.undo", doc_id=doc))
        assert _read(save("undone.pdf"), 0, there)[0] == ""
        # erased: its text goes, the rest of the line stays
        ok(c.call("raster.clip_commit", doc_id=doc, page=0, src=part, dst=part, erase=True))
        out = save("erased.pdf")
        with pymupdf.open(str(out)) as d:
            assert d[0].get_text().split() == ["Total"]
        ok(c.call("edit.undo", doc_id=doc))
        # cut to another scan, and pasted on a page of PDF text
        ok(c.call("raster.clip_commit", doc_id=doc, page=1, from_page=0, src=part, dst=dst, cut=True))
        ok(c.call("raster.clip_commit", doc_id=doc, page=2, from_page=1, src=dst,
                  dst=_user(288, (100, 150, 100 + 250 * k, 150 + 80 * k))))
        out = save("pages.pdf")
        assert _read(out, 0, here)[0] == ""
        assert _read(out, 1, there) == ("4096", True)
        assert _read(out, 2, (100, 150, 100 + 250 * k, 150 + 80 * k)) == ("4096", True)
        assert "Sum" in dict(_words(out, 2))
        v = ok(c.call("session.verify", doc_id=doc, path=str(out), timeout=120))
        assert v["ok"], v
    finally:
        c.close()


def test_text_drawn_over_a_scan_is_copied_as_the_page_shows_it(tmp_path):
    """A scan whose letters were taken off it and written again as PDF text over it (a
    page rebuilt or edited by another program), with a picture (a signature) put on it:
    the page is still one scanned image, but a part is copied as it is shown, not from
    the scan's pixels alone (which are blank paper there)."""
    k = 384 / 800
    d = pymupdf.open()
    img = np.full((600, 800, 3), 246, np.uint8)
    cv2.rectangle(img, (40, 300), (760, 304), (30, 30, 30), -1)  # the scan's own ink elsewhere
    p = d.new_page(width=384, height=288)
    p.insert_image(p.rect, stream=cv2.imencode(".png", img)[1].tobytes())
    p.insert_text((60 * k, 160 * k), "TYPE 4096", fontsize=20, color=(0.12, 0.12, 0.12))
    p.draw_line((60 * k, 170 * k), (300 * k, 170 * k), color=(0.2, 0.2, 0.2), width=1)
    sig = np.full((40, 120, 3), 255, np.uint8)
    cv2.line(sig, (5, 30), (115, 8), (40, 40, 160), 4)
    p.insert_image(pymupdf.Rect(220, 200, 340, 240), stream=cv2.imencode(".png", sig)[1].tobytes())
    src = tmp_path / "rebuilt.pdf"
    d.save(str(src))
    here, there = (50 * k, 110 * k, 330 * k, 180 * k), (50 * k, 420 * k, 330 * k, 490 * k)
    signature, below = (220, 200, 340, 240), (40, 200, 160, 240)
    c = Client(tmp_path / "cache" / "tiles")
    try:
        c.wait(lambda m: m.get("method") == "core.ready")
        doc = ok(c.call("session.open", path=str(src)))["doc_id"]

        def save(name):
            out = tmp_path / name
            ok(c.call("session.save_as", doc_id=doc, path=str(out)))
            return out

        shown = _ink(src, 0, here)
        assert shown > 300
        pv = ok(c.call("raster.clip_preview", doc_id=doc, page=0, src=_user(288, here), dst=_user(288, there)))
        assert pv["status"] == "ok"
        r = ok(c.call("raster.clip_commit", doc_id=doc, page=0, src=_user(288, here), dst=_user(288, there)))
        assert r["status"] == "ok", r
        out = save("copy.pdf")
        assert _ink(out, 0, there) > shown * 0.6  # the letters and the line, not blank paper
        assert _ink(out, 0, here) >= shown * 0.95
        with pymupdf.open(str(out)) as o:  # still text where it lands: it can be searched
            assert o[0].get_text(clip=pymupdf.Rect(there)).split() == ["TYPE", "4096"]
            assert o[0].get_text(clip=pymupdf.Rect(here)).split() == ["TYPE", "4096"]
        ok(c.call("edit.undo", doc_id=doc))
        # cut: the text over the scan goes from where it was
        ok(c.call("raster.clip_commit", doc_id=doc, page=0, src=_user(288, here), dst=_user(288, there), cut=True))
        out = save("cut.pdf")
        with pymupdf.open(str(out)) as o:
            assert o[0].get_text(clip=pymupdf.Rect(here)).strip() == ""
            assert o[0].get_text(clip=pymupdf.Rect(there)).split() == ["TYPE", "4096"]
        assert _ink(out, 0, here) < shown * 0.4  # the letters are gone; the line stays, as lines on PDF text do
        assert _ink(out, 0, there) > shown * 0.6
        ok(c.call("edit.undo", doc_id=doc))
        # the signature is copied too, and erasing it takes it off
        ok(c.call("raster.clip_commit", doc_id=doc, page=0, src=_user(288, signature), dst=_user(288, below)))
        assert _ink(save("sig.pdf"), 0, below) > 50
        ok(c.call("edit.undo", doc_id=doc))
        ok(c.call("raster.clip_commit", doc_id=doc, page=0, src=_user(288, signature), dst=_user(288, signature),
                  erase=True))
        assert _ink(save("sig-erased.pdf"), 0, signature) == 0
        assert _ink(save("sig-erased2.pdf"), 0, (40 * k, 298 * k, 760 * k, 306 * k)) > 100  # the scan's own ink stays
    finally:
        c.close()


def test_text_over_a_scan_in_an_installed_font_is_pasted_as_text_that_can_be_edited(tmp_path):
    """Text drawn over a scan in a font the app has is pasted as added text, which can be
    edited; the scan's own pixels are pasted under it."""
    font = next(bundled_font_dir().glob("NotoSansCJKtc-Regular.otf"), None) or next(bundled_font_dir().glob("*.otf"))
    d = pymupdf.open()
    img = np.full((600, 800, 3), 246, np.uint8)
    cv2.circle(img, (700, 120), 30, (30, 30, 30), -1)  # the scan's own ink beside the text
    p = d.new_page(width=384, height=288)
    p.insert_image(p.rect, stream=cv2.imencode(".png", img)[1].tobytes())
    p.insert_font(fontname="noto", fontfile=str(font))
    p.insert_text((50, 70), "Copy me", fontsize=18, fontname="noto", color=(0.1, 0.1, 0.1))
    src = tmp_path / "over.pdf"
    d.save(str(src))
    c = Client(tmp_path / "cache" / "tiles", {"REGLYPH_FONT_DIRS": str(bundled_font_dir())})
    try:
        c.wait(lambda m: m.get("method") == "core.ready")
        c.call("fonts.rebuild", timeout=120)
        doc = ok(c.call("session.open", path=str(src)))["doc_id"]
        part, dst = (40, 45, 360, 90), (40, 165, 360, 210)  # the text and the scan's dot
        r = ok(c.call("raster.clip_commit", doc_id=doc, page=0, src=_user(288, part), dst=_user(288, dst)))
        assert r["status"] == "ok", r
        out = tmp_path / "out.pdf"
        ok(c.call("session.save_as", doc_id=doc, path=str(out)))
        with pymupdf.open(str(out)) as o:
            assert o[0].get_text(clip=pymupdf.Rect(dst)).split() == ["Copy", "me"]
        hit = ok(c.call("edit.select", doc_id=doc, page=0, x=80, y=288 - 185))
        assert hit["added"] and hit["added"]["text"] == "Copy me", hit
        assert _ink(out, 0, (330, 165, 360, 210)) > 50  # the scan's dot, as pixels
    finally:
        c.close()


def test_a_producers_font_name_is_found_installed():
    """PDF producers name fonts "*Family-Style-1234": the installed face is still found."""
    from types import SimpleNamespace

    from reglyph_core.fonts.index import FontIndex
    from reglyph_core.session.clipboard import Clipboard

    import tempfile
    from pathlib import Path

    idx = FontIndex(Path(tempfile.mkdtemp()) / "f.sqlite", [bundled_font_dir()])
    idx.rebuild()
    face = idx.by_postscript_name("NotoSansCJKtc-Regular")
    if face is None:
        pytest.skip("the bundled Noto Sans CJK TC is not here")
    board = Clipboard(SimpleNamespace(editor=SimpleNamespace(fallback=SimpleNamespace(index=idx))))
    for name in ("NotoSansCJKtc-Regular", "ABCDEF+NotoSansCJKtc-Regular", f"*{face.family}-Regular-7359",
                 f"*{face.family}-7362-Identity-H"):
        assert board._installed_as(name) == "NotoSansCJKtc-Regular", name
    assert board._installed_as("*Microsoft Nothing-Bold-7359") == ""


def test_lines_in_the_part_go_with_a_cut_only_when_asked(tmp_path):
    """By default a cut or erase leaves the lines and shapes in the part (a table's rules);
    asked to, it takes off those wholly in the part, and the text edits stay where they are."""
    d = pymupdf.open()
    for _ in range(2):
        p = d.new_page(width=400, height=300)
    p = d[0]
    p.insert_text((50, 80), "Sign here", fontsize=16)
    p.draw_line((50, 95), (180, 95), color=(0, 0, 0), width=2)  # a line under it, in the part
    p.draw_rect(pymupdf.Rect(190, 70, 200, 80), color=(0, 0, 0), fill=(0, 0, 0))  # a box, in the part
    p.draw_line((20, 110), (380, 110), color=(0, 0, 0), width=1.5)  # a rule across the page
    p.insert_text((50, 200), "Total 42", fontsize=16)
    src = tmp_path / "lines.pdf"
    d.save(str(src))
    part = (40, 55, 210, 115)
    c = Client(tmp_path / "cache" / "tiles")
    try:
        c.wait(lambda m: m.get("method") == "core.ready")
        doc = ok(c.call("session.open", path=str(src)))["doc_id"]
        box = _user(300, part)
        r = ok(c.call("raster.clip_commit", doc_id=doc, page=0, src=box, dst=box, erase=True))
        assert r["status"] == "ok", r
        kept = tmp_path / "kept.pdf"
        ok(c.call("session.save_as", doc_id=doc, path=str(kept)))
        assert _ink(kept, 0, (52, 93, 178, 97)) > 300 and _ink(kept, 0, (191, 71, 199, 79)) > 50
        ok(c.call("edit.undo", doc_id=doc))
        pv = ok(c.call("raster.clip_preview", doc_id=doc, page=0, src=box, dst=box, erase=True, lines=True))
        assert pv["status"] == "ok"
        # cut with its lines to the other page
        r = ok(c.call("raster.clip_commit", doc_id=doc, page=1, from_page=0, src=box, dst=box, cut=True, lines=True))
        assert r["status"] == "ok", r
        sel = ok(c.call("edit.find", doc_id=doc, query="42"))["matches"][0]["selection"]  # after the lines: still edited
        assert ok(c.call("edit.commit", doc_id=doc, selection=sel, text="24", timeout=120))["status"] == "ok"
        out = tmp_path / "out.pdf"
        ok(c.call("session.save_as", doc_id=doc, path=str(out)))
        assert _ink(out, 0, (52, 93, 178, 97)) == 0 and _ink(out, 0, (191, 71, 199, 79)) == 0  # taken
        assert _ink(out, 0, (20, 108, 38, 112)) > 30 and _ink(out, 0, (215, 108, 380, 112)) > 300  # the rule stays
        assert _ink(out, 1, (52, 93, 178, 97)) > 300  # pasted on the other page
        with pymupdf.open(str(out)) as o:
            assert "Sign" not in o[0].get_text() and "Total 24" in o[0].get_text()
        v = ok(c.call("session.verify", doc_id=doc, path=str(out), timeout=120))
        assert v["ok"], v
    finally:
        c.close()


@pytest.mark.parametrize("turn", [0, 90])
def test_the_check_knows_the_text_a_pasted_part_brought(tmp_path, turn):
    """A word cut and pasted on its page is still found there, and that is no old text left
    over; when the word stays where it was cut, or an edit was not made, it is."""
    from reglyph_core.session.edit_session import EditSession

    d = pymupdf.open()
    p = d.new_page(width=400, height=300)
    p.set_cropbox(pymupdf.Rect(10, 20, 390, 290))
    p.insert_text((50, 80), "Hello World", fontsize=16)
    p.insert_text((50, 130), "Hallo line", fontsize=16)
    p.set_rotation(turn)
    src = tmp_path / "in.pdf"
    d.save(str(src))

    s = EditSession(src, tmp_path / "work")
    try:
        from reglyph_core.document.pdf.page_space import to_mupdf
        from reglyph_core.session.clipboard import Clipboard

        page = s.doc[0]
        word = page.search_for("World")[0] + (-1, -1, 1, 1)
        user = list((word * ~to_mupdf(page)).normalize())
        down = [user[0], user[1] - 120, user[2], user[3] - 120]
        res, _ = Clipboard(s).commit(0, 0, user, down, True, False)
        assert res["status"] == "ok", res
        moved = tmp_path / "moved.pdf"
        s.save_as(moved)
        with pymupdf.open(str(moved)) as out:
            assert out[0].get_text().count("World") == 1
        v = s.verify_saved(moved)
        assert v["ok"], v

        with pymupdf.open(str(moved)) as out:  # as if the word had not been taken off
            out[0].insert_text((word.x0 + 1, 80), "World", fontsize=16)
            out.save(str(tmp_path / "left.pdf"))
        v = s.verify_saved(tmp_path / "left.pdf")
        assert [t["issue"] for t in v["text"]] == ["old_remains"], v
    finally:
        s.close()
