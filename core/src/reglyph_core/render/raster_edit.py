"""Replace one line of text in an image (phase 6, plan section 12 MVP).

1. Erase the old text (``inpaint``: plain or gradient background only).
2. Place the new text (``layout``) with the parameters that reproduce the old
   line (``inverse``).
3. Draw it: characters that already appear in the same line are copied from
   the image itself (plan section 6, level 0, the in-document glyph bank);
   the others are rendered with the fitted font by the shared renderer.

Everything is computed in the image's own pixels. Given the same inputs the
result is identical (seeded grain), so replaying an edit reproduces it.
"""

from __future__ import annotations

import zlib
from dataclasses import dataclass

import cv2
import numpy as np

from . import inpaint
from .layout import place
from .text_renderer import FaceRef, RenderParams, composite, render


@dataclass(frozen=True)
class LineGeometry:
    quad: tuple[tuple[float, float], ...]  # old line, image pixels (tl, tr, br, bl)
    chars: tuple[tuple[str, tuple[float, float, float, float], float], ...]  # char, box (px), confidence


@dataclass
class RasterOutcome:
    status: str  # ok | overflow | complex_background | missing_glyph
    detail: str = ""
    overflow_px: float = 0.0
    bbox: tuple[int, int, int, int] | None = None  # changed area, image pixels
    banked: int = 0  # characters copied from the image


def params_to_dict(p: RenderParams) -> dict:
    return {"path": p.face.path, "index": p.face.index, "size_px": p.size_px, "h_scale": p.h_scale,
            "tracking_px": p.tracking_px, "rotation_deg": p.rotation_deg, "skew_deg": p.skew_deg,
            "color": list(p.color), "opacity": p.opacity, "blur_sigma": p.blur_sigma}


def params_from_dict(d: dict) -> RenderParams:
    return RenderParams(FaceRef(d["path"], d["index"]), d["size_px"], d["h_scale"], d["tracking_px"],
                        d["rotation_deg"], d["skew_deg"], tuple(d["color"]), d["opacity"], d["blur_sigma"])


def _ink(crop: np.ndarray) -> np.ndarray:
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    _, ink = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    if (ink > 0).mean() > 0.5:
        ink = 255 - ink
    return ink


def _bank(crop, ink, geo: LineGeometry, old_text, p: RenderParams, origin, off, text_color, bg_lum):
    """Glyph images of this line's characters: char -> (alpha, dx, dy), with the
    offset from where the renderer puts the character's origin.

    Where each glyph is comes from the fitted rendering of the old line (the
    OCR boxes are only approximate): the source pixels are cut along the
    rendered glyph's outline, grown by a few pixels. A glyph whose source ink
    does not overlap its rendering well is not banked."""
    old = render(old_text, p)
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY).astype(np.float32)
    span = bg_lum - float(np.mean(text_color))
    if abs(span) < 30:
        return {}
    conf = {j: c for j, (_, _, c) in enumerate(geo.chars)} if len(geo.chars) == len(old_text) else {}
    bank: dict[str, tuple[float, np.ndarray, float, float]] = {}
    grow = max(2, int(round(p.size_px * 0.06)))
    for j, ch in enumerate(old_text):
        if ch.isspace() or conf.get(j, 1.0) < 0.9 or j >= len(old.char_x):
            continue
        g = render(ch, p)
        mask = (g.coverage > 0.15).astype(np.uint8) * 255
        if not mask.any():
            continue
        gx = origin[0] + old.char_x[j] - g.origin[0]  # top-left of the glyph rendering in the crop
        gy = origin[1] - g.origin[1]
        ix, iy = int(round(gx)), int(round(gy))
        h, w = mask.shape
        x0, y0, x1, y1 = ix - grow, iy - grow, ix + w + grow, iy + h + grow
        if x0 < 0 or y0 < 0 or x1 > crop.shape[1] or y1 > crop.shape[0]:
            continue
        expected = np.zeros((y1 - y0, x1 - x0), np.uint8)
        expected[grow:grow + h, grow:grow + w] = mask
        allowed = cv2.dilate(expected, np.ones((2 * grow + 1, 2 * grow + 1), np.uint8))
        src_ink = cv2.bitwise_and(ink[y0:y1, x0:x1], allowed)
        inter = np.logical_and(src_ink > 0, expected > 0).sum()
        union = np.logical_or(src_ink > 0, expected > 0).sum()
        if union == 0 or inter / union < 0.5:
            continue  # the source glyph does not look like its rendering: do not copy it
        alpha = np.clip((bg_lum - gray[y0:y1, x0:x1]) / span, 0, 1) * (allowed > 0)
        dx = x0 - (origin[0] + old.char_x[j])
        dy = y0 - origin[1]
        score = conf.get(j, 1.0) + inter / union
        if ch not in bank or score > bank[ch][0]:
            bank[ch] = (score, alpha, dx, dy)
    return {c: (a, dx, dy) for c, (_, a, dx, dy) in bank.items()}


