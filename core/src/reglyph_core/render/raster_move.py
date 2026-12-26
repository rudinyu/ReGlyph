"""Move or resize one line of text in an image as an object.

The line's own strokes are lifted off the paper (how much light each pixel
lets through), the paper under them is repaired, and the strokes are laid down
again elsewhere or at another size. Nothing is redrawn in a font, so the text
keeps its look; moved without resizing, it keeps its pixels.
"""

from __future__ import annotations

import math
import zlib
from dataclasses import dataclass, replace

import cv2
import numpy as np

from . import in_cell, inpaint, interrupt
from .raster_edit import (
    LineGeometry,
    RasterOutcome,
    _erase_with_context,
    _ink,
    _ink_gray,
    _ink_params,
    _line_ink_color,
    _paper,
    _under_stamp,
    apply,
)
from .text_renderer import RenderParams
from .unread import pieces


@dataclass(frozen=True)
class Transform:
    """What to do with the line, in image pixels. Sizes are kept from the left
    end of its baseline."""

    width: float = 1.0
    height: float = 1.0
    dx: float = 0.0
    dy: float = 0.0

    @classmethod
    def of(cls, d: dict | None) -> Transform:
        """From an edit record; ValueError for values no edit can have."""
        d = d or {}
        out = cls(*(d.get(k, v) for k, v in (("width", 1.0), ("height", 1.0), ("dx", 0.0), ("dy", 0.0))))
        for v, low, high in ((out.width, 0.2, 5), (out.height, 0.2, 5), (out.dx, -1e5, 1e5), (out.dy, -1e5, 1e5)):
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not low <= v <= high:
                raise ValueError("the size or place of the text is out of range")
        return out

    @property
    def plain(self) -> bool:
        return (abs(self.width - 1) < 1e-4 and abs(self.height - 1) < 1e-4
                and abs(self.dx) < 0.5 and abs(self.dy) < 0.5)


