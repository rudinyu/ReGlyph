"""An OCR line quad that takes in a symbol beside the text, and ink weight."""

import cv2
import numpy as np
import pytest

from reglyph_core.fonts.match import CharBox, trim_to_text
from reglyph_core.render.raster_edit import _ink_boost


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


def test_ink_boost_only_darkens_a_paler_rendering():
    gray = np.full((20, 100), 255, np.uint8)
    gray[5:15, 10:90] = 0
    region = np.full(gray.shape, 255, np.uint8)
    strokes = gray < 128
    full = np.where(strokes, 255, 0).astype(np.uint8)
    assert _ink_boost(gray, region, strokes, 255.0, full) == 1.0
    assert _ink_boost(gray, region, strokes, 255.0, (full * 0.6).astype(np.uint8)) == pytest.approx(1.29, abs=0.01)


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
