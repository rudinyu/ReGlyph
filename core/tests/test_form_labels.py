"""Labels of a form: two characters spread out over their column, a narrow cell with
its label in two lines, and links printed between black brackets."""

from __future__ import annotations

import cv2
import numpy as np
import pytest

from reglyph_core.ocr.models import find_models
from reglyph_core.ocr.pipeline import OcrPipeline, stacked_rows
from reglyph_core.render.raster_edit import LineGeometry, _toned, apply, donor_glyphs, line_print
from reglyph_core.render.text_renderer import FaceRef, RenderParams, composite, render

from .test_raster_phase6 import SANS

pytestmark = pytest.mark.skipif(not SANS.exists(), reason="test font missing")
BLACK, BLUE = (0, 0, 0), (204, 102, 0)


def printed(text: str, size: float, pitch: float, colors=None, x0: float = 80.0, wide: int = 0):
    """``text`` at an even pitch: the picture, its geometry and a fit that says so."""
    p = RenderParams(FaceRef(str(SANS)), size, color=BLACK, tracking_px=pitch - size)
    img = np.full((160, int(x0 + pitch * len(text) + 80 + wide), 3), 255, np.uint8)
    chars = []
    for i, ch in enumerate(text):
        img = composite(img, render(ch, p), p.with_(color=(colors or {}).get(i, BLACK)), (x0 + i * pitch, 90.0))
        chars.append((ch, (x0 + i * pitch, 90 - 0.9 * size, x0 + i * pitch + size, 90 + 0.15 * size), 0.99))
    x1 = x0 + pitch * (len(text) - 1) + size
    top, foot = 90 - 0.95 * size, 90 + 0.2 * size
    return img, LineGeometry(((x0, top), (x1, top), (x1, foot), (x0, foot)), tuple(chars)), p


@pytest.mark.parametrize("size", [40, 16])  # small print is edited enlarged
@pytest.mark.parametrize("spread", [1.0, 1.8, 3.0])
def test_a_spread_out_label_keeps_its_places(size, spread):
    old, new = "戶名", "戶單"
    img, geo, p = printed(old, size, spread * size, wide=200)
    end = int(80 + spread * size + size + spread * size / 2)
    if spread > 2:  # what stands after the line, where the spacing behind its last character would be
        img[70:100, end:end + 6] = 0
    o, out = apply(img, geo, old, new, p, (80.0, 90.0), "align_left", span=True, fine=True)
    assert o.status == "ok"
    want, _, _ = printed(new, size, spread * size, wide=200)
    x = slice(int(80 + (spread - 0.3) * size), int(80 + (spread + 1.3) * size))
    a, b = (np.nonzero(v[:, x].min(axis=2) < 128)[1].mean() for v in (out, want))
    assert abs(a - b) <= max(1.0, 0.04 * size)
    assert np.array_equal(out[:, :int(80 + 0.9 * size)], img[:, :int(80 + 0.9 * size)])
    assert np.array_equal(out[:, x.stop + 2:], img[:, x.stop + 2:])


def cell_label(px: int = 40, sides=(1.85, 4.12), below: str = "人"):
    """付款 over 人 in a cell as narrow as the two characters."""
    p = RenderParams(FaceRef(str(SANS)), px, color=BLACK)
    img = np.full((6 * px, 6 * px, 3), 255, np.uint8)
    for text, x, y in (("付款", 2.0, 2.6), (below, 2.5, 3.75)):
        img = composite(img, render(text, p), p, (x * px, y * px))
    for x in sides:
        img[:, int(x * px):int(x * px) + 2] = 0
    return img


def test_the_two_lines_of_a_narrow_cell_are_told_apart():
    img, px = cell_label(), 40
    crop = img[int(1.6 * px):int(4.0 * px), int(1.8 * px):int(4.2 * px)]
    rows = stacked_rows(crop)
    assert len(rows) == 2 and rows[0][3] == rows[1][2]
    assert 0.45 < rows[0][3] < 0.55  # at the blank between them
    assert all(a > 0.045 and b < 0.955 for a, b, _, _ in rows)  # without the sides of the cell


