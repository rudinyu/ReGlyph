"""Edit a column of vertical Chinese in a picture (ADR 0022, step 2).

A column is a row of cells of one size, so an edit is worked out cell by cell:

1. The column is taken off the page as a straight band: every row of the page is
   moved sideways by a whole number of pixels, so nothing is computed anew, and
   it goes back the same way.
2. Characters the old and the new text share keep their pixels. When the text gets
   longer or shorter, what follows is moved down or up as it is, in one piece.
3. New characters: the cells are laid side by side, which makes a horizontal line of
   the column (the strip), and there the editor of horizontal lines
   (``raster_edit.apply``) puts one character in the place of another, with its
   fitted font, stroke weight, grain and glyphs copied from the page. A new cell
   gets a character of the column first, to be replaced like the others.
4. Marks (，。「」) stand elsewhere in a vertical cell than in a horizontal one: the
   same mark is copied from the column when it has one, else drawn in the font's
   vertical form.

The cells are measured once, when the line is fitted, and kept in the edit record
(``column``), so replaying an edit gives the same pixels. A column whose characters
do not each stand in a cell of their own is refused (``NotCells``), not guessed at.
"""

from __future__ import annotations

import math
import unicodedata
import zlib
from dataclasses import dataclass
from difflib import SequenceMatcher

import cv2
import numpy as np

from ..ocr import columns
from ..ocr.seals import seal_content
from . import inpaint, interrupt
from .raster_edit import (
    Ink,
    LineGeometry,
    RasterOutcome,
    _donor_alpha,
    _erase_with_context,
    _ink_gray,
    _line_ink_color,
    _local_blur,
    _margin,
    _paper,
    _stroke_color,
    _under_stamp,
    apply,
)
from .text_renderer import Rendered, RenderParams, render

SIDE = 0.15  # of the text's width: clear paper beside it that belongs to the band
LEAN = 0.05  # ... from end to end, a frame leaning less than this stands upright: the reading is no finer
JUT = 0.1  # ... and how far its own strokes may stand out of the frame it was read in
OFF_CELL = 0.4  # of the pitch: a character this far from the middle of a cell is not in it
OFF_BOX = 1.1  # ... and from its own cell, when there are as many characters as cells with ink
CUT_REACH = 0.15  # of the pitch: how far from the even grid the paper between two characters is looked for
CUT_THROUGH = 0.35  # of the text's width: more ink than this on every row near a cut is a character it goes through
NARROW = 0.4  # of the pitch: ink less high or less wide than this is a mark, or 一
END_GAP = 0.1  # of the pitch: paper left before what stands below the column
TURNED = "the picture is rotated, mirrored or skewed"
UNEVEN = "the characters of this column do not stand each in a cell of its own"
STAMPED = "a stamp lies over the characters that would have to move"


class NotCells(ValueError):
    """The column cannot be told apart into the cells of its characters."""


@dataclass(frozen=True)
class Column:
    """Where a column's cells are, in the picture's pixels."""

    x: float  # the middle of the column at row ``y``
    y: int
    slope: float  # pixels to the right for each row down
    half: int  # half the width of the text and the clear paper beside it
    start: float  # the top of the first cell, and the height of each
    pitch: float
    cells: tuple[int, ...]  # the cell of each character of the text
    cuts: tuple[int, ...]  # the row between cell k - 1 and k, on paper where there is any
    unread: tuple[tuple[int, bool], ...] = ()  # cells with ink but no character of the text; whether narrow

    @property
    def count(self) -> int:
        return len(self.cuts) - 1

    @property
    def side(self) -> int:
        """Width and height of a cell of the strip: characters set solid, as they are
        down the column (more room between them would be fitted as larger type)."""
        return int(round(self.pitch))

    def top(self, k: int) -> int:
        return int(round(self.start + k * self.pitch))

    def by(self, cells: int) -> int:
        """How many rows ``cells`` cells are."""
        return int(round(cells * self.pitch))

    def plain(self) -> dict:
        return {"x": self.x, "y": self.y, "slope": self.slope, "half": self.half, "start": self.start,
                "pitch": self.pitch, "cells": list(self.cells), "cuts": list(self.cuts),
                "unread": [list(u) for u in self.unread]}

    @staticmethod
    def of(d: dict) -> Column:
        return Column(d["x"], d["y"], d["slope"], d["half"], d["start"], d["pitch"], tuple(d["cells"]),
                      tuple(d["cuts"]), tuple((int(k), bool(m)) for k, m in d.get("unread", ())))


class Band:
    """Rows of the picture with the column made upright: ``pixels`` can be changed,
    ``back`` puts what changed on the page."""

    def __init__(self, page: np.ndarray, x: float, y: int, slope: float, half: int, r0: int, r1: int):
        H, W = page.shape[:2]
        self.r0, self.r1 = max(0, r0), min(H, r1)
        self.half = half
        rows = np.arange(self.r0, self.r1)
        left = np.round(x + slope * (rows - y)).astype(int) - half
        cols = left[:, None] + np.arange(2 * half)[None, :]
        self.rows = np.repeat(rows[:, None], 2 * half, axis=1)
        self.inside = (cols >= 0) & (cols < W)
        self.cols = np.clip(cols, 0, W - 1)
        self.pixels = page[self.rows, self.cols].copy()

    def back(self, page: np.ndarray, changed: np.ndarray) -> None:
        on = changed & self.inside
        page[self.rows[on], self.cols[on]] = self.pixels[on]


