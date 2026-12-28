"""Taking off what lies over the text (a stamp, a watermark, a picture) and putting it back
(ADR 0026): on a scan the coloured ink is separated from the black print, on a page of PDF
text the objects are taken off. The edit turned off puts it back, also over what was changed
meanwhile, unless it is a seal (``test_locked``)."""

from __future__ import annotations

import cv2
import numpy as np
import pymupdf
import pytest

from reglyph_core.render import lift
from reglyph_core.session.clipboard import ClipError, Clipboard
from reglyph_core.session.edit_session import EditSession

TEXT = "Total 4096 paid"
RED, BLUE = (45, 40, 205), (190, 80, 40)


def scan(tmp_path, stamp=None, name="scan.png", alpha=0.85):
    """(a page with a line of black print, stamped; the same without the stamp)."""
    d = pymupdf.open()
    p = d.new_page(width=400, height=160)
    p.insert_text((40, 80), TEXT, fontsize=20, fontname="helv")
    pix = p.get_pixmap(dpi=200)
    bare = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.w, 3).copy()
    ink = np.full_like(bare, 255)
    if stamp is not None:
        cv2.circle(ink, (340, 205), 95, stamp, 9, cv2.LINE_AA)
        cv2.putText(ink, "OK", (285, 235), 0, 2.4, stamp, 9, cv2.LINE_AA)
    page = np.clip(bare * ((1 - alpha) + alpha * ink.astype(np.float32) / 255), 0, 255).astype(np.uint8)
    out = tmp_path / name
    cv2.imwrite(str(out), page)
    return out, page, bare


BOX = (215, 95, 460, 315)
USER = [215 * 0.36, 160 - 315 * 0.36, 460 * 0.36, 160 - 95 * 0.36]


def tint(img):
    return int(((img.max(2).astype(int) - img.min(2)) > 40).sum())


@pytest.mark.parametrize("colour", [RED, BLUE])
def test_the_coloured_ink_goes_and_the_black_print_stays(tmp_path, colour):
    _, page, bare = scan(tmp_path, colour)
    out, box = lift.lift(page, BOX)
    assert tint(page) > 2000 and tint(out) == 0
    off = np.abs(out.astype(int) - bare).max(2)
    assert off.mean() < 1.5 and (off > 60).sum() < 40
    same = np.ones(off.shape, bool)
    same[box[1]:box[3], box[0]:box[2]] = False
    assert (out[same] == page[same]).all()


def test_ink_of_one_colour_is_not_told_apart(tmp_path):
    _, page, _ = scan(tmp_path, (40, 40, 40))
    with pytest.raises(lift.NoColour):
        lift.lift(page, BOX)


def test_a_picture_is_taken_off_only_when_forced():
    img = np.full((200, 200, 3), 255, np.uint8)
    img[10:190, 10:190] = (60, 60, 200)
    with pytest.raises(lift.MostlyColour):
        lift.lift(img, (0, 0, 200, 200))
    lift.lift(img, (0, 0, 200, 200), force=True)


def test_print_with_a_cast_away_from_the_stamp_is_not_touched(tmp_path):
    _, page, _ = scan(tmp_path, BLUE)
    page = page.copy()
    cv2.line(page, (20, 380), (1080, 380), (62, 40, 38), 2)  # a scanner's black is not quite black
    out, _ = lift.lift(page, (0, 60, 1100, 430))
    assert (np.abs(out[378:383].astype(int) - page[378:383]).max() < 40)


@pytest.fixture
def make(tmp_path):
    made = []

    def session(path):
        s = EditSession(path, tmp_path / f"work{len(made)}")
        made.append(s)
        return s

    yield session
    for s in made:
        s.close()


def lift_off(s, user=None, **kw):
    user = user or list(s.px_rect_to_user(0, BOX))
    res, rep = Clipboard(s).commit(0, 0, user, user, False, False, upper=True, **kw)
    assert res["status"] == "ok" and not res["detail"]
    return next(e for e in s.history()["edits"] if e["id"] == res["edit_id"])


def test_a_stamp_on_a_scan_goes_and_comes_back(tmp_path, make):
    src, page, bare = scan(tmp_path, RED)
    s = make(src)
    e = lift_off(s)
    assert e["lifted"] and e["seal"]
    assert tint(s.page_image(0).pixels) == 0
    s.set_enabled(e["id"], False)
    assert (s.page_image(0).pixels == page).all()
    s.undo()
    assert tint(s.page_image(0).pixels) == 0


def erase(s, box):
    res, _ = s.clip_commit(0, {"src": list(box), "dst": list(box[:2]), "cut": True, "erase": True})
    assert res["status"] == "ok", res
    return res["edit_id"]