@pytest.mark.parametrize("below", ["人", "1", "I"])
def test_a_narrow_character_of_a_stack_is_a_line_not_a_column(below):
    p = RenderParams(FaceRef(str(SANS)), 40, color=BLACK)
    img = np.full((120, 100, 3), 255, np.uint8)
    for text, x, y in (("付款", 10, 45), (below, 40, 100)):
        img = composite(img, render(text, p), p, (float(x), float(y)))
    rows = stacked_rows(img)
    assert len(rows) == 2
    for x0, x1, top, bottom in rows:
        assert 0 <= x0 < x1 <= 1 and (bottom - top) * 120 < 1.5 * (x1 - x0) * 100


@pytest.mark.parametrize("text", ["二", "三", "言", "付款", "10", "8:", "i", "="])
def test_one_line_is_not_cut_into_rows(text):
    p = RenderParams(FaceRef(str(SANS)), 60, color=BLACK)
    r = render(text, p)
    img = composite(np.full((90, int(r.advance) + 20, 3), 255, np.uint8), r, p, (10.0, 65.0))
    assert stacked_rows(img) == []


@pytest.mark.skipif(find_models() is None, reason="models missing")
def test_a_label_in_two_lines_is_read_as_two():
    m = find_models()
    m.rec_providers = ["CPUExecutionProvider"]
    pipe = OcrPipeline(m)
    box = np.array([[72, 64], [168, 64], [168, 160], [72, 160]], np.float32)
    lines = pipe.recognize_quads(cell_label(), pipe._rows_of(cell_label(), box))
    assert [ln.text for ln in lines] == ["付款", "人"]
    img = cell_label(below="8")  # a narrow character was taken for a column, and not read
    lines = pipe.recognize_quads(img, pipe._rows_of(img, box))
    assert [(ln.text, ln.orientation) for ln in lines] == [("付款", 0), ("8", 0)]
    # 品 has two rows of boxes, and is one character
    p = RenderParams(FaceRef(str(SANS)), 80, color=BLACK)
    img = composite(np.full((120, 120, 3), 255, np.uint8), render("品", p), p, (20.0, 90.0))
    assert len(pipe._rows_of(img, np.array([[12, 12], [108, 12], [108, 108], [12, 108]], np.float32))) == 1


@pytest.mark.parametrize("px", [40, 24, 14])
def test_a_borrowed_character_comes_without_the_cell_or_the_line_below(px):
    img = cell_label(px, (1.92, 4.03))
    top, foot = 1.65 * px, 2.8 * px  # the line 付款, close above 人
    quad = [[1.8 * px, top], [4.2 * px, top], [4.2 * px, foot], [1.8 * px, foot]]
    chars = [("付", (2.2 * px, top, 2.8 * px, foot), 0.95), ("款", (3.2 * px, top, 3.8 * px, foot), 0.95)]
    got = donor_glyphs(img, [(quad, chars)], {"付", "款"}, ink_box=True)
    p = RenderParams(FaceRef(str(SANS)), px, color=BLACK)
    for ch, x in (("付", 2.0), ("款", 3.0)):
        ys, xs = np.nonzero(composite(np.full_like(img, 255), render(ch, p), p, (x * px, 2.6 * px)).min(axis=2) < 170)
        want = xs.min(), ys.min(), xs.max() + 1, ys.max() + 1
        assert np.abs(np.subtract(got[ch]["ink_box"], want)).max() <= 1, ch


def hue(img: np.ndarray, x0: float, x1: float) -> np.ndarray:
    """The darkest ink between two columns, how dark it is aside."""
    px = img[50:105, int(x0):int(x1)].reshape(-1, 3).astype(float)
    ink = np.median(px[px.mean(axis=1) <= np.percentile(px.mean(axis=1), 4)], axis=0)
    return (255 - ink) / max(1.0, (255 - ink).max())


