"""Layout analysis (ADR 0015): where a page has pictures, seals, charts and tables.

PP-DocLayout (Apache-2.0) converted to ONNX by tools/convert_models. It groups the
ink that is left of a rebuilt scan: the parts of one photo, chart or seal become one
object. The model ships with the macOS app; on Windows it is a separate download
(the layout plugin), and without it the objects are found by OpenCV alone.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

# regions whose ink belongs together as one object
PICTURE_LABELS = frozenset({"image", "seal", "chart", "header_image", "footer_image"})
MIN_SCORE = 0.5  # the model's own draw threshold
MAX_SHARE = 0.4  # a "picture" covering more of the page is the scan itself (a fax read as one image)


@dataclass(frozen=True)
class Region:
    label: str
    score: float
    box: tuple[int, int, int, int]  # pixels of the image given


class LayoutModel:
    def __init__(self, path: Path, labels: list[str], size: tuple[int, int], normalise: bool, im_shape: bool):
        import onnxruntime as ort

        self.labels, self.size, self.normalise, self.im_shape = labels, size, normalise, im_shape
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = max(1, min(4, (os.cpu_count() or 2) - 1))
        self.session = ort.InferenceSession(str(path), opts, providers=["CPUExecutionProvider"])

    def regions(self, bgr: np.ndarray) -> list[Region]:
        h, w = bgr.shape[:2]
        th, tw = self.size
        x = cv2.resize(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB), (tw, th), interpolation=cv2.INTER_CUBIC)
        x = x.astype(np.float32) / 255
        if self.normalise:
            x = (x - np.array([0.485, 0.456, 0.406], np.float32)) / np.array([0.229, 0.224, 0.225], np.float32)
        feed = {"image": x.transpose(2, 0, 1)[None], "scale_factor": np.array([[th / h, tw / w]], np.float32)}
        if self.im_shape:
            feed["im_shape"] = np.array([[th, tw]], np.float32)
        boxes = self.session.run(None, feed)[0]
        out = []
        for cls, score, x0, y0, x1, y1 in boxes:
            k = int(cls)
            if score < MIN_SCORE or not 0 <= k < len(self.labels):
                continue
            out.append(Region(self.labels[k], float(score), (max(0, int(x0)), max(0, int(y0)),
                                                              min(w, int(round(x1))), min(h, int(round(y1))))))
        return out


def picture_boxes(model: LayoutModel, bgr: np.ndarray) -> list[tuple[int, int, int, int]]:
    """The boxes of the pictures, seals and charts of a page whose ink goes together."""
    h, w = bgr.shape[:2]
    return [r.box for r in model.regions(bgr) if r.label in PICTURE_LABELS
            and (r.box[2] - r.box[0]) * (r.box[3] - r.box[1]) <= MAX_SHARE * w * h]


@lru_cache(maxsize=4)
def _load(folder: str) -> LayoutModel | None:
    try:
        spec = json.loads((Path(folder) / "layout.json").read_text("utf-8"))
        path = Path(folder) / spec["onnx"]
        if not path.is_file():
            return None
        return LayoutModel(path, spec["labels"], tuple(spec["size"]), spec["normalise"], spec["im_shape"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def find_layout(plugin_dir: Path | None = None) -> LayoutModel | None:
    """The layout model: the app's own (macOS), else the layout plugin's (Windows), or None.
    ``REGLYPH_LAYOUT=0`` turns it off."""
    if os.environ.get("REGLYPH_LAYOUT", "1") == "0":
        return None
    from .models import model_dirs

    for d in [*model_dirs(), *([plugin_dir] if plugin_dir else [])]:
        m = _load(str(d))
        if m is not None:
            return m
    return None
