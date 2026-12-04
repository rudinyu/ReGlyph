"""Where the OCR models are and which execution provider to use.

Search order: ``REGLYPH_MODEL_DIR`` (if set, the only place), otherwise the packaged
sidecar's ``models`` folder, then ``models/`` in the source tree. The default pair (plan section 5,
Spike C) is the mobile detector and the server recogniser.

Execution provider: Core ML for the server recogniser on macOS (about 2.5x
faster; matched CPU on 64 of 65 lines of a dense test page, the difference
being one space), CPU elsewhere. ``REGLYPH_OCR_PROVIDER=cpu`` forces CPU.
Only CPU and Core ML are ever allowed (ppocr_onnx refuses anything else).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from .pipeline import OcrModels

DET = "PP-OCRv5_mobile_det.onnx"
REC = "PP-OCRv5_server_rec.onnx"
DICT = "PP-OCRv5_server_rec.dict.txt"


def model_dirs() -> list[Path]:
    if os.environ.get("REGLYPH_MODEL_DIR"):  # explicit: the only place to look
        return [Path(os.environ["REGLYPH_MODEL_DIR"])]
    dirs = []
    if os.environ.get("REGLYPH_BUNDLE_DIR"):  # a packaged folder that is not "frozen" (ADR 0005)
        dirs.append(Path(os.environ["REGLYPH_BUNDLE_DIR"]) / "models")
    if getattr(sys, "frozen", False):
        dirs.append(Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent)) / "models")
    dirs.append(Path(__file__).resolve().parents[4] / "models")
    return dirs


def rec_providers() -> list[str]:
    if os.environ.get("REGLYPH_OCR_PROVIDER", "").lower() == "cpu" or sys.platform != "darwin":
        return ["CPUExecutionProvider"]
    return ["CoreMLExecutionProvider", "CPUExecutionProvider"]


def find_models() -> OcrModels | None:
    for d in model_dirs():
        if (d / DET).is_file() and (d / REC).is_file() and (d / DICT).is_file():
            return OcrModels(d / DET, d / REC, d / DICT, rec_providers())
    return None
