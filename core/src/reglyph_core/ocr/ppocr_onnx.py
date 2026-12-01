"""PP-OCRv5 text-line recogniser (and raw detector) on ONNX Runtime.

The recogniser outputs the glyphs it sees: Traditional stays Traditional and
Simplified stays Simplified (the model's dictionary holds both). No script
conversion happens here; OpenCC is opt-in elsewhere.

Preprocessing and CTC decoding follow PaddleOCR / PaddleX for PP-OCRv5:
BGR input, resize to height 48 keeping aspect ratio (min width 320), scale to
[-1, 1], right-pad with zeros; CTC classes = [blank] + dictionary + [space].

Only CPU and Core ML execution providers are allowed: ONNX Runtime also ships
an Azure provider that calls a cloud endpoint, which ReGlyph must never use.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
import onnxruntime as ort

ALLOWED_PROVIDERS = ("CoreMLExecutionProvider", "CPUExecutionProvider")
REC_H, REC_MIN_W = 48, 320
CTC_STRIDE = 8  # input pixels per output frame (48x320 -> 40 frames)


@dataclass(frozen=True)
class RecChar:
    char: str
    confidence: float
    x0: float  # approximate horizontal extent in input-image pixels (from CTC frames)
    x1: float


@dataclass(frozen=True)
class RecResult:
    text: str
    confidence: float  # mean of character confidences
    chars: tuple[RecChar, ...]


def _session(model: Path, providers: list[str] | None, threads: int | None) -> ort.InferenceSession:
    providers = providers or ["CPUExecutionProvider"]
    bad = [p for p in providers if p not in ALLOWED_PROVIDERS]
    if bad:
        raise ValueError(f"execution provider not allowed (offline only): {bad}")
    so = ort.SessionOptions()
    so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    if threads:
        so.intra_op_num_threads = threads
    so.log_severity_level = 3
    return ort.InferenceSession(str(model), so, providers=providers)


class PpOcrRecognizer:
    def __init__(self, model: str | Path, dictionary: str | Path,
                 providers: list[str] | None = None, threads: int | None = None):
        self.sess = _session(Path(model), providers, threads)
        self.input_name = self.sess.get_inputs()[0].name
        chars = Path(dictionary).read_text("utf-8").split("\n")
        if chars and chars[-1] == "":
            chars = chars[:-1]
        self.classes = ["<blank>"] + chars + [" "]

    # ------------------------------------------------------------ preprocessing

    @staticmethod
    def _prepare(img: np.ndarray, target_w: int) -> tuple[np.ndarray, float]:
        if img.ndim == 2:
            img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
        h, w = img.shape[:2]
        resized_w = min(target_w, math.ceil(REC_H * w / h))
        x = cv2.resize(img, (resized_w, REC_H), interpolation=cv2.INTER_LINEAR).astype(np.float32)
        x = (x / 255.0 - 0.5) / 0.5
        out = np.zeros((3, REC_H, target_w), np.float32)
        out[:, :, :resized_w] = x.transpose(2, 0, 1)
        return out, w / resized_w  # scale from resized pixels back to input pixels

    @staticmethod
    def _target_w(imgs: list[np.ndarray]) -> int:
        ratio = max(REC_MIN_W / REC_H, *(im.shape[1] / im.shape[0] for im in imgs))
        return int(math.ceil(REC_H * ratio / CTC_STRIDE) * CTC_STRIDE)

    # ------------------------------------------------------------ decoding

    def _decode(self, probs: np.ndarray, back_scale: float) -> RecResult:
        idx = probs.argmax(-1)
        conf = probs.max(-1)
        out: list[RecChar] = []
        prev = 0
        start = 0
        for t, k in enumerate(idx):
            if k != prev:
                if prev != 0:
                    seg = conf[start:t]
                    out.append(RecChar(self.classes[prev], float(seg.mean()),
                                       start * CTC_STRIDE * back_scale, t * CTC_STRIDE * back_scale))
                start = t
            prev = k
        if prev != 0:
            seg = conf[start:]
            out.append(RecChar(self.classes[prev], float(seg.mean()),
                               start * CTC_STRIDE * back_scale, len(idx) * CTC_STRIDE * back_scale))
        text = "".join(c.char for c in out)
        mean = float(np.mean([c.confidence for c in out])) if out else 0.0
        return RecResult(text, mean, tuple(out))

    # ------------------------------------------------------------ public API

    def recognize(self, img: np.ndarray) -> RecResult:
        """Recognise one text-line crop (BGR or grayscale uint8)."""
        return self.recognize_batch([img])[0]

    def recognize_batch(self, imgs: list[np.ndarray]) -> list[RecResult]:
        tw = self._target_w(imgs)
        prepped = [self._prepare(im, tw) for im in imgs]
        x = np.stack([p[0] for p in prepped])
        probs = self.sess.run(None, {self.input_name: x})[0]
        return [self._decode(probs[i], prepped[i][1]) for i in range(len(imgs))]


class PpOcrDetector:
    """Raw DB text-detection probability map (post-processing not part of Spike C)."""

    def __init__(self, model: str | Path, providers: list[str] | None = None, threads: int | None = None,
                 limit_side: int = 960):
        self.sess = _session(Path(model), providers, threads)
        self.input_name = self.sess.get_inputs()[0].name
        self.limit_side = limit_side

    def prob_map(self, img: np.ndarray) -> np.ndarray:
        h, w = img.shape[:2]
        s = min(1.0, self.limit_side / max(h, w))
        nh, nw = max(32, round(h * s / 32) * 32), max(32, round(w * s / 32) * 32)
        x = cv2.resize(img, (nw, nh)).astype(np.float32) / 255.0
        x = (x - np.array([0.485, 0.456, 0.406], np.float32)) / np.array([0.229, 0.224, 0.225], np.float32)
        return self.sess.run(None, {self.input_name: x.transpose(2, 0, 1)[None]})[0][0, 0]
