"""Replace one line of text in an image (phase 6, plan section 12 MVP).

1. Erase the old text (``inpaint``: plain or gradient background only).
2. Place the new text (``layout``) with the parameters that reproduce the old
   line (``inverse``).
3. Draw it: characters that already appear in the same line are copied from
   the image itself (plan section 6, level 0, the in-document glyph bank);
   the others are rendered with the fitted font by the shared renderer.

Only what changes is touched (``span``): characters the old and new text share
at the start and end, which stay where they are, keep their original pixels.
Changing one number in a line erases and redraws that number (and whatever
has to move), so the rest of the line is the scan itself, and an OCR misreading
elsewhere in the line is not written into the image. Edits recorded before
this (no ``span`` in the record) replay as whole-line replacements.

Positions follow the tilted baseline: a character ``d`` pixels along the line
sits at ``origin + d * (cos a, -sin a)``.

Everything is computed in the image's own pixels. Given the same inputs the
result is identical (seeded grain), so replaying an edit reproduces it.
"""

from __future__ import annotations

import math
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


def _pen(origin: tuple[float, float], d: float, rotation_deg: float) -> tuple[float, float]:
    """Where the pen is ``d`` pixels along a baseline starting at ``origin``
    (the renderer rotates counter-clockwise around the baseline start)."""
    a = math.radians(rotation_deg)
    return origin[0] + d * math.cos(a), origin[1] - d * math.sin(a)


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
        px, py = _pen(origin, old.char_x[j], p.rotation_deg)
        gx = px - g.origin[0]  # top-left of the glyph rendering in the crop
        gy = py - g.origin[1]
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
        dx = x0 - px
        dy = y0 - py
        score = conf.get(j, 1.0) + inter / union
        if ch not in bank or score > bank[ch][0]:
            bank[ch] = (score, alpha, dx, dy)
    return {c: (a, dx, dy) for c, (_, a, dx, dy) in bank.items()}


def _shared(old_text: str, new_text: str) -> tuple[int, int]:
    """Lengths of the common prefix and suffix (not overlapping)."""
    a = 0
    while a < min(len(old_text), len(new_text)) and old_text[a] == new_text[a]:
        a += 1
    c = 0
    while (c < min(len(old_text), len(new_text)) - a
           and old_text[len(old_text) - 1 - c] == new_text[len(new_text) - 1 - c]):
        c += 1
    return a, c


def _cell(text: str, r, i: int) -> tuple[float, float]:
    """Pen extent of character ``i`` along the line."""
    return r.char_x[i], (r.char_x[i + 1] if i + 1 < len(text) else r.advance)


