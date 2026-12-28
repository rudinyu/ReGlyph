"""A changed digit takes the page's own glyph when the line lacks it, in either
edit path; full-width forms OCR returns (￥) do not shut out Latin fonts."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest

from reglyph_core.render.raster_edit import (Ink, LineGeometry, _donor_alpha, _drop_beside_digit, _ink_gray, _same_print,
                                             apply, donor_glyphs, line_print)
from reglyph_core.render.text_renderer import FaceRef, RenderParams, composite, render

from .test_raster_phase6 import SANS, ok, write_png
from .test_rpc import Client

TIMES = Path("/System/Library/Fonts/Supplemental/Times New Roman.ttf")
pytestmark = pytest.mark.skipif(not TIMES.exists(), reason="Times New Roman not installed")
CELLS = ["1415.09", "24584.90", "8372.16", "306.45", "¥ 1415.09"]


def _page(cells) -> np.ndarray:
    img = np.full((480, 1100, 3), (246, 247, 248), np.uint8)
    p = RenderParams(FaceRef(str(TIMES)), 40, color=(30, 30, 30))
    for i, t in enumerate(cells):
        img = composite(img, render(t, p), p, (80.3 + (i % 2) * 500, 90.5 + (i // 2) * 140))
    return cv2.GaussianBlur(img, (0, 0), 0.6)


@pytest.mark.parametrize("edited_first", [False, True])
def test_a_digit_comes_from_the_page_when_only_the_line_was_read(tmp_path, edited_first):
    # the app reads just the clicked line (ocr.at); the rest of the page is
    # read when a digit has to be borrowed, from the file as opened
    png = write_png(tmp_path / "cells.png", _page(CELLS))
    d = tmp_path / "fonts"
    d.mkdir()
    for f in (TIMES, SANS):
        (d / f.name).symlink_to(f)
    c = Client(tmp_path / "cache" / "tiles", {"REGLYPH_FONT_DIRS": str(d)})
    try:
        c.wait(lambda m: m.get("method") == "core.ready")
        c.call("fonts.rebuild", timeout=120)
        info = ok(c.call("session.open", path=str(png)))
        doc = info["doc_id"]

        def click(x, y):  # image pixels; the page is 72/dpi of them
            k = info["pages"][0]["w"] / 1100
            r = ok(c.call("ocr.at", doc_id=doc, page=0, x=x * k, y=y * k, timeout=180))
            assert r["line"], (r, info["pages"])
            return r["line"]

        if edited_first:  # digits the line has already: nothing to borrow yet
            ln = click(650, 77)
            ok(c.call("raster.commit", doc_id=doc, page=0, line=ln, text=ln["text"].replace("84", "48"), timeout=300))
        ln = click(150, 217)
        assert "8372" in ln["text"]
        pv = ok(c.call("raster.preview", doc_id=doc, page=0, line=ln, text=ln["text"].replace("16", "10"),
                       timeout=300))
        assert pv["status"] == "ok" and pv["banked"] >= 1
    finally:
        c.close()


def test_a_digit_the_line_lacks_comes_from_the_page(tmp_path):
    png = write_png(tmp_path / "cells.png", _page(CELLS))
    ideal = _page([c.replace("8372.16", "8372.10") for c in CELLS])
    d = tmp_path / "fonts"
    d.mkdir()
    for f in (TIMES, SANS):
        (d / f.name).symlink_to(f)
    c = Client(tmp_path / "cache" / "tiles", {"REGLYPH_FONT_DIRS": str(d)})
    try:
        c.wait(lambda m: m.get("method") == "core.ready")
        c.call("fonts.rebuild", timeout=120)
        doc = ok(c.call("session.open", path=str(png)))["doc_id"]
        ln = next(l for l in ok(c.call("ocr.page", doc_id=doc, page=0, timeout=180))["lines"] if "8372" in l["text"])
        text = ln["text"].replace("16", "10")
        pv = ok(c.call("raster.preview", doc_id=doc, page=0, line=ln, text=text, timeout=300))
        assert pv["status"] == "ok" and pv["banked"] >= 1  # the 0 of another cell
        ok(c.call("raster.commit", doc_id=doc, page=0, line=ln, text=text, timeout=300))
        out = tmp_path / "out.png"
        ok(c.call("session.save_as", doc_id=doc, path=str(out), timeout=300))
    finally:
        c.close()
    g = lambda im: cv2.cvtColor(im[190:250, 60:330], cv2.COLOR_BGR2GRAY).astype(np.float32)  # noqa: E731
    edited, original = cv2.imread(str(out)), cv2.imread(str(png))
    assert np.abs(g(edited) - g(ideal)).mean() < 0.4 * np.abs(g(original) - g(ideal)).mean()


def test_fullwidth_forms_render_with_the_halfwidth_glyph():
    p = RenderParams(FaceRef(str(TIMES)), 40)
    a, b = render("￥1415.09", p), render("¥1415.09", p)
    assert a.coverage.shape == b.coverage.shape and np.allclose(a.coverage, b.coverage)
    assert a.char_x == b.char_x


def test_fullwidth_forms_do_not_shut_out_latin_fonts(tmp_path):
    from reglyph_core.fonts.index import FontIndex
    from reglyph_core.fonts.match import CharBox, match

    d = tmp_path / "fonts"
    d.mkdir()
    for f in (TIMES, SANS):
        (d / f.name).symlink_to(f)
    idx = FontIndex(tmp_path / "f.sqlite", [d])
    idx.rebuild()
    p = RenderParams(FaceRef(str(TIMES)), 40, color=(30, 30, 30))
    r = render("¥1415.09", p)
    img = composite(np.full((90, 40 + int(r.advance) + 40, 3), 245, np.uint8), r, p, (40.3, 62.5))
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    text = "￥1415.09"  # as OCR returns it
    chars = [CharBox(ch, (40.3 + r.char_x[i], 18, 40.3 + (r.char_x[i + 1] if i + 1 < len(text) else r.advance), 70))
             for i, ch in enumerate(text)]
    res = match(idx, gray, chars, "zh-Hans", snap_boxes=True)
    assert res.candidates[0].face.postscript_name == "TimesNewRomanPSMT"


def test_a_character_the_line_has_is_reused_even_when_read_uncertainly():
    """The line has a 1 (read at 70%) and the fitted font is a substitute:
    the new 1 is the line's own glyph, not the substitute's."""
    from reglyph_core.render.raster_edit import LineGeometry, apply

    old, new = "3100", "3110"

    def page(t):
        img = np.full((160, 500, 3), (244, 245, 246), np.uint8)
        p = RenderParams(FaceRef(str(TIMES)), 30, color=(40, 40, 40))
        return cv2.GaussianBlur(composite(img, render(t, p), p, (60.3, 110.5)), (0, 0), 0.8)

    img, ideal = page(old), page(new)
    r = render(old, RenderParams(FaceRef(str(TIMES)), 30))
    chars = tuple((ch, (60.3 + r.char_x[i], 80, 60.3 + (r.char_x[i + 1] if i + 1 < len(old) else r.advance), 118),
                   0.7 if ch == "1" else 0.98) for i, ch in enumerate(old))
    quad = ((60.3, 80), (60.3 + r.advance, 80), (60.3 + r.advance, 118), (60.3, 118))
    substitute = RenderParams(FaceRef(str(SANS)), 30, color=(40, 40, 40), blur_sigma=0.8)
    o, out = apply(img, LineGeometry(quad, chars), old, new, substitute, (60.3, 110.5), "align_left", span=True)
    assert o.status == "ok" and o.banked >= 1
    g = lambda im: cv2.cvtColor(im[70:125, 50:200], cv2.COLOR_BGR2GRAY).astype(np.float32)  # noqa: E731
    assert np.abs(g(out) - g(ideal)).mean() < 0.7 * np.abs(g(img) - g(ideal)).mean()


def test_a_borrowed_glyph_leaves_the_neighbours_ink_behind():
    # close-set digits and OCR boxes drifted right: the window out to the
    # neighbours' centres takes half of the 0 before the 3, 3 px away (less
    # than the gap that splits a dot-matrix run)
    img = np.full((90, 200, 3), 220, np.uint8)
    cv2.ellipse(img, (40, 45), (12, 19), 0, 0, 360, (60, 60, 60), 4)  # "0": columns 26..54
    cv2.rectangle(img, (58, 26), (80, 64), (60, 60, 60), -1)  # the glyph: columns 58..80
    cv2.rectangle(img, (84, 26), (104, 64), (60, 60, 60), -1)  # next: columns 84..104
    chars = [(c, (x - 6 + 5, 22.0, x + 6 + 5, 68.0), 0.99) for c, x in (("0", 40), ("3", 69), ("1", 94))]
    quad = ((20, 22), (116, 22), (116, 68), (20, 68))
    d = donor_glyphs(img, [(quad, chars)], {"3"})["3"]
    _a, left, _t, right, _b = _donor_alpha(d, d["ink_h"])
    assert abs((right - left) - 23) <= 2


def test_a_digit_copied_along_a_level_line_stays_crisp_and_level():
    # a clean screenshot number: the fit's half-degree of noise must not round
    # the copied 1 down a pixel, and no grain is added to copied pixels
    p = RenderParams(FaceRef(str(TIMES)), 24, color=(40, 40, 40))
    old, new = "109,800", "109,810"
    r = render(old, p)
    img = composite(np.full((70, 150, 3), 255, np.uint8), r, p, (30.0, 44.0))
    xs = [30.0 + x for x in r.char_x] + [30.0 + r.advance]
    geo = LineGeometry(((30, 24), (xs[-1], 22.5), (xs[-1], 48.5), (30, 50)),
                       tuple((c, (xs[i], 24.0, xs[i + 1], 50.0), 0.99) for i, c in enumerate(old)))
    res, out = apply(img, geo, old, new, p.with_(rotation_deg=-0.5), (30.0, 44.0), "align_left", span=True)
    assert res.status == "ok" and res.banked == 1

    def glyph(im, i):
        g = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)[20:56, int(xs[i]) - 1:int(xs[i + 1]) + 1]
        rows, cols = np.nonzero((g < 200).any(axis=1))[0], np.nonzero((g < 200).any(axis=0))[0]
        return rows[0], g[rows[0]:rows[-1] + 1, cols[0]:cols[-1] + 1].astype(np.float32)

    (top_src, src), (top_new, got) = glyph(img, 0), glyph(out, 5)
    assert top_new == top_src and got.shape == src.shape
    assert np.abs(got - src).mean() < 8


@pytest.mark.parametrize("old,new", [("1415.09", "1415.99"), ("1415.09", "1415.00")])
def test_a_digit_is_copied_whole_when_ocr_boxes_sit_half_a_character_off(old, new):
    # small serif print on a screenshot: boxes drifted right by half a digit
    # cut the 0 in two and left a stroke of the old one beside the point
    p = RenderParams(FaceRef(str(TIMES)), 24, color=(40, 40, 40))

    def page(text):
        return composite(np.full((70, 160, 3), 255, np.uint8), render(text, p), p, (30.0, 44.0))

    img, r = page(old), render(old, p)
    xs = [30.0 + x for x in r.char_x] + [30.0 + r.advance]
    geo = LineGeometry(((30, 24), (xs[-1] + 5, 24), (xs[-1] + 5, 50), (30, 50)),
                       tuple((c, (xs[i] + 5, 24.0, xs[i + 1] + 5, 50.0), 0.99) for i, c in enumerate(old)))
    # a substitute font at another size, as the fit gave
    res, out = apply(img, geo, old, new, p.with_(size_px=29), (30.0, 44.0), "align_left", span=True)
    assert res.status == "ok" and res.banked >= 1
    g = lambda im: cv2.cvtColor(im, cv2.COLOR_BGR2GRAY).astype(np.float32)  # noqa: E731
    changed = slice(int(xs[5]) - 2, int(xs[-1]) + 3)
    assert np.abs(g(out) - g(page(new)))[:, changed].mean() < 0.4 * np.abs(g(img) - g(page(new)))[:, changed].mean()
    assert np.abs(g(out) - g(img))[:, : int(xs[5]) - 1].max() < 8  # the rest is untouched


def test_new_digits_are_the_lines_own_even_when_the_font_fits():
    # a close font passes the fit check and still draws another 1, and moves the
    # characters after it by its own widths: a number takes the line's own 1
    p = RenderParams(FaceRef(str(TIMES)), 30, color=(30, 30, 30))
    old, new = "109,800", "119,811"
    r = render(old, p)
    img = composite(np.full((90, 190, 3), 255, np.uint8), r, p, (30.0, 56.0))
    xs = [30.0 + x for x in r.char_x] + [30.0 + r.advance]
    cv2.rectangle(img, (int(xs[0]) + 3, 45), (int(xs[0]) + 4, 46), (30, 30, 30), -1)  # a nick only this 1 has
    geo = LineGeometry(((30, 32), (xs[-1], 32), (xs[-1], 63), (30, 63)),
                       tuple((c, (xs[i], 32.0, xs[i + 1], 63.0), 0.99) for i, c in enumerate(old)))
    res, out = apply(img, geo, old, new, p, (30.0, 56.0), "align_left", span=True)
    assert res.status == "ok" and res.banked == 3
    dark = lambda im, i: (im[45:47, int(xs[i]):int(xs[i + 1]), 0] < 128).sum()  # noqa: E731
    assert all(dark(out, i) >= dark(img, 0) - 1 > 0 for i in (1, 5, 6))
    for i in (2, 3, 4):  # 9 , 8 stay exactly as they were
        cols = slice(int(xs[i]) + 1, int(xs[i + 1]) - 1)
        assert np.abs(out[:, cols].astype(int) - img[:, cols].astype(int)).max() <= 2


@pytest.mark.parametrize("stray_y", [2, -1])  # a speck above the digit; ink cut off by the window
def test_a_donor_digit_leaves_stray_ink_above_it_behind(stray_y):
    img = np.full((60, 80, 3), 255, np.uint8)
    img[24:40, 30:34] = 20  # the digit: 16 pixels tall
    img[17 + stray_y:19 + stray_y, 30:33] = 90  # not part of it
    quad = [[26, 20], [40, 20], [40, 42], [26, 42]]
    got = donor_glyphs(img, [(quad, [("4", (28, 20, 38, 42), 0.99)])], {"4"})["4"]
    assert got["ink_h"] == 16


def test_a_much_smaller_donor_is_not_blown_up():
    """A digit from small print would turn to a blur at this size: the font draws it."""
    p = RenderParams(FaceRef(str(TIMES)), 40, color=(30, 30, 30))
    img = composite(np.full((140, 400, 3), 245, np.uint8), render("3%", p), p, (60.3, 90.5))
    r = render("3%", p)
    xs = [60.3 + x for x in (*r.char_x, r.advance)]
    chars = [(c, (xs[i], 55, xs[i + 1], 100), 0.99) for i, c in enumerate("3%")]
    geo = LineGeometry(((xs[0], 55), (xs[-1], 55), (xs[-1], 100), (xs[0], 100)), chars)
    small = np.full((60, 80, 3), 255, np.uint8)
    small[24:34, 30:33] = 20  # a 10-pixel digit
    donors = donor_glyphs(small, [([[26, 20], [38, 20], [38, 38], [26, 38]], [("4", (28, 20, 36, 38), 0.99)])], {"4"})
    out, got = apply(img, geo, "3%", "4%", p, (60.3, 90.5), "align_left", donors=donors)
    _, plain = apply(img, geo, "3%", "4%", p, (60.3, 90.5), "align_left")
    assert out.status == "ok" and np.array_equal(got, plain)


@pytest.mark.parametrize("face", [TIMES, SANS])  # the fitted font itself, and a substitute
def test_a_borrowed_glyph_of_the_wrong_height_is_not_drawn(face):
    """Whatever the donor holds, the new digit comes out as tall as the old one."""
    import base64

    true = RenderParams(FaceRef(str(TIMES)), 40, color=(30, 30, 30))
    img = composite(np.full((140, 400, 3), 245, np.uint8), render("3%", true), true, (60.3, 90.5))
    r = render("3%", true)
    xs = [60.3 + x for x in (*r.char_x, r.advance)]
    chars = [(c, (xs[i], 55, xs[i + 1], 100), 0.99) for i, c in enumerate("3%")]
    geo = LineGeometry(((xs[0], 55), (xs[-1], 55), (xs[-1], 100), (xs[0], 100)), chars)
    bad = np.zeros((31, 16), np.uint8)
    bad[1:3, 4:9] = 200  # a speck ...
    bad[18:30, 3:13] = 255  # ... over a glyph less than half the height claimed
    donors = {"4": {"png": base64.b64encode(cv2.imencode(".png", bad)[1].tobytes()).decode(),
                    "line_h": 45.0, "ink_h": 29}}
    fitted = true.with_(face=FaceRef(str(face)))
    out, got = apply(img, geo, "3%", "4%", fitted, (60.3, 90.5), "align_left", donors=donors)
    assert out.status == "ok"

    def height(im):  # the tallest unbroken stretch of inked rows: a speck apart does not count
        on = (cv2.cvtColor(im[40:110, int(xs[0]):int(xs[1]) - 1], cv2.COLOR_BGR2GRAY) < 140).any(axis=1)
        best = run = 0
        for v in on:
            run = run + 1 if v else 0
            best = max(best, run)
        return best

    assert abs(height(got) - height(img)) <= 0.15 * height(img)


def test_a_digit_copied_from_over_a_colored_stamp_leaves_the_color_behind():
    p = RenderParams(FaceRef(str(TIMES)), 40, color=(0, 0, 0))
    r = render("6345", p)
    clean = composite(np.full((140, 400, 3), 255, np.uint8), r, p, (60.3, 90.5))
    xs = [60.3 + x for x in (*r.char_x, r.advance)]
    stamp = np.full_like(clean, 255)
    cv2.line(stamp, (int(xs[0]) + 3, 40), (int(xs[0]) + 12, 100), (178, 178, 255), 9)  # pink, under the 6
    img = np.minimum(clean, stamp)
    chars = [(c, (xs[i], 55, xs[i + 1], 100), 0.99) for i, c in enumerate("6345")]
    geo = LineGeometry(((xs[0], 55), (xs[-1], 55), (xs[-1], 100), (xs[0], 100)), chars)
    out, got = apply(img, geo, "6345", "6346", p, (60.3, 90.5), "align_left", span=True, ignore_stamp=True)
    assert out.status == "ok" and out.banked >= 1
    cell = cv2.cvtColor(got[55:100, int(xs[3]) + 1:int(xs[4]) + 4], cv2.COLOR_BGR2GRAY)
    ideal = composite(np.full((140, 400, 3), 255, np.uint8), render("6346", p), p, (60.3, 90.5))
    paper = cv2.dilate((cv2.cvtColor(ideal, cv2.COLOR_BGR2GRAY) < 250).astype(np.uint8), np.ones((5, 5), np.uint8))
    around = cell[paper[55:100, int(xs[3]) + 1:int(xs[4]) + 4] == 0]
    assert around.min() > 240  # no gray patch where the new digit stands on clean paper


@pytest.mark.parametrize("art", ["line_above", "pink_beside", "pink_behind"])
def test_colored_art_around_text_is_not_taken_for_a_stamp(art):
    """A coloured rule or a pale watermark near the digits must not block the edit."""
    p = RenderParams(FaceRef(str(TIMES)), 40, color=(0, 0, 0))
    r = render("6345", p)
    img = composite(np.full((140, 400, 3), 255, np.uint8), r, p, (60.3, 90.5))
    xs = [60.3 + x for x in (*r.char_x, r.advance)]
    over = np.full_like(img, 255)
    if art == "line_above":
        cv2.line(over, (0, 51), (399, 51), (40, 40, 220), 3)
    elif art == "pink_beside":
        cv2.line(over, (int(xs[4]) + 4, 30), (int(xs[4]) + 4, 120), (170, 170, 255), 4)
    else:
        cv2.line(over, (int(xs[2]), 40), (int(xs[3]), 100), (178, 178, 255), 7)
    img = np.minimum(img, over)
    chars = [(c, (xs[i], 55, xs[i + 1], 100), 0.99) for i, c in enumerate("6345")]
    geo = LineGeometry(((xs[0], 55), (xs[-1], 55), (xs[-1], 100), (xs[0], 100)), chars)
    out, _ = apply(img, geo, "6345", "6346", p, (60.3, 90.5), "align_left", span=True)
    assert out.status != "stamp", out.detail


@pytest.mark.parametrize("angle", [20, 40])
def test_clicking_a_slanted_line_reads_all_of_it(tmp_path, angle):
    p = RenderParams(FaceRef(str(TIMES)), 56, color=(20, 20, 20))
    page = composite(np.full((900, 1100, 3), 255, np.uint8), render("QS-36309945", p), p, (380.3, 470.5))
    img = cv2.warpAffine(page, cv2.getRotationMatrix2D((550, 450), angle, 1), (1100, 900),
                         borderValue=(255, 255, 255))
    png = write_png(tmp_path / "slant.png", img)
    c = Client(tmp_path / "cache" / "tiles")
    try:
        c.wait(lambda m: m.get("method") == "core.ready")
        info = ok(c.call("session.open", path=str(png)))
        k = info["pages"][0]["w"] / 1100
        r = ok(c.call("ocr.at", doc_id=info["doc_id"], page=0, x=550 * k, y=450 * k, timeout=300))
        assert r["line"] and "36309945" in r["line"]["text"], r
    finally:
        c.close()


def test_print_that_is_a_sliver_of_the_crop_is_still_read_through_a_stamp():
    img = np.full((200, 600, 3), 255, np.uint8)
    img[:, 80:200] = (178, 178, 255)  # a pink stamp: a fifth of the crop
    img[90:110, 150:210] = 0  # black print: one percent of it
    gray = _ink_gray(img)
    assert gray[40, 120] == 255 and gray[100, 170] == 0
    img[90:110, 150:210] = (200, 60, 20)  # coloured print keeps its own levels
    assert _ink_gray(img)[100, 170] < 100


def test_a_font_drawn_digit_on_a_clean_image_gets_no_grain(tmp_path):
    p = RenderParams(FaceRef(str(TIMES)), 60, color=(0, 0, 0), blur_sigma=1.0)
    img = composite(np.full((140, 620, 3), 255, np.uint8), render("QS-3630945", p), p, (40.3, 95.5))
    crop = img[30:120, 30:420]
    ink = (cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) < 128).astype(np.uint8) * 255
    assert Ink(crop, ink, np.full(ink.shape, 255, np.uint8), 1).grain == 0.0
    noisy = np.clip(crop + np.random.default_rng(0).normal(0, 6, crop.shape[:2])[..., None], 0, 255).astype(np.uint8)
    assert Ink(noisy, ink, np.full(ink.shape, 255, np.uint8), 1).grain > 2.0


def test_a_preview_of_the_same_text_draws_nothing_and_does_not_fail(tmp_path):
    png = write_png(tmp_path / "cells.png", _page(CELLS))
    d = tmp_path / "fonts"
    d.mkdir()
    for f in (TIMES, SANS):
        (d / f.name).symlink_to(f)
    c = Client(tmp_path / "cache" / "tiles", {"REGLYPH_FONT_DIRS": str(d)})
    try:
        c.wait(lambda m: m.get("method") == "core.ready")
        c.call("fonts.rebuild", timeout=120)
        info = ok(c.call("session.open", path=str(png)))
        k = info["pages"][0]["w"] / 1100
        ln = ok(c.call("ocr.at", doc_id=info["doc_id"], page=0, x=150 * k, y=217 * k, timeout=180))["line"]
        pv = ok(c.call("raster.preview", doc_id=info["doc_id"], page=0, line=ln, text=ln["text"], timeout=300))
        assert pv["status"] == "ok" and pv["file"] is None
    finally:
        c.close()


def test_the_page_is_read_for_its_glyphs_only_when_asked(tmp_path):
    # a slow computer waited a minute for the page before the preview could be applied:
    # "auto" draws what the line lacks with the font at once and says the page could help
    png = write_png(tmp_path / "cells.png", _page(CELLS))
    d = tmp_path / "fonts"
    d.mkdir()
    for f in (TIMES, SANS):
        (d / f.name).symlink_to(f)
    c = Client(tmp_path / "cache" / "tiles", {"REGLYPH_FONT_DIRS": str(d)})
    try:
        c.wait(lambda m: m.get("method") == "core.ready")
        c.call("fonts.rebuild", timeout=120)
        info = ok(c.call("session.open", path=str(png)))
        doc, k = info["doc_id"], info["pages"][0]["w"] / 1100
        ln = ok(c.call("ocr.at", doc_id=doc, page=0, x=150 * k, y=217 * k, timeout=180))["line"]
        args = dict(doc_id=doc, page=0, line=ln, text=ln["text"].replace("16", "10"), timeout=300)
        auto = ok(c.call("raster.preview", page_glyphs="auto", **args))
        assert auto["status"] == "ok" and auto["page_glyphs"] == "available" and auto["banked"] == 0
        read = ok(c.call("raster.preview", page_glyphs="read", **args))
        assert read["page_glyphs"] == "used" and read["banked"] >= 1
        again = ok(c.call("raster.preview", page_glyphs="auto", **args))  # the page is read now
        assert again["page_glyphs"] == "used"
        off = ok(c.call("raster.preview", page_glyphs="off", **args))  # a commit after the first preview
        assert off["page_glyphs"] == "none" and off["banked"] == 0
    finally:
        c.close()


TIMES_BOLD = TIMES.with_name("Times New Roman Bold.ttf")


def _line(img, text, face, size, y, color=(30, 30, 30)):
    """``text`` printed at baseline ``y``: the page and the line as OCR gives it (quad, chars)."""
    p = RenderParams(FaceRef(str(face)), size, color=color)
    r = render(text, p)
    img = composite(img, r, p, (60.3, y))
    xs = [60.3 + x for x in (*r.char_x, r.advance)]
    top, bottom = y - 0.85 * size, y + 0.25 * size
    chars = [(c, (xs[i], top, xs[i + 1], bottom), 0.99) for i, c in enumerate(text)]
    return img, ([[xs[0], top], [xs[-1], top], [xs[-1], bottom], [xs[0], bottom]], chars)


@pytest.mark.parametrize("own", [24, 40])
@pytest.mark.parametrize("face,ratio,lends", [(TIMES, 1, True), (TIMES_BOLD, 1, False),
                                              (TIMES, 0.7, False), (TIMES, 1.5, False)])
def test_only_a_line_printed_alike_lends_its_glyphs(own, face, ratio, lends):
    """A heading's bold digit, or a footnote's small one, would stand out among
    the line's own: the font draws it instead."""
    if not face.exists():
        pytest.skip(f"{face.name} not installed")
    img = np.full((260, 700, 3), 245, np.uint8)
    img, target = _line(img, "8372.16", TIMES, own, 80.5)
    img, other = _line(img, "Paid 2468 49", face, own * ratio, 190.5)
    img = cv2.GaussianBlur(img, (0, 0), 0.6)
    like = line_print(img, *target)
    assert like is not None and "digit" in like["kinds"]
    got = donor_glyphs(img, [other], {"4", "9"}, like=like)
    assert (set(got) == {"4", "9"}) if lends else not got
    assert set(donor_glyphs(img, [other], {"4", "9"})) == {"4", "9"}  # without ``like``: any line lends


