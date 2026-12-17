"""Small print in images: edited enlarged, and read back at its own pixels."""

from __future__ import annotations

import os
from pathlib import Path

import cv2
import numpy as np
import pytest

from reglyph_core.render import raster_edit
from reglyph_core.render.raster_edit import LineGeometry, apply
from reglyph_core.render.text_renderer import FaceRef, RenderParams, composite, render

SANS = Path(os.environ.get("REGLYPH_TEST_FONT_DIR", Path.home() / "Library" / "Fonts")) / "SourceHanSansTC-Regular.otf"
pytestmark = pytest.mark.skipif(not SANS.exists(), reason="test font missing")


def printed(text: str, size: int, blur: float = 0.4, noise: float = 0.0):
    p = RenderParams(FaceRef(str(SANS)), size, color=(25, 25, 25), blur_sigma=blur)
    at = (3.0 * size, 5.0 * size)
    r = render(text, p)
    img = np.full((size * 10, size * 16, 3), 250, np.uint8)
    if noise:
        img = np.clip(img + np.random.default_rng(1).normal(0, noise, img.shape), 0, 255).astype(np.uint8)
    img = composite(img, r, p, at)
    ends = [at[0] + x for x in (*r.char_x[:len(text)], r.advance)]
    top, bottom = at[1] - 0.85 * size, at[1] + 0.15 * size
    chars = tuple((c, (ends[i], top, ends[i + 1], bottom), 0.99) for i, c in enumerate(text))
    return img, LineGeometry(((ends[0], top), (ends[-1], top), (ends[-1], bottom), (ends[0], bottom)), chars), p, at


def error(got, want) -> float:
    a, b = (250 - cv2.cvtColor(v, cv2.COLOR_BGR2GRAY).astype(float) for v in (got, want))
    return min(np.abs(np.roll(a, dx, 1) - b).sum() for dx in (-1, 0, 1)) / b.sum()


def edit(size, new, fine, font_off=1.0, **kw):
    img, geo, p, at = printed("2,269.43", size, **kw)
    # a fit is never exact: a little off in size, as for a substitute font
    o, out = apply(img, geo, "2,269.43", new, p.with_(size_px=size * font_off), at, "align_left", True, span=True, fine=fine)
    return img, o, out


@pytest.mark.parametrize("size", [14, 16, 18, 22])
@pytest.mark.parametrize("new", ["30,000.00", "2,581.07", "999.10"])
def test_small_amounts_look_printed(size, new):
    _, o, out = edit(size, new, True, 1.04)
    assert o.status == "ok"
    assert error(out, printed(new, size)[0]) < 0.45


@pytest.mark.parametrize("size", [14, 16, 18, 20, 22])
def test_nothing_is_left_of_the_comma(size):
    _, _, out = edit(size, "999.10", True, 1.04)
    below = cv2.cvtColor(out, cv2.COLOR_BGR2GRAY)[int(5.0 * size + 0.09 * size) + 1:]
    assert below.min() > 225  # its tail hung below the figures


def test_small_print_is_better_enlarged():
    worse = better = 0.0
    for size in (14, 16, 18):
        for new in ("30,000.00", "2,581.07"):
            want = printed(new, size)[0]
            worse += error(edit(size, new, False, 1.04)[2], want)
            better += error(edit(size, new, True, 1.04)[2], want)
    assert better < worse


@pytest.mark.parametrize("noise", [0.0, 3.0])
def test_pixels_away_from_the_line_stay_exactly(noise):
    img, o, out = edit(16, "2,581.07", True, noise=noise)
    x0, y0, x1, y1 = o.bbox
    away = np.ones(img.shape[:2], bool)
    away[y0:y1, x0:x1] = False
    assert (out[away] == img[away]).all()
    assert 0 <= x0 < x1 <= img.shape[1] and 0 <= y0 < y1 <= img.shape[0]


def test_the_overflow_is_counted_in_the_pictures_own_pixels():
    img, geo, p, at = printed("2,269.43", 16)
    img = img[:, :int(geo.quad[1][0]) + 3]
    o, out = apply(img, geo, "2,269.43", "122,269.43", p, at, "align_left", False, span=True, fine=True)
    assert out is None and o.status == "overflow" and 5 < o.overflow_px < 25


def test_larger_print_and_older_edits_are_drawn_as_before(monkeypatch):
    def never(*a, **k):
        raise AssertionError("enlarged")

    monkeypatch.setattr(raster_edit, "_apply_enlarged", never)
    assert edit(44, "2,581.07", True)[1].status == "ok"
    assert edit(16, "2,581.07", False)[1].status == "ok"


def test_a_digit_of_another_line_is_still_copied():
    """The line has no 0; the one of another line is the print's own."""
    donor_img, donor_geo, _, _ = printed("10.50", 16)
    donors = raster_edit.donor_glyphs(donor_img, [(donor_geo.quad, donor_geo.chars)], {"0"})
    assert donors["0"]["line_h"] < raster_edit.WEIGHT_MIN_LINE_PX
    img, geo, p, at = printed("2,269.43", 16)
    o, out = apply(img, geo, "2,269.43", "2,269.40", p.with_(size_px=17), at, "align_left", True, use_bank=False,
                   span=True, fine=True, donors=donors)
    assert o.status == "ok" and o.banked == 1
    assert error(out, printed("2,269.40", 16)[0]) < 0.2


@pytest.mark.parametrize("size", [16, 18, 20, 24])
@pytest.mark.parametrize("blur", [0.3, 0.6])
def test_small_han_strokes_are_whole(size, blur):
    """Read back from the enlarged picture without the softness of a pixel,
    thin strokes came out broken, and 繳 was read as 缴."""
    old, new = "負責人處理規格進度", "負責人繳納規格進度"
    img, geo, p, at = printed(old, size, blur)
    want = printed(new, size, blur)[0]
    o, out = apply(img, geo, old, new, p, at, "align_left", True, span=True, fine=True)
    assert o.status == "ok"
    x0, x1 = int(geo.chars[3][1][0]), int(geo.chars[4][1][2]) + 1
    assert error(out[:, x0:x1], want[:, x0:x1]) < 0.25
