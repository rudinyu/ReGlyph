"""The table cells of the picture an edit is made in, whose sides new text does not go over
(ADR 0023). Asked when an edit is previewed or made, never when it is replayed: what is recorded
stays as it was. Per thread, as ``interrupt.scope``.
"""

from __future__ import annotations

import threading
from contextlib import contextmanager

import cv2
import numpy as np

GAP_PT = 1.0  # text that grows stops this far from the middle of its cell's side, as in PDF text

_local = threading.local()


class Look:
    """The cells (corners from the top left, clockwise; pixels) of a picture with ``unit`` pixels
    in a point. ``hit``: a side was nearer than anything else beside the last text asked about."""

    def __init__(self, quads, unit: float):
        self.quads, self.unit, self.hit = [np.array(q, np.float32) for q in quads], unit, (False, False)


@contextmanager
def scope(look: Look | None):
    prev = getattr(_local, "look", None), getattr(_local, "zoom", (1, 0))
    _local.look, _local.zoom = look, (1, 0)
    try:
        yield look
    finally:
        _local.look, _local.zoom = prev


@contextmanager
def enlarged(k: int, top: int):
    """The picture is edited ``k`` times as large from its row ``top`` on."""
    prev = getattr(_local, "zoom", (1, 0))
    _local.zoom = (k, top)
    try:
        yield
    finally:
        _local.zoom = prev


def around(box, over: bool = False) -> tuple[float, float, float, float] | None:
    """How far text may go at ``box``: the sides of its cell at its height, less a gap. None when
    it is in no cell, or in two (unless ``over``: then its middle tells)."""
    look = getattr(_local, "look", None)
    if look is None:
        return None
    k, top = _local.zoom
    x0, y0, x1, y1 = box[0] / k, box[1] / k + top, box[2] / k, box[3] / k + top
    gap, mid, high = GAP_PT * look.unit, (y0 + y1) / 2, y1 - y0
    for q in look.quads:
        if cv2.pointPolygonTest(q, ((x0 + x1) / 2, mid), False) <= 0:
            continue

        def at(a, b) -> tuple[float, float]:  # of the side from a to b: where it is, and how much it leans
            lean = float(b[0] - a[0]) / max(1.0, float(b[1] - a[1]))
            return float(a[0]) + lean * (mid - float(a[1])), abs(lean) * high / 2

        (left, l_), (right, r_) = at(q[0], q[3]), at(q[1], q[2])
        if not over and min(x0 - left, right - x1) < -0.25 * high:
            return None
        return ((left + gap + l_) * k, (float(q[:2, 1].max()) + gap - top) * k,
                (right - gap - r_) * k, (float(q[2:, 1].min()) - gap - top) * k)
    return None


def room(left: float, right: float, box) -> tuple[float, float]:
    """The free space ``left`` and ``right`` of the text at ``box``, no more than its cell has."""
    cell = around(box)
    if cell is None:
        return left, right
    a, b = box[0] - cell[0], cell[2] - box[2]
    _local.look.hit = a < left, b < right
    return min(left, a), min(right, b)


def past(old, new) -> float:
    """How far text moved or resized from ``old`` to ``new`` goes over a side of the cell it is in now."""
    cell = around(new, over=True)
    if cell is None:
        return 0.0
    # (what stood over a side before may stay so)
    out = max(min(new[2] - old[2], new[2] - cell[2]), min(old[0] - new[0], cell[0] - new[0]),
              min(new[3] - old[3], new[3] - cell[3]), min(old[1] - new[1], cell[1] - new[1]))
    if out > 0.5:
        _local.look.hit = True, True
    return max(0.0, float(out))
