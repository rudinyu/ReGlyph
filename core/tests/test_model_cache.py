"""What loading a model prepares is kept for the next launch, and changes nothing read."""

from __future__ import annotations

import numpy as np
import pytest

from reglyph_core.ocr.models import find_models
from reglyph_core.ocr.ppocr_onnx import PpOcrDetector

MODELS = find_models()
pytestmark = pytest.mark.skipif(MODELS is None, reason="OCR models not installed")


def _img():
    rng = np.random.default_rng(7)
    img = np.full((240, 640, 3), 255, np.uint8)
    img[60:90, 40:600] = rng.integers(0, 90, (30, 560, 3), dtype=np.uint8)
    return img


def test_the_cpu_graph_is_kept_reused_and_reads_the_same(tmp_path):
    plain = PpOcrDetector(MODELS.det, ["CPUExecutionProvider"]).prob_map(_img())
    made = PpOcrDetector(MODELS.det, ["CPUExecutionProvider"], cache=tmp_path).prob_map(_img())
    kept = list(tmp_path.glob("*.onnx"))
    assert len(kept) == 1 and not list(tmp_path.glob(".*.tmp"))
    stamp = kept[0].stat().st_mtime_ns
    again = PpOcrDetector(MODELS.det, ["CPUExecutionProvider"], cache=tmp_path).prob_map(_img())
    assert kept[0].stat().st_mtime_ns == stamp  # reused, not made again
    assert np.allclose(plain, made, atol=1e-5) and np.allclose(plain, again, atol=1e-5)


def test_a_damaged_copy_is_made_again(tmp_path):
    PpOcrDetector(MODELS.det, ["CPUExecutionProvider"], cache=tmp_path)
    kept = next(tmp_path.glob("*.onnx"))
    kept.write_bytes(b"not a model")
    out = PpOcrDetector(MODELS.det, ["CPUExecutionProvider"], cache=tmp_path).prob_map(_img())
    assert kept.stat().st_size > 1000 and out.size


def test_an_unusable_cache_folder_only_loses_the_shortcut(tmp_path):
    blocked = tmp_path / "file"
    blocked.write_text("a file where the folder would be")
    out = PpOcrDetector(MODELS.det, ["CPUExecutionProvider"], cache=blocked / "models").prob_map(_img())
    assert out.size
