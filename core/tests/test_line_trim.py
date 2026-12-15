"""An OCR line quad that takes in a symbol beside the text, and ink weight."""

import cv2
import numpy as np
import pytest

from reglyph_core.fonts.match import CharBox, trim_to_text
from reglyph_core.render.raster_edit import (
    _currency_equivalent,
    _ink_weight_samples,
    _ink_weight,
    _match_weight,
    _slot_segments_reliable,
    _stroke_width,
)


def _line(symbol: bool):
    gray = np.full((60, 260), 255, np.uint8)
    if symbol:
        gray[20:44, 12:36] = 0  # a mark the OCR did not read
    chars = []
    for k in range(6):
        x = 44 + 24 * k
        gray[20:44, x + 2:x + 21] = 0
        chars.append(CharBox("元", (x, 18, x + 23, 46)))
    return gray, [[10, 18], [190, 18], [190, 46], [10, 46]], chars


def test_unread_symbol_is_cut_from_the_line():
    gray, quad, chars = _line(True)
    got = trim_to_text(gray, quad, chars)
    assert 36 <= got[0][0] <= 46 and got[3][0] == got[0][0]
    assert got[1] == [190, 18] and got[2] == [190, 46]


def test_a_quad_that_fits_its_characters_is_kept():
    gray, _, chars = _line(False)
    quad = [[40, 18], [190, 18], [190, 46], [40, 46]]
    assert trim_to_text(gray, quad, chars) is quad


def test_ink_weight_thins_a_substitute_heavier_than_the_print():
    gray = np.full((50, 100), 255, np.uint8)
    region = np.zeros(gray.shape, np.uint8)
    region[5:45, 10:90] = 255
    gray[8:42, 20:26] = 0
    gray[8:42, 42:48] = 0
    strokes = gray < 128
    rendered = np.zeros(gray.shape, np.uint8)
    rendered[8:42, 20:30] = 255
    rendered[8:42, 42:52] = 255

    width_ratio, density = _ink_weight(gray, region, strokes, 255.0, 0.0, rendered, 40.0)
    matched = _match_weight(rendered.astype(np.float32) / 255.0, width_ratio, density)

    assert width_ratio < 0.8
    assert density == 1.0
    assert _stroke_width(matched > 0.5) < _stroke_width(rendered > 127)


def test_small_print_uses_coverage_when_stroke_width_is_too_coarse():
    gray = np.full((30, 100), 255, np.uint8)
    region = np.zeros(gray.shape, np.uint8)
    region[5:25, 10:90] = 255
    gray[6:24, 20:24] = 0
    strokes = gray < 128
    rendered = np.zeros(gray.shape, np.uint8)
    rendered[6:24, 20:30] = 255

    width_ratio, density = _ink_weight(gray, region, strokes, 255.0, 0.0, rendered, 20.0)

    assert width_ratio == 1.0
    assert density < 0.8


def test_ink_weight_keeps_pale_rendering_correction():
    gray = np.full((20, 100), 255, np.uint8)
    gray[5:15, 10:90] = 0
    region = np.full(gray.shape, 255, np.uint8)
    strokes = gray < 128
    rendered = np.where(strokes, 153, 0).astype(np.uint8)

    width_ratio, density = _ink_weight(gray, region, strokes, 255.0, 0.0, rendered, 40.0)
    corrected = _match_weight(rendered.astype(np.float32) / 255.0, width_ratio, density)

    assert width_ratio == 1.0
    assert density == pytest.approx(1.29, abs=0.02)
    assert corrected.max() == pytest.approx(0.6 * density, abs=1e-6)


def test_dense_han_weight_uses_complex_source_glyphs():
    def sample(source_width, source_height, rendered_width, rendered_height, rendered_coverage):
        gray = np.full((source_height + 4, source_width + 4), 255, np.uint8)
        source = np.zeros(gray.shape, bool)
        source[2:2 + source_height, 2:2 + source_width] = True
        gray[source] = 0
        coverage = np.zeros((rendered_height + 4, rendered_width + 4), np.float32)
        coverage[2:2 + rendered_height, 2:2 + rendered_width] = rendered_coverage
        return gray, source, coverage

    # Sparse source glyphs suggest a thick, pale fit. The complex Han samples
    # show the intended thinner and darker print weight for dense replacements.
    samples = [sample(6, 6, 4, 6, 0.55) for _ in range(3)]
    samples += [sample(2, 40, 4, 40, 0.8) for _ in range(2)]
    width_ratio, density = _ink_weight_samples(samples, 255.0, 0.0, 40.0)

    assert width_ratio < 0.8
    assert density == pytest.approx(np.sqrt(1 / 0.8), abs=0.02)


