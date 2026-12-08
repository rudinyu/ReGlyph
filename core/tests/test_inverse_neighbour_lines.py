"""A line fitted between tightly spaced lines keeps its own size.

The crop around an OCR line reaches 0.3 line heights above and below it. With
tight line spacing (a contract set solid, 16 px glyphs 3 px apart) that crop
holds the bottoms of the line above and the tops of the line below, and the
fit took them for its own ink: the line was fitted at twice its size, grey and
blurred, and drawn to the left of where it was.
"""

from __future__ import annotations

import os
from pathlib import Path

import numpy as np
import pytest

from reglyph_core.render.inverse import fit, measure
from reglyph_core.render.text_renderer import FaceRef, RenderParams, composite, render

FONTS = Path(os.environ.get("REGLYPH_TEST_FONT_DIR", Path.home() / "Library" / "Fonts"))
SANS = FONTS / "SourceHanSansTC-Regular.otf"
pytestmark = pytest.mark.skipif(not SANS.exists(), reason="test fonts missing")

SIZE = 32.0
LINES = ["乙方赠送甲方商事主体营业执照设立", "如《企业财税综合服务协议》终止或解除", "若已完成商事主体营业执照设立税务登记"]


def _page(pitch: float):
    """Three lines ``pitch`` px apart; the middle line's crop and character boxes,
    cut the way the raster fit cuts them (0.3 line heights above and below)."""
    p = RenderParams(FaceRef(str(SANS)), SIZE, color=(30, 30, 30))
    img = np.full((260, 760, 3), 250, np.uint8)
    x0, base = 20.0, 80.0
    for i, text in enumerate(LINES):
        img = composite(img, render(text, p), p, (x0, base + i * pitch))
    r = render(LINES[1], p)
    rows = np.nonzero((r.coverage > 0.5).any(axis=1))[0]
    top = base + pitch - r.origin[1] + rows[0]
    bottom = base + pitch - r.origin[1] + rows[-1] + 1
    ends = r.char_x[1:] + [r.advance]
    boxes = [(ch, (x0 + a, top, x0 + b, bottom)) for ch, a, b in zip(LINES[1], r.char_x, ends)]
    lh = bottom - top
    cy0, cy1 = int(top - 0.3 * lh), int(np.ceil(bottom + 0.3 * lh))
    cx0, cx1 = int(x0 - 0.3 * lh), int(np.ceil(x0 + r.advance + 0.3 * lh))
    crop = img[cy0:cy1, cx0:cx1]
    chars = [(ch, (b[0] - cx0, b[1] - cy0, b[2] - cx0, b[3] - cy0)) for ch, b in boxes]
    return crop, chars, (x0 - cx0, base + pitch - cy0), lh


def test_the_line_ink_leaves_out_the_neighbouring_lines():
    crop, chars, _, lh = _page(pitch=SIZE * 1.1)
    m = measure(crop, chars)
    rows = np.nonzero((m.ink > 0).any(axis=1))[0]
    # the crop starts with the line above's ink and ends with the line below's
    assert crop.shape[0] > rows[-1] - rows[0] + 1 + 0.3 * lh
    assert rows[-1] - rows[0] + 1 <= lh + 2


@pytest.mark.parametrize("pitch", [SIZE * 1.1, SIZE * 1.25, SIZE * 2])
def test_tight_line_spacing_keeps_the_size_colour_and_place(pitch):
    crop, chars, origin, _ = _page(pitch)
    r = fit(crop, LINES[1], chars, FaceRef(str(SANS)))
    assert abs(r.params.size_px - SIZE) < 0.06 * SIZE, r.params
    assert r.params.blur_sigma <= 1.0
    assert max(r.params.color) < 90
    assert abs(r.origin[0] - origin[0]) < 2 and abs(r.origin[1] - origin[1]) < 2
