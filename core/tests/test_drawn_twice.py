"""Text a PDF page draws more than once in the same place: bold made by drawing it twice, a
drop shadow, a coloured outline, an invisible copy to be searched. Only one copy used to be
edited, and the old text stayed under or over the new one; and text under a picture of the
whole page was edited though the page shows the picture."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pymupdf
import pytest

from reglyph_core.document.opener import page_is_scan
from reglyph_core.session.edit_session import EditSession

OLD, NEW = "Total 4096 paid", "Total 7351 paid"


def put(p, t, dx=0.0, dy=0.0, color=(0, 0, 0), rm=0):
    p.insert_text((40 + dx, 80 + dy), t, fontsize=20, fontname="helv", color=color, render_mode=rm)


def faux(p, t):
    for d in ((0, 0), (0.3, 0), (0, 0.3), (0.3, 0.3)):
        put(p, t, *d)


def shadow(p, t):
    put(p, t, 1.2, 1.2, (0.7, 0.7, 0.7))
    put(p, t)


def outline(p, t):
    put(p, t, rm=1, color=(0.8, 0.1, 0.1))
    put(p, t)


def copy_after(p, t):
    put(p, t)
    put(p, t, rm=3)


def copy_before(p, t):
    put(p, t, rm=3)
    put(p, t)


def make(path, draw, text):
    d = pymupdf.open()
    draw(d.new_page(width=400, height=160), text)
    d.save(path)
    return path


def seen(doc):
    pix = doc[0].get_pixmap(dpi=144)
    return np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.w, pix.n)[..., :3].astype(int)


@pytest.fixture
def pair(tmp_path):
    made = []

    def sessions(draw, new=NEW):
        s = [EditSession(make(tmp_path / f"{k}.pdf", draw, t), tmp_path / k) for k, t in (("old", OLD), ("new", new))]
        made.extend(s)
        return s

    yield sessions
    for s in made:
        s.close()


@pytest.mark.parametrize("draw", [faux, shadow, outline, copy_after, copy_before])
def test_every_copy_is_changed(pair, tmp_path, draw):
    s, want = pair(draw)
    was = seen(s.doc)
    found, _ = s.find("4096")
    assert len(found) == 1  # one text, however often it is drawn
    shown = s.preview(found[0].selection, "7351", None, 2.0, tmp_path / "shown")
    assert shown["status"] == "ok" and (seen(s.doc) == was).all()
    res, _ = s.commit(found[0].selection, "7351")
    assert res["status"] == "ok"
    assert "4096" not in s.doc[0].get_text() and not s.find("4096")[0]
    assert np.abs(seen(s.doc) - seen(want.doc)).max() < 40
    # the project, the copy saved, and undone
    _, recs = EditSession.read_project(Path(s.save_project(tmp_path / "p")))
    again = EditSession(tmp_path / "old.pdf", tmp_path / "again")
    try:
        again.load_records(recs)
        assert (seen(again.doc) == seen(s.doc)).all()
    finally:
        again.close()
    s.save_as(tmp_path / "out.pdf")
    with pymupdf.open(tmp_path / "out.pdf") as d:
        assert "4096" not in d[0].get_text()
    s.undo()
    assert (seen(s.doc) == was).all()


def test_replace_all_changes_every_copy_once(pair):
    s, want = pair(faux)
    found, _ = s.find("Total")
    res, _ = s.replace_all([m.selection for m in found], "Sum")
    assert [r["status"] for r in res] == ["ok"]
    assert s.doc[0].get_text().count("Sum") == 4 and "Total" not in s.doc[0].get_text()


def test_an_edit_made_again_goes_on_from_the_first(pair):
    s, want = pair(faux, "Total 99 paid")
    s.commit(s.find("4096")[0][0].selection, "7351")
    s.commit(s.find("7351")[0][0].selection, "99")
    assert "7351" not in s.doc[0].get_text() and s.doc[0].get_text().count("99") == 4


def test_the_same_words_elsewhere_are_not_a_copy(pair):
    def two(p, t):
        put(p, t)
        put(p, t, 0, 22)

    s, _ = pair(two)
    assert len(s.find("4096")[0]) == 2
    s.commit(s.find("4096")[0][0].selection, "7351")
    text = s.doc[0].get_text()
    assert "7351" in text and "4096" in text


def picture(text):
    d = pymupdf.open()
    put(d.new_page(width=400, height=160), text)
    return d[0].get_pixmap(dpi=200).tobytes("png")


def under(p, t):
    put(p, t)
    p.insert_image(p.rect, stream=picture(t))


def test_text_under_a_picture_of_the_page_is_not_what_the_page_shows(pair):
    s, _ = pair(under)
    assert page_is_scan(s.doc[0])
    res, _ = s.commit(s.find("4096")[0][0].selection, "7351")
    assert res["status"] == "unsupported" and not s.records


@pytest.mark.parametrize("draw", ["behind", "see-through", "small"])
def test_other_pictures_leave_the_text_editable(pair, draw):
    def page(p, t):
        if draw == "behind":
            p.insert_image(p.rect, stream=picture(""))
        put(p, t)
        if draw == "see-through":
            pix = pymupdf.Pixmap(pymupdf.csRGB, (0, 0, 40, 16), True)
            pix.clear_with(200)
            pix.set_alpha(bytes([60] * (40 * 16)))
            p.insert_image(p.rect, pixmap=pix)
        if draw == "small":
            p.insert_image(pymupdf.Rect(300, 100, 390, 150), stream=picture("x"))

    s, _ = pair(page)
    assert not page_is_scan(s.doc[0])
    res, _ = s.commit(s.find("4096")[0][0].selection, "7351")
    assert res["status"] == "ok" and "7351" in s.doc[0].get_text()
