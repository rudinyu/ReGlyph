"""Synthetic dot-matrix printouts for tests (delivery notes, not receipts).

An impact printer draws each glyph as dots on a grid (a 24-pin head: about 24
dots for the full character height) through a fabric ribbon: grey, slightly
uneven dots that do not quite touch, on thin continuous-form paper, then
photographed (soft, a little noise). Text is laid out with a Ming face at the
printer's grid; every glyph on the page comes from the same print head.
"""

from __future__ import annotations

import os
from pathlib import Path

import cv2
import numpy as np

from reglyph_core.render.text_renderer import FaceRef, RenderParams, render

FONTS = Path(os.environ.get("REGLYPH_TEST_FONT_DIR", Path.home() / "Library" / "Fonts"))
MING = FONTS / "TW-Sung-98_1.ttf"

LINES = [
    "出貨單號:0031408      客戶:穎滿興業",
    "出貨日期:1151202      頁次:0001",
    "品項數量:........... 12",
    "單價小計:..........$ 4,560",
    "運費:..............$ 250",
    "合計:   4,810",
]


def dot_text(img: np.ndarray, text: str, x: float, y: float, size: float, pitch: float, rng,
             ink=(70, 68, 74), strength: float = 0.78) -> None:
    """Print ``text`` with its baseline at (x, y): the glyph coverage sampled on
    a ``pitch`` grid, one soft round dot per inked grid point (in place)."""
    r = render(text, RenderParams(FaceRef(str(MING)), size))
    cov = r.coverage
    h, w = cov.shape
    ox, oy = x - r.origin[0], y - r.origin[1]
    rad = 0.55 * pitch
    layer = np.zeros(img.shape[:2], np.float32)
    for gy in np.arange(pitch / 2, h, pitch):
        for gx in np.arange(pitch / 2, w, pitch):
            if cov[int(gy), int(gx)] > 0.35:
                cx, cy = ox + gx + rng.normal(0, 0.12 * pitch), oy + gy + rng.normal(0, 0.12 * pitch)
                a = strength * rng.uniform(0.75, 1.0)
                cv2.circle(layer, (int(round(cx * 4)), int(round(cy * 4))), int(round(rad * 4)), float(a), -1,
                           lineType=cv2.LINE_AA, shift=2)
    layer = cv2.GaussianBlur(layer, (0, 0), 0.45 * pitch * 0.5)
    layer = np.clip(layer, 0, 1)[..., None]
    paper = img.astype(np.float32)
    img[:] = np.clip(paper * (1 - layer) + paper * layer * (np.array(ink, np.float32) / 255.0), 0, 255).astype(np.uint8)


def page(lines=LINES, size: float = 34.0, seed: int = 0) -> np.ndarray:
    """A photographed dot-matrix delivery note: BGR uint8."""
    rng = np.random.default_rng(seed)
    H, W = 110 + 62 * len(lines), 1250
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    paper = np.stack([236 - yy * 0.01, 236 - xx * 0.004, 240 + 0 * xx], -1) + rng.normal(0, 2.2, (H, W, 3))
    img = np.clip(paper, 0, 255).astype(np.uint8)
    pitch = size / 22.0
    for i, t in enumerate(lines):
        dot_text(img, t, 70.0, 80.0 + 62 * i, size, pitch, rng)
    img = cv2.GaussianBlur(img, (0, 0), 0.7)
    noise = rng.normal(0, 1.8, img.shape)
    return np.clip(img.astype(np.float32) + noise, 0, 255).astype(np.uint8)


def tight_page(lines, spacing: float = 44.0, tilt_deg: float = 0.0, size: float = 34.0, seed: int = 0) -> np.ndarray:
    """Close lines (a narrow form), optionally photographed a little askew."""
    rng = np.random.default_rng(seed)
    H, W = 120 + int(spacing) * len(lines), 1000
    img = np.clip(np.full((H, W, 3), (236, 236, 240), np.float32) + rng.normal(0, 2, (H, W, 3)), 0, 255).astype(np.uint8)
    for i, t in enumerate(lines):
        dot_text(img, t, 60.0, 70.0 + spacing * i, size, size / 22, rng)
    if tilt_deg:
        m = cv2.getRotationMatrix2D((W / 2, H / 2), tilt_deg, 1.0)
        img = cv2.warpAffine(img, m, (W, H), borderMode=cv2.BORDER_REPLICATE)
    return cv2.GaussianBlur(img, (0, 0), 0.7)