@pytest.mark.parametrize("size", [40, 16])
@pytest.mark.parametrize("old,new,at,want", [
    ("【發到郵箱】", "【發到信箱】", 3, BLUE),  # in the link
    ("【發到郵箱】", "《發到郵箱》", 0, BLACK),  # around it
])
def test_a_new_character_has_the_ink_of_the_one_it_replaces(size, old, new, at, want):
    img, geo, p = printed(old, size, size, {i: BLUE for i in range(1, 5)})
    o, out = apply(img, geo, old, new, p.with_(color=(60, 30, 0)), (80.0, 90.0), "align_left", span=True, fine=True)
    assert o.status == "ok"
    full = (255 - np.array(want, float)) / 255
    assert np.abs(hue(out, 80 + at * size, 80 + (at + 1) * size) - full).max() < 0.12
    assert np.array_equal(out[:, int(80 + 1.2 * size):int(80 + 2.8 * size)], img[:, int(80 + 1.2 * size):int(80 + 2.8 * size)])


def test_what_moves_along_keeps_its_own_ink():
    old, new = "【發到郵箱】", "【發到電子郵箱】"
    img, geo, p = printed(old, 40, 40, {i: BLUE for i in range(1, 5)}, wide=160)
    o, out = apply(img, geo, old, new, p, (80.0, 90.0), "align_left", span=True, allow_overflow=True)
    assert o.status == "ok"
    for i in range(1, 7):
        assert np.abs(hue(out, 80 + i * 40, 120 + i * 40) - (255 - np.array(BLUE, float)) / 255).max() < 0.12, new[i]
    assert np.abs(hue(out, 80 + 7 * 40, 120 + 7 * 40) - 1).max() < 0.12


def test_a_line_made_larger_keeps_its_two_inks():
    from reglyph_core.render.raster_move import Transform, apply_moved

    text = "【發到郵箱】"
    img, geo, p = printed(text, 30, 30, {i: BLUE for i in range(1, 5)}, wide=160)
    o, out = apply_moved(img, geo, text, text, p, (80.0, 90.0), "align_left", Transform(1.3, 1.3, 0.0, 0.0), True,
                         span=True, fine=True)
    assert o.status == "ok"
    for i in range(6):
        want = (255 - np.array(BLUE if 0 < i < 5 else BLACK, float)) / 255
        assert np.abs(hue(out, 80 + i * 39, 119 + i * 39) - want).max() < 0.12, text[i]
    o, _ = apply(img, geo, text, text, p.with_(size_px=33), (80.0, 90.0), "fit_box", span=True, allow_overflow=True)
    assert o.status == "ok"


def test_a_darker_ink_keeps_its_hue():
    paper = np.full(3, 255.0)
    assert _toned(BLUE, paper, 250.0) == BLUE  # no light of its red is left to take
    assert _toned((80, 80, 80), paper, 220.0) == (35, 35, 35)
    b, g, r = _toned((204, 152, 100), paper, 200.0)
    assert r == 0 and b > g > r


def crisp(text: str, size: int = 16, color=BLACK, wide: int = 0, soft: float = 0.0):
    """``text`` as a program draws it: ink or paper, nothing between."""
    img, geo, p = printed(text, size, size + 1, wide=wide)
    ink = img.min(axis=2) < 150
    img = np.where(ink[..., None], np.array(color, np.uint8), np.uint8(255))
    if soft:
        img = cv2.GaussianBlur(img, (0, 0), soft)
    return img, geo, p


def page_of(*rows):
    """Lines under each other: the page, and each line's geometry in it."""
    page, geos, y = np.full((160 * len(rows), max(r[0].shape[1] for r in rows), 3), 255, np.uint8), [], 0
    for img, geo, _ in rows:
        page[y:y + 160, :img.shape[1]] = img
        geos.append(LineGeometry(tuple((x, v + y) for x, v in geo.quad),
                                 tuple((c, (b[0], b[1] + y, b[2], b[3] + y), f) for c, b, f in geo.chars)))
        y += 160
    return page, geos