def fills_cell(ch: str) -> bool:
    """A character as wide as its cell (Han, kana), not a mark or a digit."""
    return unicodedata.east_asian_width(ch) == "W" and unicodedata.category(ch)[0] in "LN"


def _dark(band: np.ndarray, rows: slice, cols: slice) -> tuple[np.ndarray, float]:
    """The ink of the band, by the threshold of the text in it."""
    gray = _ink_gray(band).astype(np.uint8)
    t, _ = cv2.threshold(np.ascontiguousarray(gray[rows, cols]), 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return gray <= t, float(t)


def _cells_of(chars, start: float, pitch: float, count: int) -> list[int]:
    """The cell each character's box is in. Raises NotCells."""
    cells: list[int] = []
    for ch, box, _conf in chars:
        at = ((box[1] + box[3]) / 2 - start) / pitch
        k = int(math.floor(at))
        whole = box[3] - box[1] > 0.75 * pitch
        if not (-1 <= k <= count) or (whole and abs(at - k - 0.5) > OFF_CELL) or (cells and k < cells[-1]):
            raise NotCells(UNEVEN)
        cells.append(k)
    if not cells or any(a == b and (fills_cell(c) or fills_cell(d))
                        for a, b, (c, *_), (d, *_) in zip(cells, cells[1:], chars, chars[1:])):
        raise NotCells(UNEVEN)
    return cells


def measure(pixels: np.ndarray, quad, chars) -> Column:
    """The cells of a column. ``quad`` (tl, tr, br, bl) and ``chars`` ((char, box,
    confidence)) in the picture's pixels. Raises NotCells."""
    q = np.array(quad, np.float32)
    down, across = (q[3] - q[0] + q[2] - q[1]) / 2, (q[1] - q[0] + q[2] - q[3]) / 2
    if down[1] <= 2 * abs(down[0]) or across[0] <= 0:
        raise NotCells(TURNED)
    slope = float(down[0] / down[1])
    y0, y1 = float(q[:2, 1].mean()), float(q[2:, 1].mean())
    y, x = int(round((y0 + y1) / 2)), float(q[:, 0].mean())
    wide = max(6.0, float(np.median([b[2] - b[0] for _c, b, _f in chars])) if abs(slope) < 0.01 else
               float(np.linalg.norm(across)))
    if abs(slope) * (y1 - y0) < LEAN * wide:  # (moved along such a line, strokes would only be broken by a pixel)
        slope = 0.0
    r0, r1 = int(y0) - 3, int(math.ceil(y1)) + 4
    look = int(math.ceil(0.9 * wide))
    b = Band(pixels, x, y, slope, look, r0, r1)
    text = slice(look - int(wide / 2), look + int(wide / 2) + 1)
    on, _t = _dark(b.pixels, slice(None), text)
    # clear paper on both sides: up to the next ink (a neighbour, a rule)
    dust = max(1, int(0.003 * len(on)))
    hit = on.sum(axis=0) > dust
    side = int(round(SIDE * wide))
    jut = int(math.ceil(JUT * wide))

    def clear_beside(edge: int, step: int) -> int:
        """How many columns out from ``edge`` the next ink is, past strokes of the text
        itself (the frame may be a pixel or two off)."""
        out = [bool(hit[min(max(edge + step * k, 0), 2 * look - 1)]) for k in range(1, jut + side + 1)]
        own = out.index(False) if False in out[:jut + 1] and hit[edge] else 0
        return next((k for k in range(own, own + side) if out[k]), own + side) + 1

    left, right = clear_beside(text.start, -1), clear_beside(text.stop - 1, 1)
    half = int(wide / 2) + max(1, min(left, right) - 1)
    crop = b.pixels[:, look - half:look + half]
    g = columns.find_grid(crop)
    if g is None or not g.clear:
        raise NotCells(UNEVEN)
    start, pitch, count = b.r0 + g.start, g.pitch, g.count
    try:
        cells = _cells_of(chars, start, pitch, count)
    except NotCells:
        # a corrected reading may have its boxes from the wrong one: as many characters as
        # there are cells with ink stand one in each
        inked = [k for k in range(count) if on[max(0, int(start + k * pitch) - b.r0):int(start + (k + 1) * pitch) - b.r0,
                                               max(0, look - half):look + half].sum() >= columns.MIN_INK * pitch ** 2]
        if len(inked) != len(chars) or any(abs((box[1] + box[3]) / 2 - start - (k + 0.5) * pitch) > OFF_BOX * pitch
                                           for k, (_c, box, _f) in zip(inked, chars)):
            raise
        cells = inked
    if cells[0] < 0:  # (a first cell the grid left out: hardly any ink in it)
        start, count, cells = start - pitch, count + 1, [k + 1 for k in cells]
    count = max(count, cells[-1] + 1)
    ink_rows = on[:, max(0, look - half):look + half].sum(axis=1)
    reach = int(CUT_REACH * pitch)
    cuts = []
    for k in range(count + 1):
        r = int(round(start + k * pitch))
        near = sorted(range(-reach, reach + 1), key=abs)
        ink = [int(ink_rows[r + d - b.r0]) if 0 <= r + d - b.r0 < len(ink_rows) else 0 for d in near]
        if 0 < k < count and min(ink) > CUT_THROUGH * wide:  # through a character
            raise NotCells(UNEVEN)
        cuts.append(r + near[int(np.argmin(ink))])
    unread = []
    for k in sorted(set(range(count)) - set(cells)):
        cell = on[max(0, cuts[k] - b.r0):max(0, cuts[k + 1] - b.r0), max(0, look - half):look + half]
        if cell.sum() >= columns.MIN_INK * pitch ** 2:
            ys, xs = np.nonzero(cell)
            unread.append((k, bool(min(np.ptp(ys), np.ptp(xs)) + 1 < NARROW * pitch)))
    return Column(round(x, 3), y, round(slope, 6), half, round(start, 3), round(pitch, 4), tuple(cells), tuple(cuts),
                  tuple(unread))


# ------------------------------------------------------------------ which cell goes where

@dataclass
class Plan:
    runs: list[tuple[int, int, int]]  # cells k0..k1 of the old text that stay (0) or move by so many cells
    at: list[int]  # the cell of each new character
    drawn: list[int]  # the new characters that are not there yet
    gone: list[tuple[int, int]]  # old cells emptied or drawn over
    shift: int  # cells the column got longer


def _left_out(col: Column, k0: int, k1: int, chars: str) -> bool:
    """Whether ``chars``, put in where the cells k0..k1 are, name what the reading left
    out there: every cell has ink, and there are enough of them of its kind. (A 、 left
    out stays when a character is put in beside it.)"""
    cells = [narrow for k, narrow in col.unread if k0 <= k < k1]
    chars = "".join(chars.split())
    slim = sum(not fills_cell(c) or c in "一卜" for c in chars)
    broad = sum(c.isalnum() and c != "一" or c in "？《》" for c in chars)
    return 0 < len(cells) == k1 - k0 and len(cells) <= len(chars) and cells.count(True) <= slim \
        and cells.count(False) <= broad


def plan(col: Column, old: str, new: str) -> Plan:
    """The cells of ``new``. A character typed where the reading left one out takes its
    cell. Raises NotCells when half of a cell would change."""
    n = len(old)
    if len(col.cells) != n:
        raise NotCells(UNEVEN)
    if n == len(new):
        ops = []
        for i in range(n):
            tag = "equal" if old[i] == new[i] else "replace"
            if ops and ops[-1][0] == tag:
                ops[-1][2] = ops[-1][4] = i + 1
            else:
                ops.append([tag, i, i + 1, i, i + 1])
    else:
        ops = SequenceMatcher(None, old, new, autojunk=False).get_opcodes()
    runs: list[tuple[int, int, int]] = []
    at, drawn, gone, shift, seen = [], [], [], 0, 0

    def keep(k0: int, k1: int) -> None:
        if k1 <= k0:
            return
        if runs and runs[-1][1] == k0 and runs[-1][2] == shift:
            runs[-1] = (runs[-1][0], k1, shift)
        else:
            runs.append((k0, k1, shift))

    for tag, i1, i2, j1, j2 in ops:
        if i2 < n and i2 > 0 and col.cells[i2 - 1] == col.cells[i2] and tag != "equal":
            raise NotCells(UNEVEN)
        if tag != "equal" and i1 and i2 > i1 and col.cells[i1 - 1] == col.cells[i1]:
            raise NotCells(UNEVEN)
        if tag == "equal":
            keep(seen, col.cells[i2 - 1] + 1)
            at += [k + shift for k in col.cells[i1:i2]]
            seen = col.cells[i2 - 1] + 1
            continue
        m = j2 - j1
        before = col.cells[i1 - 1] + 1 if i1 else 0
        after = col.cells[i2] if i2 < n else col.count
        if i2 == i1 and _left_out(col, before, after, new[j1:j2]):
            keep(seen, before)
            gone.append((before, after))
            at += [before + shift + j for j in range(m)]
            shift += m - (after - before)
            seen = after
        elif i2 > i1:
            first, last = col.cells[i1], col.cells[i2 - 1] + 1
            if m > i2 - i1:  # more than there was: also what was left out beside it
                extra = "".join(c for c in new[j1:j2] if c not in old[i1:i2])
                if _left_out(col, before, first, extra):
                    first = before
                elif _left_out(col, last, after, extra):
                    last = after
            keep(seen, first)
            gone.append((first, last))
            if m == i2 - i1 and len(set(col.cells[i1:i2])) == m:
                at += [k + shift for k in col.cells[i1:i2]]
            else:
                at += [first + shift + j for j in range(m)]
                shift += m - (last - first)
            seen = last
        else:
            if i1 == 0:
                seen = col.cells[0]
                keep(0, seen)
            at += [seen + shift + j for j in range(m)]
            shift += m
        drawn += [j for j in range(j1, j2) if not new[j].isspace()]
    keep(seen, col.count)
    return Plan(runs, at, drawn, gone, shift)


# ------------------------------------------------------------------ the strip: the cells side by side

def _wave(n: int, size: int) -> np.ndarray:
    """0, 1, .. size - 1, size - 1, .. 0, 0, 1, ..: a tile laid back to back."""
    k = np.arange(n) % (2 * size)
    return np.where(k < size, k, 2 * size - 1 - k)


def _paper_like(shape: tuple[int, int], band: np.ndarray, on: np.ndarray) -> np.ndarray:
    """Paper of the page, to put the strip on: the clear stretch beside the column."""
    free = ~cv2.dilate(on.astype(np.uint8), np.ones((3, 5), np.uint8)).any(axis=0)
    best, run = (0, 0), 0
    for c, clear in enumerate([*free, False]):
        if clear:
            run += 1
            continue
        if run > best[1] - best[0]:
            best = (c - run, c)
        run = 0
    if best[1] - best[0] >= 4:
        tile = band[:, best[0]:best[1]]
        return tile[_wave(shape[0], tile.shape[0])][:, _wave(shape[1], tile.shape[1])].copy()
    clear = ~cv2.dilate(on.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool)
    out = np.empty((*shape, 3), np.uint8)
    out[:] = np.median(band[clear], axis=0) if clear.any() else 255
    return out


@dataclass
class Strip:
    pixels: np.ndarray
    text: str
    chars: list[tuple[str, tuple[float, float, float, float], float]]
    quad: tuple
    cells: list[int]  # of the column, one for each character


def _strip(col: Column, band: Band, on: np.ndarray, off: int, items: list[tuple[str, int, int, int, int, float]]) -> Strip:
    """``items``: (char, cell, the row the cell's top is at, first and last row to take,
    confidence)."""
    h = w = pad = col.side
    off += col.half - w // 2  # the middle of the column
    paper = _paper_like((h + 2 * pad, w * len(items) + 2 * pad), band.pixels, on)
    chars = []
    for i, (ch, _cell, top, a, b, conf) in enumerate(items):
        a, b = max(a, top - pad, band.r0), min(b, top + h + pad, band.r1)
        if b > a:
            paper[pad + a - top:pad + b - top, pad + i * w:pad + (i + 1) * w] = \
                band.pixels[a - band.r0:b - band.r0, off:off + w]
            cols = np.nonzero(on[a - band.r0:b - band.r0, off:off + w].any(axis=0))[0]
        else:
            cols = []
        x0, x1 = (int(cols[0]), int(cols[-1]) + 1) if len(cols) else (0, w)
        chars.append((ch, (float(pad + i * w + x0), float(pad), float(pad + i * w + x1), float(pad + h)), conf))
    x0, x1 = pad, pad + w * len(items)
    return Strip(paper, "".join(c for c, *_ in items), chars, ((x0, pad), (x1, pad), (x1, pad + h), (x0, pad + h)),
                 [k for _c, k, *_ in items])


def _open(pixels: np.ndarray, col: Column, end: int) -> tuple[Band, int, np.ndarray]:
    """The column's band with paper around, where the text begins in it, and its ink."""
    pad = max(2 * col.half, col.side)
    b = Band(pixels, col.x, col.y, col.slope, col.half + pad, col.cuts[0] - 2 * col.side, end + 2 * col.side)
    on, _t = _dark(b.pixels, slice(max(0, col.cuts[0] - b.r0), col.cuts[-1] - b.r0), slice(pad, pad + 2 * col.half))
    return b, pad, on


def strip(pixels: np.ndarray, col: Column, chars) -> Strip:
    """The characters of the column that fill their cells, as a horizontal line."""
    b, off, on = _open(pixels, col, col.cuts[-1])
    items = [(c, k, col.top(k), col.cuts[k], col.cuts[k + 1], conf)
             for (c, _box, conf), k in zip(chars, col.cells) if fills_cell(c)]
    if not items:
        raise NotCells(UNEVEN)
    return _strip(col, b, on, off, items)


def reproduced(rec: dict, text: str, p: RenderParams, box: tuple[int, int, int, int], paper) -> np.ndarray:
    """The column drawn anew as it was fitted, on plain paper: the part ``box`` of the page."""
    from .text_renderer import composite

    col, (x0, y0, x1, y1) = Column.of(rec["column"]), box
    out = np.full((y1 - y0, x1 - x0, 3), paper, np.uint8)
    for ch, k in zip(text, col.cells):
        top = col.top(k)
        x = col.x + col.slope * (top + col.pitch / 2 - col.y) - col.side // 2 - col.side
        r = render(ch, p) if fills_cell(ch) else _vertical_form(ch, p)[0]
        out = composite(out, r, p, (x + rec["origin"][0] - x0, top + rec["origin"][1] - col.side - y0))
    return out


# ------------------------------------------------------------------ marks

RAISED = set("、。，．")
TURN = set("「」『』（）《》〈〉【】〔〕［］｛｝〖〗…—–―～：；")


def _vertical_form(ch: str, p: RenderParams) -> tuple[Rendered, bool]:
    """A mark as vertical text has it, and whether that is the font's own form of it."""
    r = render(ch, p.with_(vertical=True))
    if r.vertical or render("「", p.with_(vertical=True)).vertical:  # (！ stands as it does in a line)
        return r, True
    # none in the font: turned about the middle of its cell, or put in the other corner
    r = render(ch, p)
    cx, cy = r.origin[0] + r.advance / 2, r.origin[1] - 0.38 * p.size_px
    cov = r.coverage
    n = int(math.ceil(2 * p.size_px))
    if ch in TURN:
        m = np.float32([[0, -1, n / 2 + cy], [1, 0, n / 2 - cx]])
    elif ch in RAISED:
        ys, xs = np.nonzero(cov > 0.3)
        if not len(xs):
            return r, False
        mx, my = (xs[0:].min() + xs.max() + 1) / 2, (ys.min() + ys.max() + 1) / 2
        m = np.float32([[1, 0, n / 2 + (cx - mx) - mx], [0, 1, n / 2 + (cy - my) - my]])
    else:
        return r, False
    out = cv2.warpAffine(cov, m, (n, n))
    return Rendered(out, (n / 2 - r.advance / 2, n / 2 + 0.38 * p.size_px), r.advance, [0.0]), False


# ------------------------------------------------------------------ the edit

def _free_rows(on: np.ndarray, band: Band, off: int, col: Column, end: int, need: int, height: int) -> int:
    """Rows of clear paper below row ``end``, up to ``need``."""
    limit = min(end + need, height) - band.r0
    a = max(0, end - band.r0)
    rows = on[a:max(a, limit), off:off + 2 * col.half].sum(axis=1)
    hit = np.nonzero(rows >= 3)[0]
    free = int(hit[0]) if len(hit) else len(rows)
    return max(0, free - int(END_GAP * col.pitch)) if free < need else need


def new_quad(rec: dict, old: str, new: str) -> list[list[float]]:
    """The corners of the column as the edit leaves it."""
    col = Column.of(rec["column"])
    p = plan(col, old, new) if new.strip() else None
    end = max([*(p.at if p else ()), col.cells[0]]) + 1
    y0, y1 = col.top(col.cells[0]), col.top(end)
    x0, x1 = (col.x + col.slope * (y - col.y) for y in (y0, y1))
    h = col.half
    return [[x0 - h, y0], [x0 + h, y0], [x1 + h, y1], [x1 - h, y1]]


def edit(pixels: np.ndarray, rec: dict, old: str, new: str, p: RenderParams, allow_overflow: bool = False,
         dry_run: bool = False) -> tuple[RasterOutcome, np.ndarray | None]:
    """The page with ``new`` in the place of ``old``, as ``raster_edit.apply`` gives it.
    ``rec`` is the edit record: ``quad``, ``chars``, ``column``, ``origin`` (of the
    fitted line in the strip), ``donors``, ``marks``, ``colors``, ``inverted``."""
    col, inverted = Column.of(rec["column"]), rec.get("inverted", False)
    q = np.array(rec["quad"], np.float32)
    if seal_content(pixels, tuple(q.mean(axis=0)), q):  # judged on the colours as they are
        # LOCKED: a seal\'s own text, no way round it (also not ``force``); why: render/locked.py
        return RasterOutcome("seal_text", "this text is part of a seal; seals are not edited"), None
    if not new.strip():
        new = ""
    try:
        todo = plan(col, old, new) if new else Plan([], [], [], [(col.cells[0], col.cells[-1] + 1)], 0)
    except NotCells as e:
        return RasterOutcome("vertical", str(e)), None
    work = 255 - pixels if inverted else pixels
    grown = col.by(max(todo.shift, 0))
    b, off, on = _open(work, col, col.cuts[-1] + grown)
    before = b.pixels.copy()
    w = 2 * col.half
    moves = [r for r in todo.runs if r[2]]
    over = 0.0
    if todo.shift > 0:
        need = col.by(todo.shift)
        free = _free_rows(on, b, off, col, col.cuts[-1], need, pixels.shape[0])
        if free < need:
            over = float(need - free)
            if not allow_overflow or col.cuts[-1] + need > pixels.shape[0]:
                return RasterOutcome("overflow", f"the new text needs {over:.0f} px more than the free space", over), None

    # rows of the page that change: from the first cell touched to the last
    touched = [*todo.gone, *((k0 + min(s, 0), k1 + max(s, 0)) for k0, k1, s in moves),
               *((todo.at[j], todo.at[j] + 1) for j in todo.drawn)]
    changes = bool(touched)
    if changes:
        def cut(k: int) -> int:
            return col.cuts[k] if 0 <= k <= col.count else col.cuts[-1] + col.by(k - col.count)

        a, z = min(cut(k0) for k0, _ in touched), max(cut(k1) for _, k1 in touched)
        a, z = max(a, b.r0), min(z, b.r1)
        region = np.zeros(on.shape, np.uint8)
        region[a - b.r0:z - b.r0, off:off + w] = 255
        text = np.zeros(on.shape, np.uint8)
        text[max(0, col.cuts[0] - b.r0):col.cuts[-1] - b.r0, off:off + w] = 255
        ink = on.astype(np.uint8) * 255
        paper = _paper(b.pixels, ink, text)
        if _under_stamp(b.pixels, region, _line_ink_color(b.pixels, ink, text), paper):
            if not rec.get("ignore_stamp"):
                return RasterOutcome("stamp", "the text to change lies under a stamp or seal"), None
            if moves:  # part of the stamp would move along
                return RasterOutcome("stamp", STAMPED), None

        # rows no kept character takes: emptied, or drawn in
        free = np.zeros(b.r1 - b.r0, bool)
        free[a - b.r0:z - b.r0] = True
        for k0, k1, s in todo.runs:
            d = col.by(s)
            free[max(0, col.cuts[k0] + d - b.r0):max(0, col.cuts[k1] + d - b.r0)] = False
        whole = {k: c for c, k in zip(old, col.cells) if fills_cell(c)}
        drawn = {todo.at[j]: new[j] for j in todo.drawn}
        # a character replaced where it is needs no other pixels put there first
        stays = {k for k, c in drawn.items() if fills_cell(c) and k in whole
                 and free[max(0, col.cuts[k] - b.r0):col.cuts[k + 1] - b.r0].all()}
        wipe = free.copy()
        for k in stays:
            wipe[max(0, col.cuts[k] - b.r0):col.cuts[k + 1] - b.r0] = False
        try:
            _wipe(b, wipe, on, off, w, col, f"{rec['quad']}|{old}|{new}", ~free)
        except inpaint.ComplexBackground as e:
            return RasterOutcome("complex_background", str(e)), None
        for k0, k1, s in moves:
            d = col.by(s)
            r0, r1 = max(col.cuts[k0], b.r0), min(col.cuts[k1], b.r1 - max(d, 0))
            got = before[r0 - b.r0:r1 - b.r0, off:off + w]
            land = b.pixels[r0 + d - b.r0:r1 + d - b.r0, off:off + w]
            low = max(0, col.cuts[-1] - (r0 + d)) if over else len(got)
            land[:low] = got[:low]
            land[low:] = np.minimum(land[low:], got[low:])  # what stands below the column is not wiped out
        banked = _fill(b, before, on, off, col, todo, old, new, rec, p, whole, drawn, stays, free)
        if isinstance(banked, RasterOutcome):
            return banked, None
    else:
        banked = 0
    if rec.get("colors"):
        _recolor(b, off, col, todo, rec["colors"]["runs"])
    changed = (b.pixels != before).any(axis=2)
    if not (changed & b.inside).any():
        return RasterOutcome("ok", overflow_px=over, bbox=None), (None if dry_run else pixels.copy())
    ys, xs = b.rows[changed & b.inside], b.cols[changed & b.inside]
    bbox = (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)
    o = RasterOutcome("ok", overflow_px=over, bbox=bbox, banked=banked)
    if dry_run:
        return o, None
    if inverted:
        b.pixels = 255 - b.pixels
    out = pixels.copy()
    b.back(out, changed)
    return o, out


def _wipe(b: Band, rows: np.ndarray, on: np.ndarray, off: int, w: int, col: Column, seed: str, kept: np.ndarray) -> None:
    """Take the ink off the band where ``rows`` says, a cell at a time. The ink is told
    from the paper as in the whole column: a cell with a mark alone, beside others
    already empty, has too little of it to tell."""
    level = _level_of(b.pixels, on)
    keep = np.zeros(on.shape, np.uint8)  # characters beside: the soft edge of the wiping leaves them be
    keep[kept, off:off + w] = 255
    edges = np.flatnonzero(np.diff(np.concatenate(([0], rows.astype(np.int8), [0]))))
    reach = 2 * col.side
    for r0, r1 in zip(edges[::2], edges[1::2]):
        n = max(1, int(round((r1 - r0) / col.pitch)))
        marks = [int(round(r0 + (r1 - r0) * i / n)) for i in range(n + 1)]
        for a, z in zip(marks, marks[1:]):
            if not on[a:z, off:off + w].any():
                continue
            interrupt.check()
            y0, y1 = max(0, a - reach), min(len(rows), z + reach)
            crop = b.pixels[y0:y1].copy()
            ink = (_ink_gray(crop) <= level).astype(np.uint8) * 255
            region = np.zeros(ink.shape, np.uint8)
            region[a - y0:z - y0, off:off + w] = 255
            region = cv2.dilate(cv2.bitwise_and(region, cv2.dilate(ink, np.ones((3, 3), np.uint8))), _margin(3))
            b.pixels[y0:y1] = _erase_with_context(b.pixels, crop, region, ink, float(col.side),
                                                  zlib.crc32(f"{seed}|{a}".encode()), keep[y0:y1], (0, y0), level, False)


def _fill(b: Band, before: np.ndarray, on: np.ndarray, off: int, col: Column, todo: Plan, old: str, new: str, rec: dict,
          p: RenderParams, whole: dict[int, str], drawn: dict[int, str], stays: set[int],
          free: np.ndarray) -> int | RasterOutcome:
    """Draw the new characters in their cells; how many were copied from the page."""
    if not drawn:
        return 0
    w, h = 2 * col.half, col.side
    confs = {k: conf for (_c, _b, conf), k in zip(rec["chars"], col.cells)}

    def put(cell: int, source: int) -> None:
        """The pixels of the old cell ``source`` in ``cell``, on rows that are free."""
        d = col.top(cell) - col.top(source)
        for r in range(max(col.cuts[source], b.r0), min(col.cuts[source + 1], b.r1)):
            to = r + d - b.r0
            if 0 <= to < len(free) and free[to]:
                b.pixels[to, off:off + w] = before[r - b.r0, off:off + w]

    # Han and kana: another character of the column is replaced, by the editor of lines
    filled = {k: c for k, c in drawn.items() if fills_cell(c)}
    stood = {}
    for k in filled:
        if k not in stays:
            stood[k] = min(whole, key=lambda s: (whole[s] == filled[k], confs.get(s, 0) < 0.5, abs(s - k)))
            put(k, stood[k])
    banked = 0
    if filled:
        items, want = [], ""
        for k0, k1, s in todo.runs:
            d = col.by(s)
            for k in range(k0, k1):
                if k in whole:
                    items.append((k + s, whole[k], whole[k], col.top(k) + d, col.cuts[k] + d, col.cuts[k + 1] + d,
                                  confs.get(k, 1.0)))
        for k, c in filled.items():
            s = stood.get(k, k)
            d = col.top(k) - col.top(s)
            items.append((k, whole[s], c, col.top(k), col.cuts[s] + d, col.cuts[s + 1] + d, confs.get(s, 1.0)))
        items.sort(key=lambda t: t[0])
        want = "".join(t[2] for t in items)
        now = b.pixels
        lit, level = on.copy(), _level_of(before, on)
        for t in items:  # the ink where the cells are now
            r0, r1 = max(0, t[4] - b.r0), max(0, t[5] - b.r0)
            gray = _ink_gray(now[r0:r1]).astype(np.uint8)
            lit[r0:r1] = gray <= level
        st = _strip(col, b, lit, off, [(old_c, k, top, a, z, conf) for k, old_c, _c, top, a, z, conf in items])
        if want != st.text:
            geo = LineGeometry(st.quad, tuple(st.chars))
            o, got = apply(st.pixels, geo, st.text, want, p, tuple(rec["origin"]), "align_left", True, True, False,
                           True, donors=rec.get("donors"), ignore_stamp=True, fine=True)
            if o.status != "ok" or got is None:
                return o
            banked += o.banked
            mid, pad = off + col.half - h // 2, h
            diff = (got != st.pixels).any(axis=2)
            for i, t in enumerate(items):
                if t[1] == t[2]:
                    continue
                here = diff[:, pad + i * h:pad + (i + 1) * h]
                for r in np.nonzero(here.any(axis=1))[0]:
                    to = t[3] + int(r) - pad - b.r0
                    if 0 <= to < len(free) and free[to]:
                        b.pixels[to, mid:mid + h][here[r]] = got[r, pad + i * h:pad + (i + 1) * h][here[r]]
    rest = {k: c for k, c in drawn.items() if k not in filled}
    if not rest:
        return banked
    # marks, digits and letters: each in its cell, on clear paper
    shared = {k for k in col.cells if col.cells.count(k) > 1}
    text = np.zeros(on.shape, np.uint8)
    text[max(0, col.cuts[0] - b.r0):col.cuts[-1] - b.r0, off:off + w] = 255
    ink = on.astype(np.uint8) * 255
    gray = cv2.cvtColor(before, cv2.COLOR_BGR2GRAY)
    paper = float(np.mean(_paper(before, ink, text)))
    own = _stroke_color(before, gray, ink, text, float(h), paper)
    if own is not None and abs(paper - float(np.mean(own))) > abs(paper - float(np.mean(p.color))):
        p = p.with_(color=own)
    seen = _local_blur(gray, (ink > 0) & (text > 0), abs(paper - float(np.mean(p.color))))
    if 0 < seen < p.blur_sigma:
        p = p.with_(blur_sigma=seen)
    p = p.with_(rotation_deg=0.0)
    pen = Ink(before, ink, text, zlib.crc32(f"{rec['quad']}|{new}|marks".encode()), blur=p.blur_sigma)
    lent = rec.get("marks") or {}
    ox, oy = rec["origin"][0] - h, rec["origin"][1] - h  # the pen in a cell
    for k, c in rest.items():
        interrupt.check()
        same = [s for s, o_ in zip(col.cells, old) if o_ == c and s not in shared and confs.get(s, 0) >= 0.5]
        if same:
            put(k, min(same, key=lambda s: abs(s - k)))
            banked += 1
            continue
        top = col.top(k) - b.r0
        kept = b.pixels.copy()
        framed = (rec.get("donors") or {}).get(c)
        if framed and framed.get("picked"):  # the user's own choice, where the font would put it
            r = _vertical_form(c, p)[0]
            ys, xs = np.nonzero(r.coverage > 0.3)
            cx, cy = ((xs.min() + xs.max() + 1) / 2 - r.origin[0], (ys.min() + ys.max() + 1) / 2 - r.origin[1]) \
                if len(xs) else (r.advance / 2, -0.38 * p.size_px)
            if unicodedata.category(c)[0] not in "PS":
                cx = h / 2 - ox
            a, x0, y0, x1, y1 = _donor_alpha(framed, framed["ink_h"])
            b.pixels = pen.draw_alpha(b.pixels, a, int(round(off + col.half - h // 2 + ox + cx - (x0 + x1) / 2)),
                                      int(round(top + oy + cy - (y0 + y1) / 2)), p.color, copied=True)
            banked += 1
        elif c in lent:
            import base64

            a = cv2.imdecode(np.frombuffer(base64.b64decode(lent[c]["png"]), np.uint8), cv2.IMREAD_GRAYSCALE)
            b.pixels = pen.draw_alpha(b.pixels, a.astype(np.float32) / 255, off + col.half + lent[c]["dx"],
                                      top + lent[c]["dy"], p.color, copied=True)
            banked += 1
        elif unicodedata.category(c)[0] in "PS":
            r, _own = _vertical_form(c, p)
            b.pixels = pen.draw(b.pixels, r, p, (off + col.half - h // 2 + ox, top + oy))
        else:  # upright, in the middle of the column
            r = render(c, p)
            cols = np.nonzero((r.coverage > 0.3).any(axis=0))[0]
            mid = (cols[0] + cols[-1] + 1) / 2 - r.origin[0] if len(cols) else r.advance / 2
            b.pixels = pen.draw(b.pixels, r, p, (off + col.half - mid, top + oy))
        b.pixels[~free] = kept[~free]
    return banked


def _level_of(before: np.ndarray, on: np.ndarray) -> float:
    """The gray level the ink ``on`` was told by."""
    gray = _ink_gray(before)
    return float(gray[on].max()) if on.any() else 0.0


def lend_mark(pixels: np.ndarray, col: Column, chars, ch: str) -> dict | None:
    """A mark of this column for another one of the page: its ink, and where in a
    cell it stands (from the middle of the column and the top of the cell)."""
    import base64

    cells = [k for (c, _b, conf), k in zip(chars, col.cells)
             if c == ch and conf >= 0.85 and col.cells.count(k) == 1]
    if not cells:
        return None
    k = cells[0]
    b, off, _on = _open(pixels, col, col.cuts[-1])
    part = b.pixels[max(0, col.cuts[k] - b.r0):col.cuts[k + 1] - b.r0, off:off + 2 * col.half]
    gray = _ink_gray(part).astype(np.float32)
    if not gray.size:
        return None
    text = _ink_gray(b.pixels[:, off:off + 2 * col.half]).astype(np.float32)
    paper, dark = float(np.percentile(gray, 60)), float(np.percentile(text, 1))
    if paper - dark < 40:
        return None
    a = np.clip((paper - gray) / (paper - dark), 0, 1)
    a[a < 0.12] = 0
    ys, xs = np.nonzero(a > 0.3)
    if len(ys) < 4:
        return None
    y0, y1, x0, x1 = max(0, ys.min() - 2), ys.max() + 3, max(0, xs.min() - 2), xs.max() + 3
    ok, buf = cv2.imencode(".png", (a[y0:y1, x0:x1] * 255).astype(np.uint8))
    return {"png": base64.b64encode(buf.tobytes()).decode("ascii"), "dx": int(x0) - col.half,
            "dy": int(max(col.cuts[k], b.r0) + y0 - col.top(k))} if ok else None


def _recolor(b: Band, off: int, col: Column, todo: Plan, runs) -> None:
    """The characters of ``runs`` in another colour, as ``render.recolor`` does for a line."""
    from .recolor import ALPHA_FLOOR, _gray, _levels

    w = 2 * col.half
    rows = {}
    kept = {k + s: (col.cuts[k] + col.by(s), col.cuts[k + 1] + col.by(s)) for k0, k1, s in todo.runs for k in range(k0, k1)}
    for j, k in enumerate(todo.at):
        rows[j] = kept.get(k, (col.top(k), col.top(k + 1)))
    if not rows:
        return
    r0, r1 = max(0, min(a for a, _ in rows.values()) - b.r0), max(z for _, z in rows.values()) - b.r0
    part = b.pixels[r0:r1, off:off + w]
    gray = _gray(part)
    lv = _levels(gray)
    if lv is None:
        return
    paper, ink = lv
    alpha = np.clip((paper - gray) / (paper - ink), 0.0, 1.0)
    alpha[alpha < ALPHA_FLOOR] = 0.0
    solid = alpha > 0.8
    if not solid.any():
        return
    ink_bgr = np.median(part[solid].astype(np.float32), axis=0)
    out = part.astype(np.float32)
    for start, end, rgb in runs:
        bgr = np.array([rgb[2], rgb[1], rgb[0]], np.float32) * 255.0
        for j in range(max(0, int(start)), int(end)):
            if j in rows:
                a, z = max(0, rows[j][0] - b.r0 - r0), max(0, rows[j][1] - b.r0 - r0)
                out[a:z] = part[a:z].astype(np.float32) + alpha[a:z, :, None] * (bgr - ink_bgr)
    b.pixels[r0:r1, off:off + w] = np.clip(np.rint(out), 0, 255).astype(np.uint8)
