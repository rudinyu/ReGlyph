"""Focused inpaint regressions that do not depend on OCR models or fonts."""

import numpy as np
import pytest

from reglyph_core.render import inpaint, raster_edit
from reglyph_core.render.inpaint import ComplexBackground, patch_fill


def test_patch_fill_expands_search_for_clean_paper_beyond_dense_text():
    image = np.full((160, 160, 3), 232, np.uint8)
    target = np.zeros(image.shape[:2], np.uint8)
    target[79:82, 79:82] = 255
    busy = np.zeros_like(target)
    # Simulate a tightly set form row: the first two line heights contain no
    # usable patch centres, while the same paper is clean just beyond it.
    busy[48:112, 48:112] = 255

    repaired = patch_fill(image, target, busy, line_h=8.0, seed=2718)

    assert np.array_equal(repaired, image)


def test_raster_retry_expands_source_context_only_after_no_source(monkeypatch):
    page = np.full((120, 120, 3), 232, np.uint8)
    crop = page[40:80, 40:80].copy()
    region = np.zeros(crop.shape[:2], np.uint8)
    region[18:22, 18:22] = 255
    ink = np.zeros_like(region)
    calls = []

    def erase(img, mask, ink_mask, line_h, seed, keep=None):
        calls.append(img.shape)
        if len(calls) == 1:
            raise ComplexBackground("not enough clean background around the text to copy from")
        return img.copy()

    monkeypatch.setattr(inpaint, "erase", erase)
    repaired = raster_edit._erase_with_context(page, crop, region, ink, 8.0, 7, None, (40, 40), 100.0, False)

    assert len(calls) == 2
    assert calls[1][0] > calls[0][0] and calls[1][1] > calls[0][1]
    assert repaired.shape == crop.shape
    assert np.array_equal(repaired, crop)


def test_raster_retry_preserves_complex_background_refusal(monkeypatch):
    page = np.full((120, 120, 3), 232, np.uint8)
    crop = page[40:80, 40:80].copy()
    region = np.zeros(crop.shape[:2], np.uint8)
    region[18:22, 18:22] = 255
    ink = np.zeros_like(region)
    calls = []

    def erase(img, mask, ink_mask, line_h, seed, keep=None):
        calls.append(img.shape)
        raise ComplexBackground("the background is textured and cannot be continued across the text")

    monkeypatch.setattr(inpaint, "erase", erase)
    with pytest.raises(ComplexBackground, match="cannot be continued"):
        raster_edit._erase_with_context(page, crop, region, ink, 8.0, 7, None, (40, 40), 100.0, False)

    assert len(calls) == 1
