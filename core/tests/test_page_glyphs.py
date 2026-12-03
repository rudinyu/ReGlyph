"""A changed digit takes the page's own glyph when the line lacks it, in either
edit path; full-width forms OCR returns (￥) do not shut out Latin fonts."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest

from reglyph_core.render.raster_edit import LineGeometry, _donor_alpha, apply, donor_glyphs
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