def transform_line(pixels: np.ndarray, quad, t: Transform, allow_overflow: bool = False, ignore_stamp: bool = False,
                   inverted: bool = False, dry_run: bool = False) -> tuple[RasterOutcome, np.ndarray | None]:
    """Apply ``t`` to the text inside ``quad`` (tl, tr, br, bl; image pixels).
    ``inverted``: light text on a dark ground (see ``raster_edit.apply``)."""
    if inverted:
        o, out = transform_line(255 - pixels, quad, t, allow_overflow, ignore_stamp, False, dry_run)
        return o, (255 - out if out is not None else None)
    H, W = pixels.shape[:2]
    q = np.array(quad, np.float32)
    lh = float(max(np.linalg.norm(q[0] - q[3]), np.linalg.norm(q[1] - q[2])))
    pad = int(2 * lh) + 2
    x0, y0 = (int(max(0, v - pad)) for v in q.min(axis=0))
    x1, y1 = int(min(W, q[:, 0].max() + pad)), int(min(H, q[:, 1].max() + pad))
    crop = pixels[y0:y1, x0:x1].copy()
    off = (x0, y0)
    rows = slice(int(max(0, q[:, 1].min() - lh - y0)), int(min(y1, q[:, 1].max() + lh) - y0))
    threshold, inv = _ink_params(crop, rows)
    ink = _ink(crop, rows, threshold, inv)
    region = np.zeros(crop.shape[:2], np.uint8)
    cv2.fillPoly(region, [np.round(q - off).astype(np.int32)], 255)
    rules = cv2.dilate(inpaint.rules(ink, lh), np.ones((3, 3), np.uint8))

    # whole strokes: a piece of ink mostly inside the line belongs to it, with
    # the tail that hangs out of the box; one only touched by the box does not
    marks = cv2.bitwise_and(ink, cv2.bitwise_not(rules))
    n, labels = cv2.connectedComponents(marks, connectivity=8)
    inside = np.bincount(labels[region > 0], minlength=n).astype(float)
    mine = inside >= 0.5 * np.maximum(np.bincount(labels.ravel(), minlength=n), 1)
    mine[0] = False
    text = (mine[labels] * 255).astype(np.uint8)
    if not text.any():
        return RasterOutcome("complex_background", "no text was found to move"), None
    tone = _ink_gray(crop).astype(np.float32)
    ground = tone[cv2.dilate(ink, np.ones((5, 5), np.uint8)) == 0]
    if len(ground):  # hairlines too pale for the ink mask
        level = float(np.median(ground))
        grain = float(np.median(np.abs(ground - level)))
        text[(tone < level - max(24.0, 6 * grain)) & (region > 0) & (rules == 0) & (marks == 0)] = 255
    if not ignore_stamp and _under_stamp(crop, cv2.dilate(text, np.ones((3, 3), np.uint8)),
                                         _line_ink_color(crop, ink, region), _paper(crop, ink, region)):
        return RasterOutcome("stamp", "the text to move lies under a stamp or seal"), None

    # lift the strokes, with their soft edges
    soft = np.ones((5, 5), np.uint8)
    others = cv2.bitwise_and(ink, cv2.bitwise_not(text))
    body = cv2.bitwise_and(cv2.dilate(text, soft), cv2.bitwise_not(others))
    paper = np.maximum(np.asarray(_paper(crop, ink, region), np.float32), 1.0)
    veil = np.ones((*crop.shape[:2], 3), np.float32)
    on = body > 0
    veil[on] = np.clip(crop[on].astype(np.float32) / paper, 0, 1)
    ys, xs = np.nonzero(on)
    top, left, bottom, right = ys.min(), xs.min(), ys.max() + 1, xs.max() + 1
    piece = veil[top:bottom, left:right]
    solid = text[top:bottom, left:right]
    tr = np.nonzero(text.any(axis=1))[0]
    foot = float(tr[-1] + 1)  # what it stands on
    start = float(np.nonzero(text.any(axis=0))[0][0])  # and where it begins, without the soft edge
    w, h = max(1, round(piece.shape[1] * t.width)), max(1, round(piece.shape[0] * t.height))
    if (w, h) != (piece.shape[1], piece.shape[0]):
        shrink = w < piece.shape[1] or h < piece.shape[0]
        how = cv2.INTER_AREA if shrink else cv2.INTER_CUBIC
        piece = np.clip(cv2.resize(piece, (w, h), interpolation=how), 0, 1)
        solid = (cv2.resize(solid, (w, h), interpolation=cv2.INTER_AREA if shrink else cv2.INTER_LINEAR) > 100) * 255
        solid = solid.astype(np.uint8)
    nx = int(round(x0 + start - (start - left) * t.width + t.dx))
    ny = int(round(y0 + foot - (foot - top) * t.height + t.dy))

    # put the paper back where they were
    seed = zlib.crc32(f"{quad}|{t}".encode())
    try:
        interrupt.check()
        cleaned = _erase_with_context(pixels, crop, body, cv2.bitwise_or(ink, text), lh, seed, others, off, threshold,
                                      inv)
    except inpaint.ComplexBackground as e:
        return RasterOutcome("complex_background", str(e)), None
    out = pixels.copy()
    out[y0:y1, x0:x1] = cleaned

    # and lay them down again
    cx0, cy0, cx1, cy1 = max(0, nx), max(0, ny), min(W, nx + w), min(H, ny + h)
    beyond = max(0, -nx, -ny, nx + w - W, ny + h - H)
    covered = 0.0
    if cx1 > cx0 and cy1 > cy0:
        part = (slice(cy0 - ny, cy1 - ny), slice(cx0 - nx, cx1 - nx))
        there = out[max(0, cy0 - pad):cy1 + pad, max(0, cx0 - pad):cx1 + pad]
        busy = _ink(there, None, threshold, inv)[cy0 - max(0, cy0 - pad):, cx0 - max(0, cx0 - pad):][
            :cy1 - cy0, :cx1 - cx0]
        hit = cv2.bitwise_and(busy, cv2.dilate(solid[part], np.ones((3, 3), np.uint8)))
        hc, hr = np.nonzero(hit.any(axis=0))[0], np.nonzero(hit.any(axis=1))[0]
        if int((hit > 0).sum()) > 2:
            covered = float(min(hc[-1] - hc[0], hr[-1] - hr[0]) + 1)
    # and is it still in its table cell?
    tr, tc = np.nonzero(text.any(axis=1))[0], np.nonzero(text.any(axis=0))[0]
    sr, sc = np.nonzero(solid.any(axis=1))[0], np.nonzero(solid.any(axis=0))[0]
    past = in_cell.past((x0 + tc[0], y0 + tr[0], x0 + tc[-1] + 1, y0 + tr[-1] + 1),
                        (nx + sc[0], ny + sr[0], nx + sc[-1] + 1, ny + sr[-1] + 1)) if len(sr) else 0.0
    over = max(float(beyond), covered, past)
    if over > 0.5 and not allow_overflow:
        why = "goes over the side of its table cell" if past >= max(beyond, covered) else \
            "leaves the picture" if beyond >= covered else "lies on something else there"
        return RasterOutcome("overflow", f"the text {why}", over), None
    box = (min(x0, cx0), min(y0, cy0), max(x1, cx1), max(y1, cy1))
    if cx1 <= cx0 or cy1 <= cy0:
        return RasterOutcome("overflow", "the text leaves the picture", over), None
    if dry_run:
        return RasterOutcome("ok", overflow_px=over, bbox=box), None
    target = out[cy0:cy1, cx0:cx1].astype(np.float32) * piece[part]
    out[cy0:cy1, cx0:cx1] = np.clip(np.round(target), 0, 255).astype(np.uint8)
    return RasterOutcome("ok", overflow_px=over, bbox=box, anchor=(x0 + start, y0 + foot)), out


