"""Where the OCR models are and which execution provider to use.

Search order: ``REGLYPH_MODEL_DIR`` (if set, the only place), otherwise the packaged
sidecar's ``models`` folder, then ``models/`` in the source tree. The default pair (plan section 5,
Spike C) is the mobile detector and the server recogniser.

Execution provider: Core ML for the server recogniser on macOS (about 2.5x
faster; matched CPU on 64 of 65 lines of a dense test page, the difference
being one space), CPU elsewhere. ``REGLYPH_OCR_PROVIDER=cpu`` forces CPU.
Only CPU and Core ML are ever allowed (ppocr_onnx refuses anything else).

Recogniser: the server one, except on a computer without AVX2 when the mobile one
is there (the Windows build brings it): on an Intel Core i5 of 2010 the server one
took 1.6 s a line, the mobile one 0.3 s; both meet every quality target, the mobile
one a little behind on Simplified Chinese and 150 dpi scans. Both read with the same
dictionary. ``REGLYPH_OCR_REC=server`` or ``mobile`` overrides the choice.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from .pipeline import OcrModels

DET = "PP-OCRv5_mobile_det.onnx"
REC = "PP-OCRv5_server_rec.onnx"
MOBILE_REC = "PP-OCRv5_mobile_rec.onnx"
DICT = "PP-OCRv5_server_rec.dict.txt"  # the mobile recogniser's is the same file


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


def rec_name(d: Path) -> str:
    choice = os.environ.get("REGLYPH_OCR_REC", "").strip().lower()
    if choice == "mobile" or (choice != "server" and (d / MOBILE_REC).is_file()):
        from .machine import has_avx2

        if choice == "mobile" or has_avx2() is False:
            return MOBILE_REC
    return REC


def find_models() -> OcrModels | None:
    for d in model_dirs():
        rec = rec_name(d)
        if (d / DET).is_file() and (d / rec).is_file() and (d / DICT).is_file():
            return OcrModels(d / DET, d / rec, d / DICT, rec_providers())
    return None