def apply(pixels: np.ndarray, geo: LineGeometry, old_text: str, new_text: str, p: RenderParams,
          origin: tuple[float, float], mode: str, allow_overflow: bool = False, use_bank: bool = True,
          dry_run: bool = False) -> tuple[RasterOutcome, np.ndarray | None]:
    """Edit ``pixels`` (BGR, whole page image). Returns the outcome and, unless
    ``dry_run``, the new pixels (a copy; the input is not modified)."""
    q = np.array(geo.quad, np.float32)
    line_h = float(max(np.linalg.norm(q[0] - q[3]), np.linalg.norm(q[1] - q[2])))
    old_w = render(old_text, p).advance
    new_w = render(new_text, p).advance
    grow = max(0.0, new_w - old_w) + line_h
    H, W = pixels.shape[:2]
    x0 = int(max(0, q[:, 0].min() - grow - line_h))
    x1 = int(min(W, q[:, 0].max() + grow + line_h))
    y0 = int(max(0, q[:, 1].min() - line_h))
    y1 = int(min(H, q[:, 1].max() + line_h))
    crop = pixels[y0:y1, x0:x1].copy()
    off = (x0, y0)
    ink = _ink(crop)
    region = np.zeros(crop.shape[:2], np.uint8)
    cv2.fillPoly(region, [np.round(q - off).astype(np.int32)], 255)
    region = cv2.dilate(region, np.ones((3, 3), np.uint8))
    # free space on the line: nearest ink left and right of the old line (same rows, rules excluded)
    rows = slice(int(max(0, q[:, 1].min() - y0)), int(min(crop.shape[0], q[:, 1].max() - y0)))
    others = cv2.bitwise_and(ink, cv2.bitwise_not(cv2.dilate(region, np.ones((5, 5), np.uint8))))
    others = cv2.bitwise_and(others, cv2.bitwise_not(inpaint.rules(ink, line_h)))
    cols = np.nonzero(others[rows].any(axis=0))[0]
    lx, rx = q[:, 0].min() - x0, q[:, 0].max() - x0
    right_cols, left_cols = cols[cols > rx], cols[cols < lx]
    free_right = float(right_cols.min() - rx - 0.15 * line_h) if len(right_cols) else float(W - x0 - rx)
    free_left = float(lx - left_cols.max() - 0.15 * line_h) if len(left_cols) else float(lx + x0)
    o = (origin[0] - x0, origin[1] - y0)
    pl = place(old_text, new_text, p, o, mode, max(0.0, free_left), max(0.0, free_right))
    if pl.overflow_px > 0.5 and not allow_overflow:
        return RasterOutcome("overflow", f"the new text needs {pl.overflow_px:.0f} px more than the free space",
                             pl.overflow_px), None
    seed = zlib.crc32(f"{geo.quad}|{old_text}|{new_text}".encode())
    try:
        cleaned = inpaint.erase(crop, region, ink, line_h, seed)
    except inpaint.ComplexBackground as e:
        return RasterOutcome("complex_background", str(e)), None
    if dry_run:
        return RasterOutcome("ok", overflow_px=pl.overflow_px, bbox=(x0, y0, x1, y1)), None
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    bg_lum = float(np.median(gray[(ink == 0) & (region > 0)])) if ((ink == 0) & (region > 0)).any() else 255.0
    bank = _bank(crop, ink, geo, old_text, p, o, off, p.color, bg_lum) if use_bank else {}
    q2 = pl.params
    new = render(new_text, q2)
    out = cleaned
    banked = 0
    color = np.array(p.color, np.float32)
    for i, ch in enumerate(new_text):
        if ch.isspace():
            continue
        cx = pl.origin[0] + new.char_x[i]
        if ch in bank and abs(q2.h_scale - p.h_scale) < 1e-6 and abs(q2.size_px - p.size_px) < 1e-6:
            alpha, dx, dy = bank[ch]
            ax, ay = int(round(cx + dx)), int(round(pl.origin[1] + dy))
            h, w = alpha.shape
            if 0 <= ax and 0 <= ay and ax + w <= out.shape[1] and ay + h <= out.shape[0]:
                reg = out[ay:ay + h, ax:ax + w].astype(np.float32)
                a = alpha[:, :, None]
                out[ay:ay + h, ax:ax + w] = np.clip(reg * (1 - a) + color * a, 0, 255).astype(np.uint8)
                banked += 1
                continue
        r = render(ch, q2)
        out = composite(out, r, q2, (cx, pl.origin[1]))
    result = pixels.copy()
    result[y0:y1, x0:x1] = out
    return RasterOutcome("ok", overflow_px=pl.overflow_px, bbox=(x0, y0, x1, y1), banked=banked), result
