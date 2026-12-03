"""A changed digit takes the page's own glyph when the line lacks it, in either
edit path; full-width forms OCR returns (￥) do not shut out Latin fonts."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest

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
