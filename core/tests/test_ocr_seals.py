"""OCR reads the text under red or blue seals; the seal's own text is not read.

Only the OCR input changes: the document is untouched, and image edits under
a seal stay refused (test_raster_phase6.test_text_under_a_seal_is_not_changed).
"""

from __future__ import annotations

import os
from pathlib import Path

import cv2
import numpy as np
import pytest

from reglyph_core.ocr import seals
from reglyph_core.ocr.models import find_models
from reglyph_core.render.text_renderer import FaceRef, RenderParams, composite, render

FONTS = Path(os.environ.get("REGLYPH_TEST_FONT_DIR", Path.home() / "Library" / "Fonts"))
SANS = FONTS / "SourceHanSansTC-Regular.otf"
pytestmark = pytest.mark.skipif(find_models() is None or not SANS.exists(), reason="models or test fonts missing")

LINES = ["合計金額 NT$ 12,345.67 元", "統一編號 53712849", "日期 2026年11月28日", "報價有效期限 30 天"]
RED, BLUE = (50, 50, 215), (190, 80, 40)  # BGR


def page(color=None, shape: str = "round", alpha: float = 0.7) -> np.ndarray:
    """Four lines of a quote; a seal (ring or frame, company name, 發票專用章)
    printed over the tax ID line like ink (multiplied)."""
    img = np.full((420, 1200, 3), (238, 240, 242), np.uint8)
    p = RenderParams(FaceRef(str(SANS)), 40, color=(35, 30, 30))
    for i, t in enumerate(LINES):
        img = composite(img, render(t, p), p, (60.3, 80.5 + i * 90))
    if color is None:
        return img
    s = img.copy()
    if shape == "round":
        cv2.circle(s, (430, 165), 105, color, 7)
        cv2.circle(s, (430, 165), 88, color, 2)
    else:
        cv2.rectangle(s, (320, 70), (545, 260), color, 6)
    pr = RenderParams(FaceRef(str(SANS)), 34, color=color)
    s = composite(s, render("穎滿興業", pr), pr, (362.0, 150.0))
    s = composite(s, render("發票專用章", pr), pr, (345.0, 205.0))
    mask = np.any(s != img, axis=2)
    out = img.astype(np.float32) * np.where(mask[..., None], (1 - alpha) + alpha * s.astype(np.float32) / 255, 1.0)
    return np.clip(out, 0, 255).astype(np.uint8)


@pytest.fixture(scope="module")
def pipe():
    from reglyph_core.ocr.pipeline import OcrPipeline

    return OcrPipeline(find_models())


def texts(lines) -> list[str]:
    return [ln.text.replace(" ", "") for ln in lines]  # spaces between scripts are layout, not text


@pytest.mark.parametrize("color,shape", [(RED, "round"), (BLUE, "round"), (RED, "square")])
def test_text_under_a_seal_is_read(pipe, color, shape):
    img = page(color, shape)
    assert texts(pipe.run(img)) == texts(pipe.run(page()))  # as if there were no seal
    found = seals.find(img)
    assert found and all(s.color == ("red" if color == RED else "blue") for s, _ in found)


def test_without_the_filter_the_seal_spoils_the_line(pipe):
    """The reason for the filter: read as is, the seal's characters run into
    the tax ID line and hide its last digits."""
    img = page(RED)
    raw = texts(pipe.recognize_quads(img, pipe.detect(img)))
    assert "統一編號53712849" not in raw


def test_coloured_text_that_is_not_a_seal_is_left_alone():
    img = np.full((800, 1200, 3), 240, np.uint8)
    big = RenderParams(FaceRef(str(SANS)), 150, color=RED)
    img = composite(img, render("報價", big), big, (100.0, 250.0))
    small = RenderParams(FaceRef(str(SANS)), 60, color=BLUE)
    img = composite(img, render("已付款", small), small, (700.0, 500.0))
    out, found = seals.see_through(img)
    assert found == [] and out is img


def test_the_document_is_not_changed(pipe):
    img = page(RED)
    before = img.copy()
    pipe.run(img)
    assert np.array_equal(img, before)


def test_the_app_reads_through_a_seal(tmp_path):
    """The app's own path (session.open, ocr.page in the OCR worker)."""
    from .test_raster_phase6 import write_png
    from .test_rpc import Client

    png = write_png(tmp_path / "quote.png", page(RED))
    c = Client(tmp_path / "cache")
    try:
        c.wait(lambda m: m.get("method") == "core.ready")
        doc = c.call("session.open", path=str(png))["result"]["doc_id"]
        lines = c.call("ocr.page", doc_id=doc, page=0, timeout=180)["result"]["lines"]
        got = [ln["text"].replace(" ", "") for ln in lines]
        assert "統一編號53712849" in got and not any("專用章" in t for t in got)
        assert png.read_bytes() == write_png(tmp_path / "again.png", page(RED)).read_bytes()  # file untouched
    finally:
        c.close()
