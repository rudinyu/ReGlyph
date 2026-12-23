"""The compare view: an edited page beside the page as opened, and the places
where the two look different."""

from __future__ import annotations

import os
from pathlib import Path

import cv2
import numpy as np
import pymupdf
import pytest

from reglyph_core.fonts.index import bundled_font_dir
from reglyph_core.rpc.protocol import ErrorCode
from reglyph_core.session.verify import changed_areas

from .test_rpc import Client


def ok(m):
    assert "result" in m, m
    return m["result"]


@pytest.fixture
def client(tmp_path):
    c = Client(tmp_path / "cache" / "tiles")
    c.wait(lambda m: m.get("method") == "core.ready")
    yield c
    c.close()


def _pdf(path: Path, rotate: int = 0) -> Path:
    with pymupdf.open() as d:
        for n in range(2):
            pg = d.new_page(width=400, height=300)
            pg.insert_text((50, 80), f"Total 1234 page {n}", fontsize=16)
            pg.insert_text((50, 200), "Paid 5678 today", fontsize=16)
            pg.set_rotation(rotate)
        d.save(str(path))
    return path


def _tile(c, doc, rev, page=0):
    return cv2.imread(ok(c.call("page.render_tile", doc_id=doc, page=page, scale=2.0, rev=rev))["file"])


def _edit(c, doc, x, y, text):
    sel = ok(c.call("edit.select", doc_id=doc, page=0, x=x, y=y, mode="word"))["selection"]
    return ok(c.call("edit.commit", doc_id=doc, selection=sel, text=text)), sel


@pytest.mark.parametrize("rotate", [0, 90])
def test_an_edited_page_is_shown_as_it_was_and_its_changes_are_found(client, tmp_path, rotate):
    src = _pdf(tmp_path / "a.pdf", rotate)
    doc = ok(client.call("session.open", path=str(src)))["doc_id"]
    client.call("view.set_visible", doc_id=doc, first=0, last=1)
    before = _tile(client, doc, 0)
    assert ok(client.call("page.differences", doc_id=doc, page=0)) == {"rev": 0, "areas": []}
    res, sel = _edit(client, doc, 105, 225, "4321")  # the digits after "Total"
    assert res["status"] == "ok" and res["changes"]["page_revs"] == {"0": 1}
    assert np.array_equal(_tile(client, doc, 0), before)  # revision 0 stays the page as opened
    assert not np.array_equal(_tile(client, doc, 1), before)

    d = ok(client.call("page.differences", doc_id=doc, page=0))
    assert d["rev"] == 1 and len(d["areas"]) == 1  # one word, one place
    (x0, y0, x1, y1), (sx0, sy0, sx1, sy1) = d["areas"][0], sel["rect"]
    assert sx0 - 3 <= x0 < x1 <= sx1 + 3 and sy0 - 3 <= y0 < y1 <= sy1 + 3
    assert ok(client.call("page.differences", doc_id=doc, page=1))["areas"] == []

    _edit(client, doc, 100, 105, "8765")  # a second place, on the line below
    d = ok(client.call("page.differences", doc_id=doc, page=0))
    assert d["rev"] == 2 and len(d["areas"]) == 2
    # an older revision than the current one that is not the original stays refused
    assert client.call("page.render_tile", doc_id=doc, page=0, scale=2.5, rev=1)["error"]["code"] == ErrorCode.STALE

    ok(client.call("edit.undo", doc_id=doc))
    ok(client.call("edit.undo", doc_id=doc))
    assert ok(client.call("page.differences", doc_id=doc, page=0))["areas"] == []


def test_a_file_changed_on_disk_is_not_shown_as_the_original(client, tmp_path):
    src = _pdf(tmp_path / "a.pdf")
    doc = ok(client.call("session.open", path=str(src)))["doc_id"]
    client.call("view.set_visible", doc_id=doc, first=0, last=1)
    _edit(client, doc, 105, 225, "4321")
    other = _pdf(tmp_path / "b.pdf", 90)
    try:
        os.replace(other, src)
    except PermissionError:  # Windows: the core has the file open, so nothing can take its place ...
        ok(client.call("page.render_tile", doc_id=doc, page=0, scale=3.0, rev=0))  # ... and it is still the original
        assert ok(client.call("page.differences", doc_id=doc, page=0))["areas"]
        return
    for r in (client.call("page.render_tile", doc_id=doc, page=0, scale=3.0, rev=0),
              client.call("page.differences", doc_id=doc, page=0)):
        assert r["error"]["code"] == ErrorCode.SOURCE_CHANGED
    ok(client.call("page.render_tile", doc_id=doc, page=0, scale=3.0, rev=1))  # the edited page still draws
    ok(client.call("page.render_tile", doc_id=doc, page=1, scale=3.0, rev=0))  # and one without edits


def test_changes_far_apart_are_places_of_their_own():
    def page(texts):
        d = pymupdf.open()
        pg = d.new_page(width=400, height=300)
        for x, y, t in texts:
            pg.insert_text((x, y), t, fontsize=14)
        return d

    a = page([(40, 60, "Amount 111"), (300, 60, "222"), (40, 78, "Tax 333")])
    b = page([(40, 60, "Amount 888"), (300, 60, "777"), (40, 78, "Tax 666")])
    got = changed_areas(a[0], b[0])
    assert len(got) == 3 and changed_areas(a[0], a[0]) == []
    assert [round(r[1]) for r in got] == sorted(round(r[1]) for r in got)


def test_the_parts_of_a_large_character_are_one_place():
    """The strokes of 三 or 昌 in a heading stand further apart than small lines do."""
    font = str(bundled_font_dir() / "NotoSerifCJKtc-Regular.otf")

    def page(heading, small, rotate=0):
        d = pymupdf.open()
        pg = d.new_page(width=400, height=300)
        pg.insert_font("F", font)
        pg.insert_text((40, 80), heading, fontname="F", fontsize=48)
        for i, t in enumerate(small):
            pg.insert_text((40, 120 + 11 * i), t, fontname="F", fontsize=9)
        pg.set_rotation(rotate)
        return d

    a, b = page("二口合約", ["甲乙", "丙丁"]), page("三口合約", ["甲己", "丙千"])
    assert len(changed_areas(a[0], b[0])) == 3  # the heading's character, and one in each small line
    a, b = page("二口合約", [], 90), page("三口合約", [], 90)
    assert len(changed_areas(a[0], b[0])) == 1
    # the same on a picture, where the edited line is known from the edit
    def scan(d):
        pic = d[0].get_pixmap(dpi=144)
        out = pymupdf.open()
        out.new_page(width=400, height=300).insert_image((0, 0, 400, 300), pixmap=pic)
        return out

    a, b = scan(page("二口合約", [])), scan(page("三口合約", []))
    assert len(changed_areas(a[0], b[0])) > 1 == len(changed_areas(a[0], b[0], [(40, 35, 240, 92)]))
