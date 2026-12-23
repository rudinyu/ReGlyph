"""New characters in a blurred scan look like the ones beside them."""

from __future__ import annotations

import cv2
import numpy as np
import pytest

from reglyph_core.render.raster_edit import Ink, LineGeometry, apply, donor_glyphs
from reglyph_core.render.text_renderer import FaceRef, RenderParams, composite, render

from .test_raster_phase6 import SANS

pytestmark = pytest.mark.skipif(not SANS.exists(), reason="test font missing")
SIZE, AT = 46, (90.3, 100.6)
OLD = "申請期限為公告後三個月內辦理登記"


def scan(text: str, blur: float, grain: float = 3.0) -> np.ndarray:
    p = RenderParams(FaceRef(str(SANS)), SIZE, color=(25, 25, 25))
    img = composite(np.full((160, 1100, 3), 255, np.uint8), render(text, p), p, AT)[:, :, 0].astype(np.float32)
    img = cv2.GaussianBlur(img, (0, 0), blur) * 0.9 + 20
    img += np.random.default_rng(5).normal(0, grain, img.shape)
    return np.repeat(np.clip(img, 0, 255).astype(np.uint8)[:, :, None], 3, axis=2)


def edited(new: str, blur: float, tone: int = 60, fitted: float | None = None, donors=None) -> tuple[np.ndarray, np.ndarray, list[float]]:
    """The scan edited, the same scan had it said ``new``, and where each character of ``new`` begins.
    ``tone`` and ``fitted``: the ink colour and the blur of the fit."""
    p = RenderParams(FaceRef(str(SANS)), SIZE, color=(tone,) * 3, blur_sigma=blur if fitted is None else fitted)
    r = render(OLD, p)
    ends = [*r.char_x[1:], r.advance]
    top, low = AT[1] - 0.88 * SIZE, AT[1] + 0.12 * SIZE
    chars = tuple((c, (AT[0] + a, top, AT[0] + b, low), 0.99) for c, a, b in zip(OLD, r.char_x, ends))
    quad = ((AT[0], top), (AT[0] + r.advance, top), (AT[0] + r.advance, low), (AT[0], low))
    o, out = apply(scan(OLD, blur), LineGeometry(quad, chars), OLD, new, p, AT, "align_left", span=True, fine=True,
                   donors=donors)
    assert o.status == "ok"
    n = render(new, p)
    return out[:, :, 0], scan(new, blur)[:, :, 0], [AT[0] + x for x in (*n.char_x, n.advance)]


def edges(g: np.ndarray) -> float:
    g = cv2.GaussianBlur(g.astype(np.float32), (0, 0), 0.6)
    return float(np.percentile(np.hypot(cv2.Sobel(g, cv2.CV_32F, 1, 0), cv2.Sobel(g, cv2.CV_32F, 0, 1)), 95))


def speckle(g: np.ndarray) -> float:
    return float(np.std(g.astype(np.float32) - cv2.medianBlur(g, 3)))


@pytest.mark.parametrize("blur", [0.6, 1.0, 1.5, 2.0])
@pytest.mark.parametrize("new", [OLD.replace("公告", "核准"), OLD.replace("公告", "主管機關公告")])
def test_new_chinese_is_as_soft_as_the_line(new, blur):
    out, ideal, at = edited(new, blur)
    a = next(i for i, (x, y) in enumerate(zip(OLD, new)) if x != y)
    b = a + (2 if len(new) == len(OLD) else 4)
    cell = slice(int(AT[1] - SIZE), int(AT[1] + 0.25 * SIZE)), slice(int(at[a]), int(at[b]))
    assert edges(out[cell]) == pytest.approx(edges(ideal[cell]), rel=0.15)
    assert speckle(out[cell]) < 1.3 * speckle(ideal[cell])


@pytest.mark.parametrize("blur", [1.0, 1.5, 2.0])
def test_characters_pushed_along_do_not_fade(blur):
    """The cores of soft strokes are darker than the rest of them: they were cut
    off at the line's ink colour when the characters after an insertion moved."""
    new = OLD.replace("公告", "主管公告")
    out, ideal, at = edited(new, blur, tone=120)
    rest = slice(int(AT[1] - SIZE), int(AT[1] + 0.25 * SIZE)), slice(int(at[7]) + 2, int(at[-1]))
    for q in (0.5, 1, 3, 6):
        assert np.percentile(out[rest], q) == pytest.approx(np.percentile(ideal[rest], q), abs=5)


@pytest.mark.parametrize("blur", [1.0, 1.5])
def test_the_blur_of_the_fit_does_not_decide_how_soft_new_chinese_is(blur):
    """A fit may trade blur for a heavier face: sharper than the print, or softer."""
    new = OLD.replace("公告", "核准")
    for fitted in (0.35, 2.5):
        out, ideal, at = edited(new, blur, fitted=fitted)
        cell = slice(int(AT[1] - SIZE), int(AT[1] + 0.25 * SIZE)), slice(int(at[5]), int(at[7]))
        assert edges(out[cell]) == pytest.approx(edges(ideal[cell]), rel=0.15)


@pytest.mark.parametrize("tone", [0, 60])
@pytest.mark.parametrize("blur", [1.0, 2.0])
def test_a_character_borrowed_from_another_line_is_as_dark_as_this_one(blur, tone):
    """Its darkest pixels are this line's darkest, not the full ink of the fit."""
    other = "核准理由"
    p = RenderParams(FaceRef(str(SANS)), SIZE)
    r = render(other, p)
    top, low = AT[1] - 0.88 * SIZE, AT[1] + 0.12 * SIZE
    chars = [(c, (AT[0] + a, top, AT[0] + a + SIZE, low), 0.99) for c, a in zip(other, r.char_x)]
    quad = ((AT[0], top), (AT[0] + r.advance, top), (AT[0] + r.advance, low), (AT[0], low))
    donors = donor_glyphs(scan(other, blur), [(quad, chars)], {"核", "准"})
    assert set(donors) == {"核", "准"}
    out, ideal, at = edited(OLD.replace("公告", "核准"), blur, tone, donors=donors)
    cell = slice(int(AT[1] - SIZE), int(AT[1] + 0.25 * SIZE)), slice(int(at[5]), int(at[7]))
    for q in (1, 3, 8):
        assert np.percentile(out[cell], q) == pytest.approx(np.percentile(ideal[cell], q), abs=18)


@pytest.mark.parametrize("blur", [0.6, 2.0])
def test_the_soft_edges_of_strokes_are_not_grain(blur):
    crop = scan(OLD, blur, grain=3.0)
    ink = (crop[:, :, 0] < 150).astype(np.uint8) * 255
    grain = Ink(crop, ink, np.full(ink.shape, 255, np.uint8), 1).grain
    fine = np.random.default_rng(0).normal(0, 3, (300, 300)).astype(np.float32)
    assert grain == pytest.approx(float(np.std(fine - cv2.GaussianBlur(fine, (0, 0), 1.5))), rel=0.25)
