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
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np
import onnxruntime as ort

ALLOWED_PROVIDERS = ("CoreMLExecutionProvider", "CPUExecutionProvider")
REC_H, REC_MIN_W = 48, 320
CTC_STRIDE = 8  # input pixels per output frame (48x320 -> 40 frames)
# Punctuation whose per-frame probabilities are kept with each result: the
# pipeline restores marks the greedy decode dropped (see pipeline.restore_punct).
PUNCT_CLASSES = ("、", "。", "，", ",")  # CJK marks first (pipeline.CJK_PUNCT), then the ASCII comma


RIVALS, RIVAL_MIN_P = 5, 0.001  # other characters kept for each one read (``choose``)


@dataclass(frozen=True)
class RecChar:
    char: str
    confidence: float
    x0: float  # approximate horizontal extent in input-image pixels (from CTC frames)
    x1: float
    rivals: tuple[tuple[str, float], ...] = ()  # what else the model saw there: (character, probability), best first


@dataclass(frozen=True)
class RecResult:
    text: str
    confidence: float  # mean of character confidences
    chars: tuple[RecChar, ...]
    # CTC frames of each character (start, end) and, per frame, the
    # probabilities of PUNCT_CLASSES; empty for results not from a decode
    frames: tuple[tuple[int, int], ...] = ()
    punct: np.ndarray | None = field(default=None, compare=False, repr=False)
    scale: float = 1.0  # input pixels per resized pixel
    lead: float = 0.0  # input pixels of margin before the picture itself

    def at(self, frame: float) -> float:
        """Where a frame starts in the picture (pixels from its left)."""
        return max(0.0, frame * CTC_STRIDE * self.scale - self.lead)


def _cache_key(model: Path) -> str:
    """What a model prepared on this computer depends on: the model file, this ONNX
    Runtime, and the processor (an optimised model may use its instruction set)."""
    import hashlib
    import os
    import platform

    st = model.stat()
    parts = (model.name, st.st_size, st.st_mtime_ns, ort.__version__, platform.machine(), platform.processor(),
             os.cpu_count())
    return hashlib.sha1(repr(parts).encode()).hexdigest()[:16]


def _session(model: Path, providers: list[str] | None, threads: int | None,
             cache: Path | None = None) -> ort.InferenceSession:
    """``cache``: a folder where what loading a model prepares is kept for the next
    launch: the optimised graph (CPU only) or Core ML's compiled model."""
    providers = providers or ["CPUExecutionProvider"]
    bad = [p for p in providers if p not in ALLOWED_PROVIDERS]
    if bad:
        raise ValueError(f"execution provider not allowed (offline only): {bad}")
    if cache is not None:
        try:
            return _cached_session(model, providers, threads, cache)
        except Exception:  # noqa: BLE001 - a cache is only a shortcut: load the model as it is
            pass
    return ort.InferenceSession(str(model), _options(threads), providers=providers)


def _cached_session(model: Path, providers: list[str], threads: int | None, cache: Path) -> ort.InferenceSession:
    import os
    import uuid

    key = _cache_key(model)
    if "CoreMLExecutionProvider" in providers:
        # Core ML compiles the model on every launch (0.6 s for the recogniser on an M1);
        # it keeps the compiled model in this folder
        d = cache / "coreml" / f"{model.stem}-{key}"
        d.mkdir(parents=True, exist_ok=True)
        _prune(cache / "coreml", model.stem, d.name)
        prov = [("CoreMLExecutionProvider", {"ModelCacheDirectory": str(d)}) if p == "CoreMLExecutionProvider" else p
                for p in providers]
        return ort.InferenceSession(str(model), _options(threads), providers=prov)
    # CPU only: the graph as optimised for this computer, loaded without optimising again
    cache.mkdir(parents=True, exist_ok=True)
    done = cache / f"{model.stem}-{key}.onnx"
    if done.is_file():
        try:
            return ort.InferenceSession(str(done), _options(threads, optimise=False), providers=providers)
        except Exception:  # noqa: BLE001 - a damaged copy: made again below
            done.unlink(missing_ok=True)
    tmp = cache / f".{model.stem}-{uuid.uuid4().hex}.tmp"
    so = _options(threads)
    so.optimized_model_filepath = str(tmp)
    try:
        sess = ort.InferenceSession(str(model), so, providers=providers)
        if tmp.is_file():
            os.replace(tmp, done)  # whole or not at all: another process may be making it too
            _prune(cache, model.stem, done.name)
        return sess
    finally:
        tmp.unlink(missing_ok=True)


def _prune(folder: Path, stem: str, keep: str) -> None:
    """Remove what was prepared for another version of a model (or of ONNX Runtime)."""
    import shutil

    for p in folder.glob(f"{stem}-*"):
        if p.name != keep:
            shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink(missing_ok=True)


def _options(threads: int | None, optimise: bool = True) -> ort.SessionOptions:
    so = ort.SessionOptions()
    so.graph_optimization_level = (ort.GraphOptimizationLevel.ORT_ENABLE_ALL if optimise
                                   else ort.GraphOptimizationLevel.ORT_DISABLE_ALL)
    if threads:
        so.intra_op_num_threads = threads
    so.log_severity_level = 3
    # A quarter of the server recogniser's weights are denormal (below 1.2e-38).
    # Intel CPUs compute with those many times slower (an i5-7600K took 2 to 4 s
    # for a short line, Apple silicon 0.03 s): take them as zero.
    # ONNX Runtime sets this for the calling thread with the first session of a
    # process only, so every session asks for it.
    so.add_session_config_entry("session.set_denormal_as_zero", "1")
    return so