def apply(pixels: np.ndarray, geo: LineGeometry, old_text: str, new_text: str, p: RenderParams,
          origin: tuple[float, float], mode: str, allow_overflow: bool = False, use_bank: bool = True,
          dry_run: bool = False, span: bool = False) -> tuple[RasterOutcome, np.ndarray | None]:
    """Edit ``pixels`` (BGR, whole page image). Returns the outcome and, unless
    ``dry_run``, the new pixels (a copy; the input is not modified). ``span``:
    touch only the characters that change or move (see the module notes)."""
    q = np.array(geo.quad, np.float32)
    line_h = float(max(np.linalg.norm(q[0] - q[3]), np.linalg.norm(q[1] - q[2])))
    old = render(old_text, p)
    old_w = old.advance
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
    qc = q - off
    line_region = np.zeros(crop.shape[:2], np.uint8)
    cv2.fillPoly(line_region, [np.round(qc).astype(np.int32)], 255)
    # free space on the line: nearest ink left and right of the old line (same rows, rules excluded)
    rows = slice(int(max(0, q[:, 1].min() - y0)), int(min(crop.shape[0], q[:, 1].max() - y0)))
    others = cv2.bitwise_and(ink, cv2.bitwise_not(cv2.dilate(line_region, np.ones((5, 5), np.uint8))))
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
    q2 = pl.params
    new = render(new_text, q2)
    # which characters are erased and redrawn
    redraw_old, redraw_new = set(range(len(old_text))), set(range(len(new_text)))
    shift = 0.0
    if span:
        same = q2 == p and abs(pl.origin[1] - o[1]) < 1e-6
        a, c = _shared(old_text, new_text)
        pairs = [(i, i) for i in range(a)] + [(len(old_text) - c + k, len(new_text) - c + k) for k in range(c)]
        for i, j in pairs:
            if same and abs((pl.origin[0] + new.char_x[j]) - (o[0] + old.char_x[i])) < 0.5:
                redraw_old.discard(i)
                redraw_new.discard(j)
        if not redraw_old and not redraw_new:
            return RasterOutcome("ok", bbox=None), (None if dry_run else pixels.copy())
        # The fitted line places characters by the OCR text; when OCR missed or
        # added a character earlier in the line, the rest is off by a cell. The
        # OCR boxes (snapped to the ink) say where the changed characters are.
        if len(geo.chars) == len(old_text) and redraw_old:
            d = []
            for i in redraw_old:
                b = geo.chars[i][1]
                c0, c1 = _cell(old_text, old, i)
                d.append((b[0] + b[2]) / 2 - x0 - (o[0] + (c0 + c1) / 2 * math.cos(math.radians(p.rotation_deg))))
            med = float(np.median(d))
            if abs(med) > 0.25 * line_h:
                shift = med
    # the area to erase: the redrawn characters' cells across the line's height
    region = np.zeros(crop.shape[:2], np.uint8)
    if span:
        span_x = float(qc[1][0] - qc[0][0]) or 1.0
        for i in redraw_old:
            c0, c1 = _cell(old_text, old, i)
            # pen extent -> fraction along the quad's top and bottom edges
            u0 = (_pen(o, c0, p.rotation_deg)[0] + shift - qc[0][0]) / span_x
            u1 = (_pen(o, c1, p.rotation_deg)[0] + shift - qc[0][0]) / span_x
            top0, top1 = qc[0] + (qc[1] - qc[0]) * u0, qc[0] + (qc[1] - qc[0]) * u1
            bot0, bot1 = qc[3] + (qc[2] - qc[3]) * u0, qc[3] + (qc[2] - qc[3]) * u1
            cv2.fillPoly(region, [np.round(np.array([top0, top1, bot1, bot0])).astype(np.int32)], 255)
    else:
        region = line_region
    region = cv2.dilate(region, np.ones((3, 3), np.uint8))
    seed = zlib.crc32(f"{geo.quad}|{old_text}|{new_text}".encode())
    try:
        cleaned = inpaint.erase(crop, region, ink, line_h, seed)
    except inpaint.ComplexBackground as e:
        return RasterOutcome("complex_background", str(e)), None
    if dry_run:
        return RasterOutcome("ok", overflow_px=pl.overflow_px, bbox=(x0, y0, x1, y1)), None
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    bg_lum = float(np.median(gray[(ink == 0) & (line_region > 0)])) if ((ink == 0) & (line_region > 0)).any() else 255.0
    bank = _bank(crop, ink, geo, old_text, p, o, off, p.color, bg_lum) if use_bank else {}
    out = cleaned
    banked = 0
    color = np.array(p.color, np.float32)
    start = (pl.origin[0] + shift, pl.origin[1])
    for i, ch in enumerate(new_text):
        if ch.isspace() or i not in redraw_new:
            continue
        cx, cy = _pen(start, new.char_x[i], q2.rotation_deg)
        if ch in bank and abs(q2.h_scale - p.h_scale) < 1e-6 and abs(q2.size_px - p.size_px) < 1e-6:
            alpha, dx, dy = bank[ch]
            ax, ay = int(round(cx + dx)), int(round(cy + dy))
            h, w = alpha.shape
            if 0 <= ax and 0 <= ay and ax + w <= out.shape[1] and ay + h <= out.shape[0]:
                reg = out[ay:ay + h, ax:ax + w].astype(np.float32)
                a_ = alpha[:, :, None]
                out[ay:ay + h, ax:ax + w] = np.clip(reg * (1 - a_) + color * a_, 0, 255).astype(np.uint8)
                banked += 1
                continue
        r = render(ch, q2)
        out = composite(out, r, q2, (cx, cy))
    result = pixels.copy()
    result[y0:y1, x0:x1] = out
    return RasterOutcome("ok", overflow_px=pl.overflow_px, bbox=(x0, y0, x1, y1), banked=banked), result
