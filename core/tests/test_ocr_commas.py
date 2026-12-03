"""Thousands separators: commas the recogniser dropped on textured paper are
put back (flagged), a full-width comma inside a number is written as ",",
and numbers without separators (phone numbers, IDs) get none."""

from __future__ import annotations

import numpy as np
import pytest

from reglyph_core.ocr.models import find_models
from reglyph_core.render.text_renderer import FaceRef, RenderParams, composite, render

from .test_raster_phase6 import SANS, _paper

pytestmark = pytest.mark.skipif(find_models() is None or not SANS.exists(), reason="models or test fonts missing")

LINES = ["合計金額 NT$ 12,345.67 元", "總計 NT$ 14,212.95 元", "訂金 NT$ 5,000.00 元", "尾款 NT$ 9,212.95 元",
         "數量 12345 件", "金額 1,234,567 元", "第1，2條 共 3，4 項", "電話 89525545 編號 20261203"]


@pytest.fixture(scope="module")
def pipe():
    from reglyph_core.ocr.pipeline import OcrPipeline

    return OcrPipeline(find_models())


def _read(pipe, kind):
    bg = np.full((900, 1500, 3), (232, 236, 240), np.uint8) if kind == "plain" else _paper(kind, H=900, W=1500)
    p = RenderParams(FaceRef(str(SANS)), 46, color=(40, 35, 30))
    img = bg
    for i, t in enumerate(LINES):
        img = composite(img, render(t, p), p, (90.3, 110.6 + i * 95))
    return pipe.run(img)


def _numbers(text: str) -> list[str]:
    import re

    return re.findall(r"[0-9][0-9,，.]*[0-9]", text)


@pytest.mark.parametrize("kind", ["plain", "fibres", "blotches", "weave"])
def test_thousands_commas_are_read(pipe, kind):
    got = [n for ln in _read(pipe, kind) for n in _numbers(ln.text)]
    want = [n for t in LINES for n in _numbers(t)]
    assert got == want


def test_a_restored_comma_is_flagged(pipe):
    from reglyph_core.ocr.pipeline import FLAG_PUNCT

    lines = _read(pipe, "fibres")
    restored = [c for ln in lines for c in ln.chars if c.char == "," and FLAG_PUNCT in c.flags]
    assert restored  # put back, and shown to the user as a correction
    assert all(c.confidence <= 0.79 for c in restored)