class PpOcrRecognizer:
    def __init__(self, model: str | Path, dictionary: str | Path,
                 providers: list[str] | None = None, threads: int | None = None, cache: Path | None = None):
        self.sess = _session(Path(model), providers, threads, cache)
        self.input_name = self.sess.get_inputs()[0].name
        chars = Path(dictionary).read_text("utf-8").split("\n")
        if chars and chars[-1] == "":
            chars = chars[:-1]
        self.classes = ["<blank>"] + chars + [" "]
        self._punct_ids = [self.classes.index(c) for c in PUNCT_CLASSES]

    # ------------------------------------------------------------ preprocessing

    @staticmethod
    def _framed(img: np.ndarray, margin: float) -> tuple[np.ndarray, int]:
        """The picture of a line in a frame of its paper, and how wide that is."""
        m = round(margin * img.shape[0])
        if not m:
            return img, 0
        paper = np.median(img.reshape(img.shape[0] * img.shape[1], -1), axis=0).tolist()  # ink is the lesser part
        return cv2.copyMakeBorder(img, m, m, m, m, cv2.BORDER_CONSTANT, value=paper), m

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

    def _decode(self, probs: np.ndarray, back_scale: float, lead: float = 0.0, width: float = math.inf) -> RecResult:
        idx = probs.argmax(-1)
        conf = probs.max(-1)
        out: list[RecChar] = []
        frames: list[tuple[int, int]] = []
        prev = 0
        start = 0
        for t, k in enumerate(list(idx) + [0]):
            if k != prev:
                if prev != 0:
                    out.append(RecChar(self.classes[prev], float(conf[start:t].mean()),
                                       min(width, max(0.0, start * CTC_STRIDE * back_scale - lead)),
                                       min(width, max(0.0, t * CTC_STRIDE * back_scale - lead)),
                                       self._rivals(probs[start:t], prev)))
                    frames.append((start, t))
                start = t
            prev = k
        text = "".join(c.char for c in out)
        mean = float(np.mean([c.confidence for c in out])) if out else 0.0
        return RecResult(text, mean, tuple(out), tuple(frames), probs[:, self._punct_ids].copy(), back_scale, lead)

    def _rivals(self, probs: np.ndarray, chosen: int) -> tuple[tuple[str, float], ...]:
        """The other characters the frames of one character could be."""
        p = probs.max(0)
        p[[0, chosen]] = 0.0  # (``max`` made a copy)
        ids = np.flatnonzero(p >= RIVAL_MIN_P)
        ids = ids[np.argsort(-p[ids])][:RIVALS]
        return tuple((self.classes[i], round(float(p[i]), 4)) for i in ids)

    # ------------------------------------------------------------ public API

    def recognize(self, img: np.ndarray) -> RecResult:
        """Recognise one text-line crop (BGR or grayscale uint8)."""
        return self.recognize_batch([img])[0]

    def recognize_batch(self, imgs: list[np.ndarray], margin: float = 0.0) -> list[RecResult]:
        """Recognise several crops, one at a time and each at its own width. Eight
        lines in one tensor, padded to the widest, took 2 to 3 times as long on
        the CPU (the only provider on Windows), as long on Core ML, and needed
        0.5 to 1.5 GB more memory; the text read is the same. ``margin``: of the line's
        height, of plain paper put around each."""
        out = []
        for im in imgs:
            framed, lead = self._framed(im, margin)
            x, scale = self._prepare(framed, self._target_w([framed]))
            out.append(self._decode(self.sess.run(None, {self.input_name: x[None]})[0][0], scale, lead, im.shape[1]))
        return out


class PpOcrDetector:
    """Raw DB text-detection probability map (post-processing not part of Spike C)."""

    def __init__(self, model: str | Path, providers: list[str] | None = None, threads: int | None = None,
                 limit_side: int = 960, cache: Path | None = None):
        self.sess = _session(Path(model), providers, threads, cache)
        self.input_name = self.sess.get_inputs()[0].name
        self.limit_side = limit_side

    def prob_map(self, img: np.ndarray) -> np.ndarray:
        h, w = img.shape[:2]
        s = min(1.0, self.limit_side / max(h, w))
        nh, nw = max(32, round(h * s / 32) * 32), max(32, round(w * s / 32) * 32)
        x = cv2.resize(img, (nw, nh)).astype(np.float32) / 255.0
        x = (x - np.array([0.485, 0.456, 0.406], np.float32)) / np.array([0.229, 0.224, 0.225], np.float32)
        # A whole page needs about 1 GB for a moment: give it back afterwards, or
        # the worker would hold it for as long as the app is open.
        opts = ort.RunOptions()
        opts.add_run_config_entry("memory.enable_memory_arena_shrinkage", "cpu:0")
        return self.sess.run(None, {self.input_name: x.transpose(2, 0, 1)[None]}, opts)[0][0, 0]
