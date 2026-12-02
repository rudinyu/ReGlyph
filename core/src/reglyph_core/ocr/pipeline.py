"""PP-OCRv5 detection + recognition pipeline (architecture plan section 5, phase 3).

Image in (BGR uint8), text lines out: each line has a quadrilateral, text,
confidence and per-character quads and confidences, all in input-image
pixels. Mapping to PDF user space happens in the caller.

Detection post-processing follows PaddleOCR's DBPostProcess (bitmap at
``thresh``, contour -> minimum-area box, mean-probability score, unclip by
``area * ratio / perimeter``). The unclip is applied to the minimum-area box
instead of the raw contour, which avoids a polygon-offset dependency and is
equivalent for the near-rectangular boxes of horizontal text lines.

Horizontal text only: crops taller than 1.5x their width (vertical text) are
returned with ``orientation=90`` and not recognised (plan section 12: vertical
text is a version-2 feature).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

from .ppocr_onnx import PpOcrDetector, PpOcrRecognizer

Point = tuple[float, float]
Quad = tuple[Point, Point, Point, Point]  # top-left, top-right, bottom-right, bottom-left


@dataclass(frozen=True)
class OcrChar:
    char: str
    quad: Quad
    confidence: float
    flags: tuple[str, ...] = ()  # e.g. ("cross_script",)
    alternatives: tuple[str, ...] = ()


@dataclass(frozen=True)
class OcrLine:
    text: str
    quad: Quad
    confidence: float
    chars: tuple[OcrChar, ...]
    orientation: int = 0  # 0 = horizontal; 90 = vertical (not recognised yet)
    reading_order: int = 0


@dataclass
class DetParams:
    thresh: float = 0.3
    box_thresh: float = 0.6
    unclip_ratio: float = 1.5
    min_size: float = 3.0
    max_candidates: int = 1000
    max_side: int = 2560  # long side the detector sees; small text needs resolution
    min_line_conf: float = 0.3


# ---------------------------------------------------------------- detection


def _order(pts: np.ndarray) -> np.ndarray:
    """Order 4 points as top-left, top-right, bottom-right, bottom-left."""
    pts = pts[np.argsort(pts[:, 0])]
    left, right = pts[:2], pts[2:]
    tl, bl = left[np.argsort(left[:, 1])]
    tr, br = right[np.argsort(right[:, 1])]
    return np.array([tl, tr, br, bl], np.float32)


def _box_score(prob: np.ndarray, box: np.ndarray) -> float:
    h, w = prob.shape
    xs, ys = box[:, 0], box[:, 1]
    x0, x1 = int(np.clip(np.floor(xs.min()), 0, w - 1)), int(np.clip(np.ceil(xs.max()), 0, w - 1))
    y0, y1 = int(np.clip(np.floor(ys.min()), 0, h - 1)), int(np.clip(np.ceil(ys.max()), 0, h - 1))
    mask = np.zeros((y1 - y0 + 1, x1 - x0 + 1), np.uint8)
    cv2.fillPoly(mask, [(box - [x0, y0]).astype(np.int32)], 1)
    return float(cv2.mean(prob[y0:y1 + 1, x0:x1 + 1], mask)[0])


def boxes_from_prob(prob: np.ndarray, p: DetParams, scale_x: float, scale_y: float) -> list[np.ndarray]:
    """DB post-processing: probability map -> ordered quads in input-image pixels."""
    bitmap = (prob > p.thresh).astype(np.uint8)
    contours, _ = cv2.findContours(bitmap, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    out = []
    for c in contours[: p.max_candidates]:
        (cx, cy), (bw, bh), ang = cv2.minAreaRect(c)
        if min(bw, bh) < p.min_size:
            continue
        box = cv2.boxPoints(((cx, cy), (bw, bh), ang))
        if _box_score(prob, box) < p.box_thresh:
            continue
        d = bw * bh * p.unclip_ratio / (2 * (bw + bh))
        (cx, cy), (bw, bh), ang = (cx, cy), (bw + 2 * d, bh + 2 * d), ang
        if min(bw, bh) < p.min_size + 2:
            continue
        box = _order(cv2.boxPoints(((cx, cy), (bw, bh), ang)))
        box[:, 0] = np.clip(box[:, 0] * scale_x, 0, prob.shape[1] * scale_x)
        box[:, 1] = np.clip(box[:, 1] * scale_y, 0, prob.shape[0] * scale_y)
        out.append(box)
    return out


def drop_overlapping(boxes: list[np.ndarray], max_shared: float = 0.3) -> list[np.ndarray]:
    """Remove small boxes that mostly overlap larger neighbours.

    DB probability can bleed into the gap between two words and produce a
    sliver box that clips both; its crop then reads as stray punctuation.
    """
    areas = [cv2.contourArea(b) for b in boxes]
    keep = []
    for i, b in enumerate(boxes):
        if areas[i] <= 0:
            continue
        shared = 0.0
        for j, o in enumerate(boxes):
            if j != i and areas[j] > areas[i]:
                shared += cv2.intersectConvexConvex(b.astype(np.float32), o.astype(np.float32))[0]
        if shared / areas[i] < max_shared:
            keep.append(b)
    return keep


def reading_order(boxes: list[np.ndarray]) -> list[np.ndarray]:
    """Top to bottom; boxes whose vertical centres are within half a line height
    form one row, read left to right."""
    if not boxes:
        return []
    items = sorted(boxes, key=lambda b: (b[:, 1].mean(), b[:, 0].min()))
    rows: list[list[np.ndarray]] = []
    for b in items:
        cy, h = b[:, 1].mean(), b[:, 1].max() - b[:, 1].min()
        if rows:
            r = rows[-1]
            rcy = np.mean([x[:, 1].mean() for x in r])
            rh = np.mean([x[:, 1].max() - x[:, 1].min() for x in r])
            if abs(cy - rcy) < 0.5 * max(h, rh):
                r.append(b)
                continue
        rows.append([b])
    return [b for r in rows for b in sorted(r, key=lambda x: x[:, 0].min())]


def crop_quad(img: np.ndarray, quad: np.ndarray) -> np.ndarray:
    """Perspective-rectify a text-line quad (as PaddleOCR's get_rotate_crop_image)."""
    w = int(max(np.linalg.norm(quad[0] - quad[1]), np.linalg.norm(quad[3] - quad[2])))
    h = int(max(np.linalg.norm(quad[0] - quad[3]), np.linalg.norm(quad[1] - quad[2])))
    w, h = max(w, 1), max(h, 1)
    dst = np.array([[0, 0], [w, 0], [w, h], [0, h]], np.float32)
    m = cv2.getPerspectiveTransform(quad.astype(np.float32), dst)
    return cv2.warpPerspective(img, m, (w, h), borderMode=cv2.BORDER_REPLICATE, flags=cv2.INTER_CUBIC)


def _lerp(a: np.ndarray, b: np.ndarray, t: float) -> np.ndarray:
    return a + (b - a) * t


def char_quads(quad: np.ndarray, crop_w: int, spans: list[tuple[float, float]]) -> list[Quad]:
    """Map horizontal extents within the rectified crop back onto the line quad."""
    out = []
    for x0, x1 in spans:
        t0, t1 = max(0.0, x0 / crop_w), min(1.0, x1 / crop_w)
        tl, tr = _lerp(quad[0], quad[1], t0), _lerp(quad[0], quad[1], t1)
        bl, br = _lerp(quad[3], quad[2], t0), _lerp(quad[3], quad[2], t1)
        out.append(tuple(tuple(round(float(v), 2) for v in p) for p in (tl, tr, br, bl)))
    return out


# ---------------------------------------------------------------- pipeline


@dataclass
class OcrModels:
    det: Path
    rec: Path
    dictionary: Path
    rec_providers: list[str] = field(default_factory=lambda: ["CPUExecutionProvider"])

    @property
    def id(self) -> str:
        return f"{self.det.stem}+{self.rec.stem}"


class OcrPipeline:
    def __init__(self, models: OcrModels, params: DetParams | None = None):
        self.models = models
        self.params = params or DetParams()
        # Mobile detection stays on CPU (faster than Core ML there, Spike C).
        self.det = PpOcrDetector(models.det, ["CPUExecutionProvider"], limit_side=self.params.max_side)
        self.rec = PpOcrRecognizer(models.rec, models.dictionary, models.rec_providers)

    def detect(self, img: np.ndarray) -> list[np.ndarray]:
        h, w = img.shape[:2]
        prob = self.det.prob_map(img)
        boxes = boxes_from_prob(prob, self.params, w / prob.shape[1], h / prob.shape[0])
        return reading_order(drop_overlapping(boxes))

    def recognize_quads(self, img: np.ndarray, quads: list[np.ndarray], batch: int = 8) -> list[OcrLine]:
        crops = []
        for q in quads:
            c = crop_quad(img, q)
            crops.append(c)
        lines: list[OcrLine | None] = [None] * len(quads)
        horiz = [i for i, c in enumerate(crops) if c.shape[0] < 1.5 * c.shape[1]]
        for i, c in enumerate(crops):
            if i not in horiz:
                q = quads[i]
                lines[i] = OcrLine("", _quad(q), 0.0, (), orientation=90, reading_order=i)
        # similar aspect ratios together keep padding (and time) low
        order = sorted(horiz, key=lambda i: crops[i].shape[1] / crops[i].shape[0])
        for k in range(0, len(order), batch):
            ids = order[k:k + batch]
            results = self.rec.recognize_batch([crops[i] for i in ids])
            for i, r in zip(ids, results):
                cw = crops[i].shape[1]
                cq = char_quads(quads[i], cw, [(c.x0, c.x1) for c in r.chars])
                chars = tuple(OcrChar(c.char, q, round(c.confidence, 4)) for c, q in zip(r.chars, cq))
                lines[i] = OcrLine(r.text, _quad(quads[i]), round(r.confidence, 4), chars, 0, i)
        return [ln for ln in lines if ln is not None and
                (ln.orientation != 0 or (ln.text.strip() and ln.confidence >= self.params.min_line_conf))]

    def run(self, img: np.ndarray) -> list[OcrLine]:
        if img.ndim == 2:
            img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
        return self.recognize_quads(img, self.detect(img))


def _quad(q: np.ndarray) -> Quad:
    return tuple(tuple(round(float(v), 2) for v in p) for p in q)  # type: ignore[return-value]


def quad_iou(a: Quad, b: Quad) -> float:
    """IoU of two quads (as polygons)."""
    pa, pb = np.array(a, np.float32), np.array(b, np.float32)
    inter, _ = cv2.intersectConvexConvex(pa, pb)
    union = cv2.contourArea(pa) + cv2.contourArea(pb) - inter
    return float(inter / union) if union > 0 else 0.0