@pytest.mark.parametrize("own,other,lends", [
    ((30, 30, 30), (60, 70, 190), False), ((60, 70, 190), (70, 75, 175), True),  # a blue stamp below black print
    ((60, 70, 190), (190, 50, 50), False), ((30, 30, 30), (80, 78, 76), True)])  # (paler black is black)
def test_a_line_in_another_ink_lends_nothing(own, other, lends):
    """The phone number of a company's stamp has the size and weight of the form's print,
    but another face and uneven ink: its digit stood out pale in the date."""
    img = np.full((260, 700, 3), 245, np.uint8)
    img, target = _line(img, "8372.16", TIMES, 40, 80.5, own)
    img, donor = _line(img, "Paid 2468 49", TIMES, 40, 190.5, other)
    img = cv2.GaussianBlur(img, (0, 0), 0.6)
    got = donor_glyphs(img, [donor], {"4", "9"}, like=line_print(img, *target))
    assert set(got) == ({"4", "9"} if lends else set())


@pytest.mark.parametrize("off", [4, 6, 8])
def test_a_digit_beside_a_bracket_is_lent_without_it(off):
    """"TEL:)(02)2734": the reading begins at the 0, with boxes half a character to the right,
    and the bracket is nearer to the 2 than the dots of a print head are to each other."""
    img = np.full((160, 700, 3), 245, np.uint8)
    p = RenderParams(FaceRef(str(TIMES)), 40, color=(30, 30, 30))
    x, at = 60, {}
    for i, c in enumerate(")(02)2734"):  # each two pixels after the one before
        cover = render(c, p).coverage > 0.5
        ys, xs = np.nonzero(cover)
        glyph = cover[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
        h, w = glyph.shape
        foot = 98 if c in "()" else 90
        img[foot - h:foot, x:x + w][glyph] = 30
        at[i] = (x, x + w, h)
        x += w + 2
    mid = lambda i: (at[i][0] + at[i][1]) / 2 + off  # noqa: E731
    chars = [(c, (mid(i) - 3, 58, mid(i) + 3, 100), 0.99) for i, c in enumerate(")(02)2734") if i > 1]
    quad = [[chars[0][1][0], 58], [chars[-1][1][2], 58], [chars[-1][1][2], 100], [chars[0][1][0], 100]]
    got = donor_glyphs(img, [(quad, chars)], {"2"})["2"]
    _a, left, _t, right, _b = _donor_alpha(got, got["ink_h"])
    assert abs((right - left) - (at[3][1] - at[3][0])) <= 1 and abs(got["ink_h"] - at[3][2]) <= 1


@pytest.mark.parametrize("width", [20, 30])
def test_a_digit_broken_in_two_is_left_whole(width):
    """A worn 0 falls into a left and a right half: neither is something beside it."""
    alpha = np.zeros((50, width + 10), np.float32)
    cv2.ellipse(alpha, (5 + width // 2, 25), (width // 2 - 1, 18), 0, 0, 360, 1.0, 3)
    alpha[:, 5 + width // 2 - 1:5 + width // 2 + 2] = 0
    before = alpha.copy()
    _drop_beside_digit(alpha, "0")
    assert np.array_equal(alpha, before)


@pytest.mark.parametrize("cut", [0.25, 0.35, 0.65])
@pytest.mark.parametrize("width", [20, 30])
def test_a_0_broken_off_its_middle_keeps_both_sides(width, cut):
    """The larger side alone would be a C."""
    alpha = np.zeros((50, width + 10), np.float32)
    cv2.ellipse(alpha, (5 + width // 2, 25), (width // 2 - 1, 18), 0, 0, 360, 1.0, 3)
    x = 5 + int(width * cut)
    alpha[:, x:x + 2] = 0
    before = alpha.copy()
    _drop_beside_digit(alpha, "0")
    assert np.array_equal(alpha, before)


def _set_line(face, size: int, text: str, broken: tuple | None = None):
    """A printed line, its quad and characters. ``broken``: (index, where across it, columns
    lost, how many columns the break leans over a row)."""
    p = RenderParams(FaceRef(str(face)), size, color=(30, 30, 30))
    ink, chars, x = np.zeros((size * 2 + 20, size * len(text) + 80), np.float32), [], 20
    for i, c in enumerate(text):
        cover = render(c, p).coverage
        xs = np.nonzero((cover > 0.05).any(axis=0))[0]
        cell = cover[:, xs[0]:xs[-1] + 1].copy()
        h, w = cell.shape
        if broken and broken[0] == i:
            rows = np.nonzero((cell > 0.3).any(axis=1))[0]
            at = w * broken[1] + (np.arange(h)[:, None] - rows.mean()) * broken[3]
            cell[(np.arange(w) >= at) & (np.arange(w) < at + broken[2])] = 0
        ink[10:10 + h, x:x + w] = cell
        chars.append([c, x, x + w])
        x += w + max(1, round(0.07 * size))
    rows = np.nonzero((ink > 0.3).any(axis=1))[0]
    top, bottom = float(rows[0] - 2), float(rows[-1] + 3)
    img = np.repeat((245 - 215 * ink).astype(np.uint8)[..., None], 3, 2)
    quad = [[18, top], [x, top], [x, bottom], [18, bottom]]
    return img, quad, [(c, (float(a), top, float(b), bottom), 0.99) for c, a, b in chars]


@pytest.mark.parametrize("face", [TIMES, TIMES_BOLD])
@pytest.mark.parametrize("size", [28, 40, 64])
@pytest.mark.parametrize("digit", "0689")
@pytest.mark.parametrize("text", ["23{}45", "2345({}2)", "2341{}1"])
def test_a_broken_digit_is_lent_whole(face, size, digit, text):
    """Wherever it is broken: a 9 through its tail, an 8 or a 0 through the side of its ring."""
    if not face.exists():
        pytest.skip(f"{face.name} not installed")
    text = text.format(digit)
    i = text.index(digit)

    def width(broken=None):
        img, quad, chars = _set_line(face, size, text, broken)
        x0, _y0, x1, _y1 = donor_glyphs(img, [(quad, chars)], {digit}, ink_box=True)[digit]["ink_box"]
        return x1 - x0

    whole = width()
    for where in (0.2, 0.3, 0.4, 0.5, 0.6, 0.7):
        for lean in (0, 0.12):
            assert whole - width((i, where, 1, lean)) <= 1, (where, lean)


@pytest.mark.parametrize("cut", [0.3, 0.35, 0.6])
def test_a_0_broken_across_its_bend_is_left_whole_without_other_digits(cut):
    """The ends of the break are a few rows apart there."""
    if not TIMES.exists():
        pytest.skip("Times New Roman not installed")
    cover = render("0", RenderParams(FaceRef(str(TIMES)), 40, color=(30, 30, 30))).coverage
    xs = np.nonzero((cover > 0.3).any(axis=0))[0]
    alpha = np.pad(cover[:, xs[0]:xs[-1] + 1], 5).astype(np.float32)
    x = 5 + int(len(xs) * cut)
    alpha[:, x:x + 2] = 0
    before = alpha.copy()
    _drop_beside_digit(alpha, "0")
    assert np.array_equal(alpha, before)


@pytest.mark.parametrize("face", [TIMES, TIMES_BOLD])
@pytest.mark.parametrize("digit", "0689")
@pytest.mark.parametrize("side", "()[]/|1.,-:")
def test_what_is_set_close_beside_a_digit_is_not_lent_with_it(face, digit, side):
    if not face.exists():
        pytest.skip(f"{face.name} not installed")
    for text in (f"2345{digit}{side}72", f"2345{side}{digit}72"):
        img, quad, chars = _set_line(face, 40, text)
        _c, (a, _t, b, _b), _conf = chars[text.index(digit)]
        x0, _y0, x1, _y1 = donor_glyphs(img, [(quad, chars)], {digit}, ink_box=True)[digit]["ink_box"]
        assert x0 >= a - 1 and x1 <= b + 1, text


@pytest.mark.parametrize("digit", "0689")
@pytest.mark.parametrize("other,left", [("(", True), (")", False), ("]", False), ("1", True), ("3", False)])
@pytest.mark.parametrize("face", [TIMES, TIMES_BOLD])
def test_what_stands_beside_a_whole_0_goes(face, other, left, digit):
    if not face.exists():
        pytest.skip(f"{face.name} not installed")
    p = RenderParams(FaceRef(str(face)), 40, color=(30, 30, 30))

    def ink(c):
        cover = render(c, p).coverage
        xs = np.nonzero((cover > 0.3).any(axis=0))[0]
        return cover[:, xs[0]:xs[-1] + 1]

    own, side = ink(digit), ink(other)
    alpha = np.zeros((max(len(own), len(side)) + 4, own.shape[1] + side.shape[1] + 10), np.float32)
    x = 4 + (side.shape[1] + 2 if left else 0)
    x_side = 4 if left else 4 + own.shape[1] + 2
    alpha[2:2 + len(own), x:x + own.shape[1]] = own
    alpha[2:2 + len(side), x_side:x_side + side.shape[1]] = side
    _drop_beside_digit(alpha, digit)
    assert not (alpha[:, x_side:x_side + side.shape[1]] > 0.3).any()
    assert np.array_equal(alpha[2:2 + len(own), x:x + own.shape[1]] > 0.3, own > 0.3)


@pytest.mark.parametrize("ink,lends", [((190, 50, 50), False), ((30, 30, 30), True)])
def test_a_line_not_read_surely_takes_from_its_own_ink_only(ink, lends):
    img = np.full((260, 700, 3), 245, np.uint8)
    img, (quad, chars) = _line(img, "8372.16", TIMES, 40, 80.5)
    img, donor = _line(img, "Paid 2468 49", TIMES, 40, 190.5, ink)
    chars = [(c, b, 0.4) for c, b, _ in chars]
    assert line_print(img, quad, chars) is None
    like = line_print(img, quad, chars, unsure=True)
    assert like is not None and not like["kinds"]
    assert set(donor_glyphs(img, [donor], {"4", "9"}, like=like)) == ({"4", "9"} if lends else set())


@pytest.mark.parametrize("face", [TIMES_BOLD, SANS.with_name("SourceHanSansTC-Bold.otf")])
def test_a_line_of_solid_characters_is_black_print_too(face):
    """The box of a bold 1 or a dash holds hardly any paper to measure the ink against."""
    if not face.exists():
        pytest.skip(f"{face.name} not installed")
    img = np.full((260, 700, 3), 245, np.uint8)
    img, target = _line(img, "11-11", face, 40, 80.5, (52, 40, 30))
    img, donor = _line(img, "1468 49", face, 40, 190.5)
    img = cv2.GaussianBlur(img, (0, 0), 0.6)
    assert line_print(img, *target)["contrast"] > 150
    assert set(donor_glyphs(img, [donor], {"4", "9"}, like=line_print(img, *target))) == {"4", "9"}


@pytest.mark.parametrize("words,lent", [("office of 1987", False), ("in office 1987", True)])
def test_a_letter_of_a_ligature_is_not_lent(words, lent):
    """Fonts draw ffi as one glyph: its i cut out alone keeps the bar of the f, and
    "main" would read as "mafn"."""
    img = np.full((160, 700, 3), 245, np.uint8)
    img, line = _line(img, words, TIMES, 40, 90.5)
    assert ("i" in donor_glyphs(img, [line], {"i", "9"})) == lent


def test_a_line_without_digits_takes_digits_of_its_size_and_weight():
    """No digit on the line to compare with: its height and strokes decide."""
    img = np.full((360, 700, 3), 245, np.uint8)
    img, target = _line(img, "Paid now", TIMES, 40, 80.5)
    img, alike = _line(img, "Ref 4", TIMES, 40, 190.5)
    img, bold = _line(img, "Ref 9", TIMES_BOLD, 40, 300.5)
    img = cv2.GaussianBlur(img, (0, 0), 0.6)
    like = line_print(img, *target)
    assert like is not None and "digit" not in like["kinds"]
    assert set(donor_glyphs(img, [alike, bold], {"4", "9"}, like=like)) == {"4"}


HAN_LINE, HAN_OTHER = "出貨單號客戶營業", "日期四口二小工品項回田中山數量聯繫電話"


@pytest.mark.parametrize("size", [24, 40])
def test_low_and_dense_han_are_lent_between_lines_printed_alike(size):
    """口, 四 and 二 are lower than 號, and 聯 has thinner strokes: one character does
    not tell how its line is printed."""
    if not SANS.exists():
        pytest.skip("Source Han Sans not installed")
    bold = SANS.with_name("SourceHanSansTC-Bold.otf")
    img = np.full((260, 1000, 3), 245, np.uint8)
    img, target = _line(img, HAN_LINE, SANS, size, 80.5)
    img, other = _line(img, HAN_OTHER, SANS, size, 190.5)
    img = cv2.GaussianBlur(img, (0, 0), 0.6)
    wanted = set(HAN_OTHER)
    got = donor_glyphs(img, [other], wanted, like=line_print(img, *target))
    assert set(got) == set(donor_glyphs(img, [other], wanted)) and len(got) >= 18
    if bold.exists():
        img = np.full((260, 1000, 3), 245, np.uint8)
        img, target = _line(img, HAN_LINE, SANS, size, 80.5)
        img, other = _line(img, HAN_OTHER, bold, size, 190.5)
        assert not donor_glyphs(img, [other], wanted, like=line_print(img, *target))


def test_the_line_surely_printed_alike_lends_first():
    """Few Han do not tell a line's weight: such a line lends only what no surer one has."""
    a = {"line_h": 40.0, "stroke": 5.0, "kinds": {"han": (32.0, 5.0, 6)}}
    b = {"line_h": 40.0, "stroke": 6.4, "kinds": {"han": (32.0, 6.4, 2)}}
    assert _same_print(a, a, "號") == 0 and _same_print(a, b, "號") == 1
    assert _same_print(a, {**b, "kinds": {"han": (32.0, 6.4, 6)}}, "號") is None
    # a bold amount after a regular label: the digits decide for a digit
    c = {"line_h": 40.0, "stroke": 5.0, "kinds": {"han": (32.0, 5.0, 6), "digit": (28.0, 5.0, 4)}}
    d = {"line_h": 40.0, "stroke": 5.0, "kinds": {"han": (32.0, 5.0, 6), "digit": (28.0, 6.4, 4)}}
    assert _same_print(c, d, "7") is None and _same_print(c, d, "號") == 0