@pytest.mark.parametrize("size", [16, 20, 40])  # below 28 px a line is edited enlarged
@pytest.mark.parametrize("fit", [1.0, 1.08])  # a fit is often a pixel or two too large
@pytest.mark.parametrize("color", [BLACK, BLUE, (110, 110, 110)])
def test_a_character_of_the_same_print_is_used_pixel_for_pixel(size, fit, color):
    old, new = "城東工業大樓", "城東單業大樓"
    page, (geo, other) = page_of(crisp(old, size, color), crisp("電子回單編號", size))
    like = line_print(page, geo.quad, geo.chars, unsure=True)
    donors = donor_glyphs(page, [(other.quad, other.chars)], {"單"}, like=like)
    assert donors["單"]["same"]
    p = RenderParams(FaceRef(str(SANS)), size * fit, color=color, tracking_px=size + 1 - size * fit)
    o, out = apply(page, geo, old, new, p, (80.0, 90.0), "align_left", donors=donors, span=True, fine=True)
    assert o.status == "ok" and o.banked
    want = crisp(new, size, color)[0]
    x = slice(int(80 + 2 * (size + 1)) - 1, int(80 + 3 * (size + 1)) + 1)
    got, want = (v[40:120, x].astype(int) for v in (out, want))
    near = range(-2, 3)  # the place comes from the fit
    assert min(np.abs(got - np.roll(want, (dy, dx), (0, 1))).max() for dy in near for dx in near) <= 6


def test_shapes_of_another_ink_are_lent_only_by_crisp_text():
    for soft, lent in ((0.0, True), (0.8, False)):
        page, (geo, other) = page_of(crisp("城東工業大樓", 24, BLUE, soft=soft), crisp("電子回單編號", 24, soft=soft))
        like = line_print(page, geo.quad, geo.chars, unsure=True)
        assert ("單" in donor_glyphs(page, [(other.quad, other.chars)], {"單"}, like=like)) == lent


@pytest.mark.parametrize("size,own,before", [(14, 2, 4), (14, 4, 4), (16, 4, 2), (24, 6, 4), (16, 0, 0)])
def test_a_character_with_a_gap_is_borrowed_whole(size, own, before):
    """OCR boxes stand some pixels off, and 北 lost its left part to the character before it."""
    img, geo, _ = crisp("工商北市", size)
    chars = [(c, (b[0] + own * (c == "北"), b[1], b[2] + {"商": before, "北": own}.get(c, 0), b[3]), f)
             for c, b, f in geo.chars]
    got = donor_glyphs(img, [(geo.quad, chars)], {"北"}, ink_box=True)["北"]["ink_box"]
    x0 = 80 + 2 * (size + 1) - 1
    cols = np.nonzero((img[:, x0:x0 + size + 2].min(axis=2) < 128).any(axis=0))[0] + x0
    assert abs(got[0] - cols[0]) <= 1 and abs(got[2] - cols[-1] - 1) <= 1


@pytest.mark.parametrize("ragged", [False, True])
def test_an_underline_is_no_part_of_a_character(ragged):
    img, geo, _ = crisp("簽章委任", 32)
    foot = int(geo.quad[2][1])
    clean = donor_glyphs(img, [(geo.quad, geo.chars)], set("簽章委任"))
    img[foot - 1:foot + 2] = 0
    if ragged:
        img[foot - 2, np.random.default_rng(1).random(img.shape[1]) < 0.5] = 0
    got = donor_glyphs(img, [(geo.quad, geo.chars)], set("簽章委任"))
    assert {c: g["ink_h"] for c, g in got.items()} == {c: g["ink_h"] for c, g in clean.items()}


def test_ink_on_a_coloured_underline_gets_no_darker():
    page, (geo, other) = page_of(crisp("發到郵箱", 16, BLUE), crisp("帳號回單", 16))
    page[92:94, 78:150] = BLUE  # touches the feet of the characters
    like = line_print(page, geo.quad, geo.chars, unsure=True)
    donors = donor_glyphs(page, [(other.quad, other.chars)], {"號"}, like=like)
    p = RenderParams(FaceRef(str(SANS)), 16, color=BLUE, tracking_px=1)
    o, out = apply(page, geo, "發到郵箱", "發到號箱", p, (80.0, 90.0), "align_left", donors=donors, span=True, fine=True)
    assert o.status == "ok"
    assert (out[:160].astype(int) >= np.array(BLUE) - 12).all()