def apply_moved(pixels: np.ndarray, geo: LineGeometry, old_text: str, new_text: str, p: RenderParams, origin,
                mode: str, t: Transform, allow_overflow: bool = False, dry_run: bool = False, ignore_stamp: bool = False,
                inverted: bool = False, unread=(), **kw) -> tuple[RasterOutcome, np.ndarray | None]:
    """``raster_edit.apply`` and ``transform_line`` as one edit. A longer text is
    written at its new place, where there may be the room it lacks here; a
    shorter one before it is moved, so that only what is left needs room there."""
    def write(pix, geo_, p_, origin_, unread_=unread):
        return apply(pix, geo_, old_text, new_text, p_, origin_, mode, allow_overflow, ignore_stamp=ignore_stamp,
                     inverted=inverted, unread=unread_, **kw)

    def move(pix):
        return transform_line(pix, geo.quad, t, allow_overflow, ignore_stamp, inverted)

    if old_text == new_text:
        o, out = move(pixels)
        return o, None if dry_run else out
    if len(new_text) <= len(old_text):
        first, out = write(pixels, geo, p, origin)
        if out is None:
            return first, None
        last, out = move(out)
    else:
        first, out = move(pixels)
        if out is None:
            return first, None
        ax, ay = first.anchor

        def there(x: float, y: float) -> tuple[float, float]:
            return ax + (x - ax) * t.width + t.dx, ay + (y - ay) * t.height + t.dy

        chars = tuple((c, (*there(b[0], b[1]), *there(b[2], b[3])), conf) for c, b, conf in geo.chars)
        last, out = write(out, LineGeometry(tuple(there(*c) for c in geo.quad), chars),
                          p.with_(size_px=p.size_px * t.height, h_scale=p.h_scale * t.width / t.height,
                                  tracking_px=p.tracking_px * t.width, blur_sigma=p.blur_sigma * math.sqrt(t.width * t.height)),
                          there(*origin), [replace(u, x0=there(u.x0, 0)[0], x1=there(u.x1, 0)[0]) for u in pieces(unread)])
    if out is None:
        return last, None
    a, b = first.bbox, last.bbox
    box = (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])) if a and b else a or b
    o = RasterOutcome("ok", overflow_px=max(first.overflow_px, last.overflow_px), bbox=box,
                      banked=first.banked + last.banked, parts=last.parts)
    return o, None if dry_run else out