def test_rendered_han_weight_does_not_erode_small_strokes():
    coverage = np.zeros((40, 32), np.float32)
    coverage[4:36, 14:16] = 1.0

    kept = _match_weight(coverage, 0.5, 1.0, match_width=False)
    eroded = _match_weight(coverage, 0.5, 1.0)

    assert np.array_equal(kept, coverage)
    assert int((eroded > 0.5).sum()) < int((kept > 0.5).sum())


def test_digit_slot_falls_back_when_segmentation_finds_only_a_fragment():
    old = "￥2,269.43元"
    widths = [26.0, 12.0, 8.0, 13.0, 11.0, 13.0, 8.0, 11.0, 8.0, 31.0]
    boxes = [(0.0, 0.0, width, 20.0) for width in widths]
    seg = {i: (0.0, width) for i, width in enumerate(widths)}
    seg[5] = (0.0, 4.0)  # the OCR box says 9; segmentation captured only a fragment

    assert not _slot_segments_reliable(old, boxes, [1, 3, 4, 5, 7], seg)


def test_fullwidth_and_ascii_yen_are_compatible_glyphs():
    assert _currency_equivalent("￥", "¥")
    assert not _currency_equivalent("￥", "$ ")


def test_a_chosen_font_is_fitted_alone(tmp_path):
    from reglyph_core.render.inverse import rerank

    from .test_type1_fonts import _test_index

    index, _ = _test_index(tmp_path, [("Chosen-Regular", "11", 0), ("Chosen-Bold", "1", 0)])
    face = index.by_postscript_name("Chosen-Regular")
    img = np.full((60, 120, 3), 255, np.uint8)
    img[15:43, 20:35] = 0
    img[15:43, 45:60] = 0
    chars = [("1", (18, 12, 37, 46)), ("1", (43, 12, 62, 46))]
    ranked = rerank(img, "11", chars, [face], index, weights=False)
    assert [r.face_id for r in ranked] == [face.id]


def test_a_han_character_the_line_shows_is_copied_to_its_new_cell():
    from reglyph_core.render.raster_edit import LineGeometry, _han_copies

    crop = np.full((60, 120, 3), 255, np.uint8)
    crop[18:40, 12:30] = 0  # 捌
    crop[24:34, 42:60] = 0  # 圆
    crop[20:38, 74:90] = 0  # 角
    crop[47:49, :] = (40, 40, 140)  # a rule below
    ink = np.where(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) < 128, 255, 0).astype(np.uint8)
    region = np.zeros(ink.shape, np.uint8)
    region[14:50, 6:96] = 255
    boxes = [(10.0, 14.0, 36.0, 50.0), (36.0, 14.0, 68.0, 50.0), (68.0, 14.0, 96.0, 50.0)]
    geo = LineGeometry(((6, 14), (96, 14), (96, 50), (6, 50)),
                       tuple((c, b, 1.0) for c, b in zip("捌圆角", boxes)))
    got = _han_copies(crop, ink, region, geo, "捌圆角", "捌圆捌", {2}, (0, 0), 255.0, 36.0)
    alpha, x, y, color = got[2]
    rows, cols = np.nonzero(alpha > 0.5)
    assert (x + cols.min(), x + cols.max() + 1) == (73, 91)  # 18 wide, centred where 角 was (82)
    assert (y + rows.min(), y + rows.max() + 1) == (18, 40)  # the rule below stays behind
    assert color == (0, 0, 0)


def test_usual_faces_join_the_candidates_for_chinese_lines_only(tmp_path):
    from reglyph_core.fonts.substitute import usual_faces

    from .test_type1_fonts import _test_index

    index, _ = _test_index(tmp_path, [("SimSun", "元1", 0), ("SimHei", "元1", 0)])
    assert [f.postscript_name for f in usual_faces(index, "元")] == ["SimSun", "SimHei"]
    assert usual_faces(index, "abc") == []
