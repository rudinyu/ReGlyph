"""Spike C: PP-OCRv5 ONNX recogniser keeps Traditional and Simplified glyphs as seen."""

from __future__ import annotations

import os
from pathlib import Path

import cv2
import numpy as np
import pytest

from reglyph_core.ocr.ppocr_onnx import PpOcrRecognizer

MODELS = Path(__file__).resolve().parents[2] / "models"
FONTS = Path(os.environ.get("REGLYPH_TEST_FONT_DIR", Path.home() / "Library" / "Fonts"))
MODEL = MODELS / "PP-OCRv5_server_rec.onnx"
DICT = MODELS / "PP-OCRv5_server_rec.dict.txt"

pytestmark = pytest.mark.skipif(not MODEL.exists() or not DICT.exists(),
                                reason="run tools/convert_models/convert.py first")


@pytest.fixture(scope="module")
def rec():
    return PpOcrRecognizer(MODEL, DICT)


def line_image(text: str, font: str, px: int = 44) -> np.ndarray:
    from PIL import Image, ImageDraw, ImageFont

    path = FONTS / font
    if not path.exists():
        pytest.skip(f"font {font} not installed")
    f = ImageFont.truetype(str(path), px)
    l, t, r, b = f.getbbox(text)
    im = Image.new("RGB", (r - l + 20, b - t + 20), "white")
    ImageDraw.Draw(im).text((10 - l, 10 - t), text, font=f, fill="black")
    return cv2.cvtColor(np.asarray(im), cv2.COLOR_RGB2BGR)


@pytest.mark.parametrize("text,font", [
    ("臺灣資料處理說明：發票號碼12,345.67元", "SourceHanSansTC-Regular.otf"),
    ("台湾资料处理说明：发票号码12,345.67元", "SourceHanSansSC-Regular.otf"),
    ("鐵路車站與郵遞區號", "TW-Sung-98_1.ttf"),
])
def test_recognises_line_without_script_conversion(rec, text, font):
    r = rec.recognize(line_image(text, font))
    assert r.text.replace(" ", "") == text
    assert r.confidence > 0.9


def test_char_extents_are_ordered_and_inside_image(rec):
    img = line_image("合計金額12,345", "SourceHanSansTC-Regular.otf")
    r = rec.recognize(img)
    xs = [(c.x0, c.x1) for c in r.chars]
    assert all(a < b for a, b in xs)
    assert all(xs[i][0] <= xs[i + 1][0] for i in range(len(xs) - 1))
    assert xs[-1][1] <= img.shape[1] + 1


def test_grayscale_and_batch_match_single(rec):
    a = line_image("營業收入", "SourceHanSansTC-Regular.otf")
    b = line_image("一二三四五六七八九十百千萬", "SourceHanSansTC-Regular.otf")
    single = [rec.recognize(a).text, rec.recognize(b).text]
    assert [r.text for r in rec.recognize_batch([a, b])] == single
    assert rec.recognize(cv2.cvtColor(a, cv2.COLOR_BGR2GRAY)).text == single[0]


def test_cloud_execution_provider_is_refused():
    with pytest.raises(ValueError, match="offline"):
        PpOcrRecognizer(MODEL, DICT, providers=["AzureExecutionProvider"])