def test_what_is_no_seal_goes_back_over_changed_print(tmp_path, make):
    src, page, bare = scan(tmp_path, RED)
    s = make(src)
    e = lift_off(s)
    s.set_seal(e["id"], False)
    erase(s, (255, 170, 330, 230))  # a word under it
    gone = s.page_image(0).pixels.copy()
    s.set_enabled(e["id"], False)
    now = s.page_image(0).pixels
    assert tint(now) > 0.9 * tint(page) - 400  # the mark is back
    dark = lambda a: int((a.max(2) < 90).sum())  # noqa: E731
    assert dark(now) <= dark(gone) + 60  # ... and the word is not
    # the same when the project is opened again
    s.save_project(tmp_path / "p.reglyph")
    _, recs = EditSession.read_project(tmp_path / "p.reglyph")
    t = EditSession(src, tmp_path / "again")
    try:
        t.load_records(recs)
        assert (t.page_image(0).pixels == now).all()
    finally:
        t.close()
    # and an edit made after it came back is on top of it
    erase(s, (30, 330, 90, 380))
    s.set_enabled(e["id"], True)
    assert tint(s.page_image(0).pixels) == 0


def pdf(tmp_path, over, name="native.pdf"):
    d = pymupdf.open()
    p = d.new_page(width=400, height=160)
    p.insert_text((40, 80), TEXT, fontsize=20, fontname="helv")
    p.draw_line((30, 90), (300, 90), color=(0, 0, 0))
    over(p)
    out = tmp_path / name
    d.save(out)
    return out


def ring(p):
    p.draw_circle((110, 74), 34, color=(0.85, 0.15, 0.15), width=2.5)


def picture(p):
    im = np.zeros((200, 200, 4), np.uint8)
    cv2.circle(im, (100, 100), 90, (40, 40, 215, 200), 12)
    p.insert_image(pymupdf.Rect(76, 40, 144, 108), stream=cv2.imencode(".png", im)[1].tobytes())


def annotation(p):
    p.add_stamp_annot(pymupdf.Rect(70, 50, 190, 100), stamp=0)


def words(p):
    p.insert_text((50, 84), "RECEIVED", fontsize=20, color=(0.8, 0.1, 0.1))


def white_box(p):
    p.draw_rect(pymupdf.Rect(90, 60, 150, 86), color=None, fill=(1, 1, 1))


def watermark(p):
    p.insert_text((50, 95), "COPY", fontsize=44, color=(0.85, 0.85, 0.85))


def seen(s):
    pix = s.doc[0].get_pixmap(dpi=144)
    return np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.w, pix.n)[..., :3].astype(int)


@pytest.mark.parametrize("over", [ring, picture, annotation, words, white_box, watermark])
def test_what_lies_over_pdf_text_goes_and_comes_back(tmp_path, make, over):
    s, bare = make(pdf(tmp_path, over)), make(pdf(tmp_path, lambda p: None, "bare.pdf"))
    was = seen(s)
    part = [25, 30, 260, 140]
    before = seen(s)
    shown = Clipboard(s).preview(0, 0, part, part, False, False, tmp_path / "out", upper=True)
    assert shown["status"] == "ok" and (seen(s) == before).all() and not s.records
    e = lift_off(s, part)
    assert e["lifted"]
    assert np.abs(seen(s) - seen(bare)).max() < 12, over.__name__
    assert TEXT in s.doc[0].get_text()
    s.set_enabled(e["id"], False)
    assert (seen(s) == was).all()


def test_plain_text_has_nothing_over_it(tmp_path, make):
    s = make(pdf(tmp_path, lambda p: None))
    with pytest.raises(ClipError) as e:
        lift_off(s, [25, 30, 260, 140])
    assert e.value.code == "no_colour" and not s.records


def test_a_picture_partly_in_the_part_is_lifted_in_its_pixels(tmp_path, make):
    src, page, _ = scan(tmp_path, BLUE)
    d = pymupdf.open()
    p = d.new_page(width=500, height=500)
    p.insert_text((40, 40), "A page of text", fontsize=12)
    p.insert_image(pymupdf.Rect(40, 100, 440, 260), filename=str(src))  # 200 dpi, as it was made
    out = tmp_path / "holds.pdf"
    d.save(out)
    s = make(out)
    e = lift_off(s, [40 + USER[0], 500 - 260 + USER[1], 40 + USER[2], 500 - 260 + USER[3]])
    assert e["engine"] == "raster"
    assert tint(seen(s).astype(np.uint8)) < 20
