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


def small_print(dpi, ink, how, dark=25):
    """(small black print at ``dpi`` under a stamp, the same without the stamp, how much ink)."""
    d = pymupdf.open()
    p = d.new_page(width=300, height=150)
    for i in range(5):
        p.insert_text((20, 30 + 24 * i), f"Item {i}  bracket {17 * i + 12} x 899   9787.0{i}", fontsize=9 + i,
                      fontname=("helv", "tiro", "cour")[i % 3])
        p.draw_line((12, 36 + 24 * i), (288, 36 + 24 * i), width=0.8)
    pix = p.get_pixmap(dpi=2 * dpi)
    k = pix.w / 300
    bare = dark + np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.w, 3).astype(np.float32) * (255 - dark) / 255
    cover = np.zeros(bare.shape[:2], np.uint8)
    cv2.ellipse(cover, (int(170 * k), int(75 * k)), (int(70 * k), int(48 * k)), 0, 0, 360, 255, int(2 * k), cv2.LINE_AA)
    cv2.putText(cover, "PAID", (int(115 * k), int(92 * k)), 0, 1.55 * k, 255, int(5 * k), cv2.LINE_AA)
    cover = cover.astype(np.float32) / 255
    page = bare * (1 - cover[..., None] * (1 - ink(cover.shape, k)))

    def scanned(a):
        a = cv2.resize(a, (pix.w // 2, pix.h // 2), interpolation=cv2.INTER_AREA)
        if how == "jpeg":
            a = cv2.imdecode(cv2.imencode(".jpg", cv2.GaussianBlur(a, (0, 0), 0.6), [1, 75])[1], 1)
        return np.clip(a, 0, 255).astype(np.uint8)

    k /= 2
    return scanned(page), scanned(bare), cv2.resize(cover, (pix.w // 2, pix.h // 2)), \
        [int(v * k) for v in (92, 20, 248, 130)]


def gone_and_left(out, bare, cover):
    """(the share of the print under the ink that is gone, the share of the bare paper left dark)."""
    now, was = out.max(2).astype(int), bare.max(2).astype(int)
    paper = cv2.erode((was > 215).astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    under = cover > 0.15
    return (now > was + 80)[under & (was < 110)].mean(), (now < was - 50)[under & paper].mean()


@pytest.mark.parametrize("how", ["clean", "jpeg"])
@pytest.mark.parametrize("dpi", [150, 200, 300])
@pytest.mark.parametrize("colour", [RED, BLUE, (60, 30, 170), (200, 60, 120), (110, 45, 30)])
def test_small_print_under_a_stamp_stays_whole_on_a_coarse_scan(colour, dpi, how):
    ink = 1 - 0.85 * (1 - np.array(colour, np.float32) / 255)
    page, bare, cover, box = small_print(dpi, lambda shape, k: ink, how)
    gone, left = gone_and_left(lift.lift(page, box)[0], bare, cover)
    assert gone < 0.02 and left < (0.12 if colour[2] == 30 else 0.02)  # (a navy ink is nearly black itself)


@pytest.mark.parametrize("dpi", [150, 200])
@pytest.mark.parametrize("through", [(0.72, 0.12, 0.04), (0.10, 0.08, 0.78)])
def test_a_wet_stamps_dense_spots_are_no_print(through, dpi):
    """Ink so thick that it is black here and there, on bare paper and over print."""
    def ink(shape, k):
        rng = np.random.default_rng(3)
        thick = sum(0.35 * cv2.resize(rng.normal(0, 1, (int(shape[0] / g / k) + 1, int(shape[1] / g / k) + 1))
                                      .astype(np.float32), shape[::-1], interpolation=cv2.INTER_CUBIC) for g in (1.5, 5))
        return np.array(through, np.float32) ** (1.6 * np.exp(thick))[..., None]

    page, bare, cover, box = small_print(dpi, ink, "clean", dark=5)
    gone, left = gone_and_left(lift.lift(page, box)[0], bare, cover)
    assert gone < 0.05 and left < 0.04


@pytest.mark.parametrize("colour", [RED, BLUE, (60, 30, 170), (200, 60, 120)])
@pytest.mark.parametrize("dpi", [150, 200])
@pytest.mark.parametrize("cover, quality, most", [(0.97, 30, 0.15), (0.7, 60, 0.04)])
def test_print_under_thick_ink_in_a_strongly_compressed_scan(colour, dpi, cover, quality, most):
    """The colour is kept at half the size there; light and dark still tell the strokes."""
    ink = 1 - cover * (1 - np.array(colour, np.float32) / 255)
    page, bare, where, box = small_print(dpi, lambda shape, k: ink, "clean")
    page = cv2.imdecode(cv2.imencode(".jpg", cv2.GaussianBlur(page, (0, 0), 0.5), [1, quality])[1], 1)
    out, _ = lift.lift(page, box)
    gone, left = gone_and_left(out, bare, where)
    assert gone < most and left < 0.035  # (by its colour alone up to 0.36 was gone)
    if dpi == 150 and cover > 0.9:
        assert lift.print_in_doubt(page, out, box)


def test_only_colour_kept_at_half_the_size_is_coarse():
    page, _, _, box = small_print(200, lambda shape, k: np.array(RED, np.float32) / 255, "clean")
    part = page[box[1]:box[3], box[0]:box[2]]
    assert not lift._coarse_colour(part)
    assert not lift._coarse_colour(cv2.GaussianBlur(part, (0, 0), 1.0))
    for quality in (30, 90):
        got = cv2.imdecode(cv2.imencode(".jpg", page, [1, quality])[1], 1)
        for d in (0, 1):  # wherever the frame begins
            assert lift._coarse_colour(got[box[1] + d:box[3], box[0]:box[2]])
    out, _ = lift.lift(page, box)
    assert not lift.print_in_doubt(page, out, box)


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


def photo(h, w, seed=5):
    """Made up: soft shapes of many colours, light and dark."""
    r = np.random.default_rng(seed)
    out = sum(a * cv2.resize(r.normal(0, 1, (g, g, 3)).astype(np.float32), (w, h), interpolation=cv2.INTER_CUBIC)
              for g, a in ((3, 60), (9, 25)))
    return np.clip(120 + out, 0, 255).astype(np.uint8)


def test_print_with_a_cast_away_from_the_stamp_is_not_touched(tmp_path):
    _, page, _ = scan(tmp_path, BLUE)
    page = page.copy()
    cv2.line(page, (20, 380), (1080, 380), (62, 40, 38), 2)  # a scanner's black is not quite black
    out, _ = lift.lift(page, (0, 60, 1100, 430))
    assert (np.abs(out[378:383].astype(int) - page[378:383]).max() < 40)


def noisy(page, seed=3):
    """As a colour scanner sees it: no black is quite without colour."""
    out = page.astype(np.float32) * 0.94 + 9
    out += cv2.GaussianBlur(np.random.default_rng(seed).normal(0, 5, page.shape).astype(np.float32), (0, 0), 1.0)
    return np.clip(out, 0, 255).astype(np.uint8)


def test_a_colour_scan_of_black_print_has_nothing_to_take_off(tmp_path):
    _, page, _ = scan(tmp_path)
    page = noisy(page)
    jpeg = cv2.imdecode(cv2.imencode(".jpg", page, [cv2.IMWRITE_JPEG_QUALITY, 85])[1], cv2.IMREAD_COLOR)
    for img in (page, jpeg):
        with pytest.raises(lift.NoColour):
            lift.lift(img, (60, 100, 700, 330))


@pytest.mark.parametrize("colour", [RED, BLUE])
def test_on_a_colour_scan_the_print_beside_a_stamp_keeps_every_stroke(tmp_path, colour):
    page = noisy(scan(tmp_path, colour)[1])
    out, _ = lift.lift(page, (60, 60, 1050, 400))
    assert tint(out) == 0
    away = np.s_[60:400, 460:1050]  # words the stamp does not reach
    assert (out[away] == page[away]).all()


def test_a_thin_rule_beside_and_under_a_stamp_stays_whole():
    page = np.full((240, 300, 3), 255, np.uint8)  # drawn by a program: a rule one pixel wide
    cv2.circle(page, (120, 120), 90, (90, 70, 215), 2, cv2.LINE_AA)
    page[20:220, 212] = 0  # two pixels from the ring
    page[120, 100:290] = 0  # through it
    out, _ = lift.lift(page, (20, 20, 216, 220))
    assert tint(out) == 0
    assert (out[20:220, 212] == 0).all()
    assert (out[120, 100:290].max(axis=1) < 60).all()
    out[20:220, 212] = 255
    out[120, 100:290] = 255
    assert out.min() > 225  # ... and nothing else is left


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


def test_fine_print_under_thick_ink_is_to_be_compared(tmp_path, make):
    """Once, with the lift that did it: not again with the next one."""
    ink = 1 - 0.97 * (1 - np.array(RED, np.float32) / 255)
    page, _, _, box = small_print(150, lambda shape, k: ink, "clean")
    src = tmp_path / "thick.jpg"
    cv2.imwrite(str(src), cv2.GaussianBlur(page, (0, 0), 0.5), [cv2.IMWRITE_JPEG_QUALITY, 40])
    s = make(src)
    b, part = Clipboard(s), list(s.px_rect_to_user(0, box))
    res, _ = b.commit(0, 0, part, part, False, False, upper=True)
    assert (res["status"], res["detail"]) == ("ok", lift.LOOK)
    clear = list(s.px_rect_to_user(0, (0, 0, 12, 12)))
    res, _ = b.commit(0, 0, clear, clear, False, True)
    assert lift.LOOK not in res["detail"]


def test_a_piece_of_a_photo_is_taken_off_only_when_the_user_insists(tmp_path, make):
    src, page, _ = scan(tmp_path, RED)
    page = page.copy()
    page[250:430, 700:1000] = photo(180, 300)
    cv2.imwrite(str(src), page)
    s = make(src)
    part = list(s.px_rect_to_user(0, (600, 200, 850, 400)))
    b = Clipboard(s)
    for call in (lambda: b.preview(0, 0, part, part, False, False, tmp_path, upper=True),
                 lambda: b.commit(0, 0, part, part, False, False, upper=True)):
        with pytest.raises(ClipError) as e:
            call()
        assert (e.value.code, str(e.value)) == ("complex_background", lift.PICTURE)
    assert not s.history()["edits"]
    lift_off(s, part, force=True)
    now = s.page_image(0).pixels
    assert (now != page).any()
    s._replay({0})  # made, it stays made
    assert (s.page_image(0).pixels == now).all()
    lift_off(s)  # the stamp beside it goes unasked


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


MAROON = (0.5, 0, 0)


def invoice(p):
    """A form printed in dark red with a red seal as an annotation over its title."""
    p.insert_text((40, 40), "TAX INVOICE", fontsize=18, color=MAROON)
    p.draw_line((30, 46), (260, 46), color=MAROON)
    p.insert_text((40, 120), "Buyer:", fontsize=12, color=MAROON)
    p.insert_text((40 + pymupdf.get_text_length("Buyer", fontsize=12) + 0.5, 120), "9135", fontsize=12)  # into the colon


def seal_annot(p):
    invoice(p)
    p.add_stamp_annot(pymupdf.Rect(60, 20, 180, 60), stamp=0)


def seal_drawn(p):
    invoice(p)
    p.draw_circle((110, 40), 30, color=(0.9, 0.1, 0.1), width=2.5)
    p.insert_text((90, 62), "PAID", fontsize=12, color=(0.9, 0.1, 0.1))


def framed(p):
    """... in a frame and a grid, each drawn as one path."""
    seal_drawn(p)
    p.draw_rect(pymupdf.Rect(28, 5, 380, 150), color=(0.9, 0.1, 0.1), width=1)
    shape = p.new_shape()
    for x in (28, 150, 380):
        shape.draw_line((x, 100), (x, 140))
    shape.draw_line((28, 100), (380, 100))
    shape.finish(color=MAROON, width=1)
    shape.commit()


@pytest.mark.parametrize("over", [seal_annot, seal_drawn])
def test_a_forms_own_coloured_print_is_not_taken_off_with_the_seal(tmp_path, make, over):
    s, bare = make(pdf(tmp_path, over)), make(pdf(tmp_path, invoice, "bare.pdf"))
    was = seen(s)
    e = lift_off(s, [25, 20, 390, 155])
    assert np.abs(seen(s) - seen(bare)).max() < 12
    assert "TAX INVOICE" in s.doc[0].get_text() and "Buyer" in s.doc[0].get_text()
    s.set_enabled(e["id"], False)
    assert (seen(s) == was).all()


def test_a_frame_around_the_text_is_not_over_it(tmp_path, make):
    s = make(pdf(tmp_path, framed))
    lift_off(s, [20, 1, 395, 159])
    page = s.doc[0]
    left = [d for d in page.get_drawings() if (d["color"] or (0, 0, 0))[0] > 0.3]
    boxes = [tuple(round(v) for v in d["rect"]) for d in left]
    assert (28, 5, 380, 150) in boxes and (28, 100, 380, 140) in boxes and len(boxes) == 3  # and the title's rule
    assert "PAID" not in page.get_text() and "TAX INVOICE" in page.get_text()
    assert len(s.history()["edits"]) == 2


def test_what_was_taken_off_together_goes_back_together(tmp_path, make):
    """The ring and the words of a drawn seal are two edits: none of them counts as a change under the other."""
    for which in (0, -1):
        s = make(pdf(tmp_path, seal_drawn, f"drawn{which}.pdf"))
        was = seen(s)
        lift_off(s, [25, 20, 390, 155])
        off = seen(s)
        ids = [e["id"] for e in s.history()["edits"]]
        assert len(ids) == 2 and all(e["lifted"] and e["seal"] for e in s.history()["edits"])
        s.set_enabled(ids[which], False)
        assert (seen(s) == was).all() and not any(e["enabled"] for e in s.history()["edits"])
        s.undo()
        assert (seen(s) == off).all()
        s.redo()
        s.set_enabled(ids[which], True)
        assert (seen(s) == off).all()
        s.set_seal(ids[which], False)
        assert not any(e["seal"] for e in s.history()["edits"])


def stamped_form(p, at=(56, 20, 176, 60), words="PAID"):
    """A seal drawn from an object of its own."""
    art = pymupdf.open()
    q = art.new_page(width=120, height=40)
    q.draw_rect(pymupdf.Rect(2, 2, 118, 38), color=(0.9, 0.1, 0.1), width=2)
    q.insert_text((30, 26), words, fontsize=18, color=(0.9, 0.1, 0.1))
    p.show_pdf_page(pymupdf.Rect(at), art, 0)


def seal_form(p):
    invoice(p)
    stamped_form(p)


def seal_picture(p):
    invoice(p)
    im = np.zeros((80, 240, 4), np.uint8)
    cv2.ellipse(im, (120, 40), (110, 34), 0, 0, 360, (40, 40, 215, 220), 8)
    p.insert_image(pymupdf.Rect(60, 20, 180, 60), stream=cv2.imencode(".png", im)[1].tobytes())


# the seals stand at (60, 20)-(180, 60), the form 4 to the left, the drawn one at (80, 10)-(140, 70); page 160 high
CUTS = [[70, 90, 200, 158], [40, 105, 200, 155], [30, 90, 165, 155], [64, 103, 176, 137]]


@pytest.mark.parametrize("over", [seal_annot, seal_form, seal_picture, seal_drawn])
@pytest.mark.parametrize("part", CUTS)
def test_a_frame_that_cuts_the_edge_of_a_seal_takes_all_of_it(tmp_path, make, over, part):
    s, bare = make(pdf(tmp_path, over)), make(pdf(tmp_path, invoice, "bare.pdf"))
    was = seen(s)
    shown = Clipboard(s).preview(0, 0, part, part, False, False, tmp_path / "out", upper=True)
    e = lift_off(s, part)
    assert np.abs(seen(s) - seen(bare)).max() < 12
    assert "TAX INVOICE" in s.doc[0].get_text()
    if over is not seal_drawn:  # the preview shows all that goes, and saving checks no less
        x0, y0, x1, y1 = shown["rect"]
        assert x0 <= 62 and x1 >= 174 and y0 <= 105 and y1 >= 135  # (the annotation is less high than its box)
    s.save_as(tmp_path / "off.pdf")
    assert s.verify_saved(tmp_path / "off.pdf")["ok"]
    s.set_enabled(e["id"], False)
    assert (seen(s) == was).all()


@pytest.mark.parametrize("over", [seal_annot, seal_form, seal_picture, seal_drawn])
def test_a_frame_with_only_a_corner_of_a_seal_leaves_the_page_alone(tmp_path, make, over):
    s = make(pdf(tmp_path, over))
    was = seen(s)
    with pytest.raises(ClipError) as e:
        lift_off(s, [30, 105, 95, 135])  # "TAX IN"
    assert e.value.code == "no_colour" and "frame all of it" in str(e.value)
    assert (seen(s) == was).all() and not s.records


def test_a_seal_several_pages_share_is_not_mistaken_for_the_title(tmp_path, make):
    d = pymupdf.open()
    for _ in range(2):
        invoice(d.new_page(width=400, height=160))
    stamped_form(d[0], words="")
    kind, res = d.xref_get_key(d.page_xref(0), "Resources")
    x = int(res.split()[0]) if kind == "xref" else None
    if x is None:
        x = d.get_new_xref()
        d.update_object(x, res)
        d.xref_set_key(d.page_xref(0), "Resources", f"{x} 0 R")
    d.xref_set_key(d.page_xref(1), "Resources", f"{x} 0 R")
    out = tmp_path / "shared.pdf"
    d.save(out)
    s = make(out)
    was = seen(s)
    with pytest.raises(ClipError) as e:
        lift_off(s, [30, 90, 200, 155])
    assert "other pages" in str(e.value)
    assert (seen(s) == was).all() and not s.records


def test_a_page_wide_mark_is_not_taken_with_most_of_the_page(tmp_path, make):
    """A watermark across the page: only a frame around all of it means it."""
    def page(p):
        invoice(p)
        im = np.zeros((300, 780, 4), np.uint8)
        cv2.line(im, (10, 290), (770, 10), (40, 40, 215, 120), 12)
        p.insert_image(pymupdf.Rect(35, 15, 335, 145), stream=cv2.imencode(".png", im)[1].tobytes())
    s = make(pdf(tmp_path, page))
    was = seen(s)
    with pytest.raises(ClipError):
        lift_off(s, [2, 2, 280, 158])
    assert (seen(s) == was).all()
    lift_off(s, [1, 1, 399, 159])
    assert np.abs(seen(s) - seen(make(pdf(tmp_path, invoice, "bare.pdf")))).max() < 12


@pytest.mark.parametrize("wide", [390, 180])
def test_a_forms_own_grid_that_touches_a_letter_is_no_stamp(tmp_path, make, wide):
    """A label framed alone goes as before, and the grid around it is not in question."""
    def page(p):
        invoice(p)
        for y in (75, 98, 128, 150):  # the first runs through "Total 4096 paid"
            p.draw_line((10, y), (wide, y), color=(0.5, 0, 0), width=1)
        for x in (10, 90, wide):
            p.draw_line((x, 75), (x, 150), color=(0.5, 0, 0), width=1)
    s = make(pdf(tmp_path, page))
    lift_off(s, [35, 30, 70, 52])  # "Buyer:"
    text = s.doc[0].get_text()
    assert "Buyer" not in text and "9135" in text and "TAX INVOICE" in text
    assert [r.engine for r in s.records] == ["pdf_text"]


def test_a_seal_wholly_framed_goes_also_where_the_frame_cuts_another(tmp_path, make):
    def two(p, both=True):
        invoice(p)
        if both:
            p.draw_circle((90, 45), 28, color=(0.9, 0.1, 0.1), width=2)
        p.draw_rect(pymupdf.Rect(105, 28, 300, 74), color=(0.1, 0.2, 0.9), width=2)
    s = make(pdf(tmp_path, two))
    lift_off(s, [58, 84, 122, 147])
    left = make(pdf(tmp_path, lambda p: two(p, False), "one.pdf"))
    assert np.abs(seen(s) - seen(left)).max() < 12


def test_coloured_print_with_nothing_over_it_still_goes_when_framed(tmp_path, make):
    s = make(pdf(tmp_path, invoice))
    lift_off(s, [30, 105, 260, 140])
    assert "TAX INVOICE" not in s.doc[0].get_text() and "Buyer" in s.doc[0].get_text()


# (what stands on bare paper, or is of one ink with the form)

def empty_form(p, text=True, grid=True):
    """A form with everything in one ink: title, labels, grid."""
    if text:
        p.insert_text((40, 24), "TAX INVOICE", fontsize=16, color=MAROON)
        for i in range(3):
            p.insert_text((40, 56 + 24 * i), f"Item {i}", fontsize=10, color=MAROON)
            p.insert_text((150, 56 + 24 * i), f"Bracket {i}7 x 899", fontsize=10)
    if grid:
        for y in (40, 64, 88, 112, 136):
            p.draw_line((30, y), (380, y), color=MAROON, width=0.7)
        for x in (30, 130, 270, 380):
            p.draw_line((x, 40), (x, 136), color=MAROON, width=0.7)


def date_stamp(p, box, shapes=True, words=True):
    x0, y0, x1, y1 = box
    h = (y1 - y0) / 3
    if shapes:
        p.draw_rect(pymupdf.Rect(box), color=MAROON, width=1.6)
        for k in (1, 2):
            p.draw_line((x0, y0 + k * h), (x1, y0 + k * h), color=MAROON, width=1.2)
    if words:
        for k, t in enumerate(("RECEIVED", "2026-12-29", "OFFICE 7")):
            p.insert_text((x0 + 6, y0 + (k + 0.72) * h), t, fontsize=h * 0.55, color=MAROON)


def round_seal(p, box, colour=MAROON):
    r = pymupdf.Rect(box)
    p.draw_oval(r, color=colour, width=2)
    p.draw_oval(r + (4, 4, -4, -4), color=colour, width=0.8)
    p.insert_text((r.x0 + r.width * 0.28, r.y0 + r.height * 0.6), "PAID", fontsize=r.width * 0.18, color=colour)


def thick_form(p, box):
    art = pymupdf.open()
    q = art.new_page(width=90, height=54)
    q.draw_rect(pymupdf.Rect(3, 3, 87, 51), color=RED1, width=3)
    q.draw_circle((45, 27), 14, color=RED1, width=2)
    q.insert_text((22, 33), "OK 7", fontsize=16, color=RED1)
    p.show_pdf_page(pymupdf.Rect(box), art, 0)


RED1 = (0.9, 0.1, 0.1)
ON_TEXT, ON_PAPER = (170, 46, 260, 100), (285, 46, 375, 100)


def mu_user(box, grow=(0, 0, 0, 0)):
    x0, y0, x1, y1 = (a + b for a, b in zip(box, grow))
    return [x0, 160 - y1, x1, 160 - y0]


def drawn(tmp_path, page, name):
    d = pymupdf.open()
    page(d.new_page(width=400, height=160))
    d.save(tmp_path / name)
    return tmp_path / name


FRAMES = {"whole": (-5, -5, 5, 5), "edge": (8, -5, 5, -6)}


@pytest.mark.parametrize("frame", list(FRAMES))
@pytest.mark.parametrize("at", [ON_TEXT, ON_PAPER])
@pytest.mark.parametrize("stamp", [date_stamp, round_seal, thick_form])
@pytest.mark.parametrize("grid", [True, False])
def test_a_stamp_goes_whole_on_bare_paper_and_in_the_forms_own_ink(tmp_path, make, stamp, at, frame, grid):
    s = make(drawn(tmp_path, lambda p: (empty_form(p, grid=grid), stamp(p, at)), "stamped.pdf"))
    bare = make(drawn(tmp_path, lambda p: empty_form(p, grid=grid), "bare.pdf"))
    was = seen(s)
    lift_off(s, mu_user(at, FRAMES[frame]))
    assert np.abs(seen(s) - seen(bare)).max() < 12
    for e in s.history()["edits"]:
        s.set_enabled(e["id"], False)
    assert np.abs(seen(s) - was).max() < 3


@pytest.mark.parametrize("words", ["", "PAID"])
def test_a_stamp_on_a_page_without_other_text(tmp_path, make, words):
    def page(p):
        p.draw_oval(pymupdf.Rect(ON_PAPER), color=RED1, width=2)
        if words:
            p.insert_text((310, 78), words, fontsize=14, color=RED1)
    s = make(drawn(tmp_path, page, "alone.pdf"))
    lift_off(s, mu_user(ON_PAPER, FRAMES["edge"]))
    assert (seen(s) == 255).all()


@pytest.mark.parametrize("stamp", [date_stamp, round_seal, thick_form])
def test_a_corner_of_a_stamp_on_bare_paper_is_not_cut_off(tmp_path, make, stamp):
    s = make(drawn(tmp_path, lambda p: (empty_form(p), stamp(p, ON_PAPER)), "stamped.pdf"))
    was = seen(s)
    with pytest.raises(ClipError) as e:
        lift_off(s, mu_user(ON_PAPER, (45, 27, 5, 5)))
    assert "frame all of it" in str(e.value) and (seen(s) == was).all() and not s.records


def test_a_stamp_whose_words_are_drawn_with_the_pages_text(tmp_path, make):
    """Some programs draw all the lines of a page first and then all its text."""
    def page(p, on=True):
        empty_form(p, text=False)
        if on:
            date_stamp(p, ON_TEXT, words=False)
        empty_form(p, grid=False)
        if on:
            date_stamp(p, ON_TEXT, shapes=False)
    s = make(drawn(tmp_path, page, "stamped.pdf"))
    lift_off(s, mu_user(ON_TEXT, FRAMES["whole"]))
    assert np.abs(seen(s) - seen(make(drawn(tmp_path, lambda p: page(p, False), "bare.pdf")))).max() < 12


def test_a_watermark_word_framed_tightly(tmp_path, make):
    """A letter's box is taller than what it shows: a frame around the ink holds the word."""
    def page(p, on=True):
        empty_form(p)
        if on:
            p.insert_text((150, 100), "COPY", fontsize=40, color=(0.7, 0.7, 0.7))
    s = make(drawn(tmp_path, page, "marked.pdf"))
    lift_off(s, mu_user((149, 69, 152 + pymupdf.get_text_length("COPY", fontsize=40), 101)))
    assert np.abs(seen(s) - seen(make(drawn(tmp_path, lambda p: page(p, False), "bare.pdf")))).max() < 12


def test_words_of_the_forms_own_print_go_whole_or_stay(tmp_path, make):
    s = make(drawn(tmp_path, lambda p: empty_form(p, grid=False), "form.pdf"))
    lift_off(s, mu_user((36, 46, 56, 60)))  # most of "Item" in the first row
    text = s.doc[0].get_text()
    assert text.count("Item") == 2 and "0" in text and "TAX INVOICE" in text
