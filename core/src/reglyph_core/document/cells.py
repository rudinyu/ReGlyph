"""The cells of ruled tables (ADR 0023), found by geometry: no model, no guessing.

1. Rules that lie on one line are taken together, and rules that touch make a table.
2. All x and all y of a table's rules cut it into small boxes. Two boxes with no rule between them
   are one: merged cells come out by themselves.
3. What is closed on all sides and has four corners is a cell. It is *sure* when its sides are
   drawn nearly whole, nothing but bits of rule lies within it, no text runs over its sides, and it
   does not look like several rows of one column. Everything else is not sure, with the reason.

``page_rules`` reads the lines and boxes a PDF page draws. A table without rules is not looked for.
"""

from __future__ import annotations

import statistics
from collections import defaultdict
from dataclasses import dataclass, field

import numpy as np
import pymupdf

NEAR = 2.2  # points: rules closer than this lie on one line; ends about this close touch
SMALL = 8.0  # points: a cell is no smaller
TABLE = 50.0  # points: a table is larger than a big character with a box in it (田)
STROKE = 16.0  # points: a character's stroke is no longer
LONG = 40.0  # points: a stroke that is a rule, whatever stands beside it
DRAWN, WHOLE, STRAY = 0.5, 0.8, 0.2  # of a side: there is a rule; it is surely whole; it is none


@dataclass
class Rules:
    across: list[tuple[float, float, float]]  # y, x0, x1
    down: list[tuple[float, float, float]]  # x, y0, y1
    solids: list[tuple[float, float, float, float]] = field(default_factory=list)  # filled boxes, bars of a chart


@dataclass
class Cell:
    box: tuple[float, float, float, float]
    sure: bool
    why: str = ""  # broken | shape | rows | text | chart | dotted | guess
    quad: list = field(default_factory=list)


# ------------------------------------------------------------------ rules to cells

@dataclass
class Line:
    at: float
    parts: list[tuple[float, float]]  # what is drawn of it
    rules: list[tuple[float, float, float]]

    def near(self, a: float, b: float) -> float:
        """Its place between a and b: a page is never quite straight."""
        on = [(min(b, q) - max(a, p), at) for at, p, q in self.rules if min(b, q) > max(a, p)]
        return sum(w * at for w, at in on) / sum(w for w, _ in on) if on else self.at


def _lines(rules: list[tuple[float, float, float]], near: float) -> list[Line]:
    """Rules at the same height as one."""
    groups: list[list[tuple[float, float, float]]] = []
    for r in sorted(rules):
        if groups and r[0] - statistics.fmean(g[0] for g in groups[-1]) <= near:
            groups[-1].append(r)
        else:
            groups.append([r])
    out = []
    for g in groups:
        parts: list[list[float]] = []
        for _at, a, b in sorted(g, key=lambda r: r[1]):
            if parts and a <= parts[-1][1] + 2 * near:  # a gap no wider than a cell can be
                parts[-1][1] = max(parts[-1][1], b)
            else:
                parts.append([a, b])
        long = sum(b - a for _y, a, b in g)
        out.append(Line(sum(y * (b - a) for y, a, b in g) / long, [(a, b) for a, b in parts], g))
    return out


def _drawn(parts: list[tuple[float, float]], a: float, b: float, near: float) -> float:
    """How much of a side is drawn; its corners do not count, where a rule may stop short."""
    pad = min(near, 0.2 * (b - a))
    a, b = a + pad, b - pad
    return sum(max(0.0, min(b, q) - max(a, p)) for p, q in parts) / (b - a)


def _tables(r: Rules, near: float) -> tuple[list[Rules], list[tuple[float, float, float]]]:
    """Rules that touch each other, and the horizontal ones that touch none."""
    n, reach = len(r.across), 1.2 * near
    parent = list(range(n + len(r.down)))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, (y, x0, x1) in enumerate(r.across):
        for j, (x, y0, y1) in enumerate(r.down):
            if x0 - reach <= x <= x1 + reach and y0 - reach <= y <= y1 + reach:
                parent[root(i)] = root(n + j)
    # and those that go on from each other: the lower side of a merged cell, drawn in pieces
    for o, rules in ((0, r.across), (n, r.down)):
        order = sorted(range(len(rules)), key=lambda i: rules[i][0])
        for a, i in enumerate(order):
            for j in order[a + 1:]:
                if rules[j][0] - rules[i][0] > near:
                    break
                if max(rules[i][1], rules[j][1]) - min(rules[i][2], rules[j][2]) <= reach:
                    parent[root(o + i)] = root(o + j)
    groups: dict[int, Rules] = defaultdict(lambda: Rules([], []))
    for i, h in enumerate(r.across):
        groups[root(i)].across.append(h)
    for j, v in enumerate(r.down):
        groups[root(n + j)].down.append(v)
    return ([g for g in groups.values() if g.across and g.down],
            [h for g in groups.values() if not g.down for h in g.across])


def _strays(lines: list[Line], across: list[Line], unit: float) -> list[Line]:
    """Without what is short, alone and ends at no rule: a stroke of a character left on the picture."""
    def ends_on(at: float, end: float) -> bool:
        return any(abs(c.near(at - unit, at + unit) - end) < 1.6 * unit and any(p - 2 * unit <= at <= q + 2 * unit for p, q in c.parts)
                   for c in across)

    out = []
    for ln in lines:
        rules = []
        for r in ln.rules:
            goes_on = any(o is not r and max(o[1] - r[2], r[1] - o[2]) < SMALL * unit for o in ln.rules)
            if r[2] - r[1] > STROKE * unit or goes_on or ends_on(r[0], r[1]) and ends_on(r[0], r[2]):
                rules.append(r)
        out += _lines(rules, NEAR * unit) if len(rules) < len(ln.rules) else [ln]
    return out


def cells_of(r: Rules, unit: float, blanks, crossed, dotted=None) -> list[Cell]:
    """``unit``: pixels in a point. ``blanks(box, along)``: the runs of ink of a box along x (0) or
    y (1), as (start, end), to tell the columns of a table without rules between them, and rows.
    ``crossed(box)``: whether a text goes on over one of the sides. ``dotted(rules)``: whether
    those of a table are dotted, which a picture does not show surely."""
    near, out = NEAR * unit, []
    groups, alone = _tables(r, near)
    for g in groups:
        cells = _grid(g, unit, near, blanks)
        if any(abs(y - b[1]) < near and min(x1, b[2]) - max(x0, b[0]) > 0.8 * (b[2] - b[0])
               for b in r.solids for y, x0, x1 in g.across):
            for c in cells:
                c.sure, c.why = False, "chart"
        elif dotted and any(c.sure for c in cells) and dotted(g):
            for c in cells:
                c.sure, c.why = False, c.why or "dotted"
        out += cells
    for c in out:
        if c.sure and crossed(c.box):
            c.sure, c.why = False, "text"
    return out + _rows_only(alone, unit, near, blanks)


def _grid(g: Rules, unit: float, near: float, runs) -> list[Cell]:
    ys, xs = _lines(g.across, near), _lines(g.down, near)
    ys, xs = _strays(ys, xs, unit), _strays(xs, ys, unit)
    if not xs or not ys:
        return []
    # rules that all end at one place, with none across their ends: the table is open there
    whole = max(ln.parts[-1][1] - ln.parts[0][0] for ln in ys)
    wide = [ln for ln in ys if ln.parts[-1][1] - ln.parts[0][0] > 0.6 * whole]
    for side in (0, 1):
        ends = [ln.parts[0][0] if side == 0 else ln.parts[-1][1] for ln in wide]
        edge = statistics.median(ends)
        same = sum(abs(e - edge) <= 1.5 * near for e in ends)
        beyond = edge < xs[0].at - SMALL * unit if side == 0 else edge > xs[-1].at + SMALL * unit
        if beyond and same >= 3 and same >= 0.7 * len(ends):
            xs.insert(0 if side == 0 else len(xs), Line(edge, [(ys[0].at, ys[-1].at)], []))
    nx, ny = len(xs) - 1, len(ys) - 1
    if nx < 1 or ny < 1 or max(xs[-1].at - xs[0].at, ys[-1].at - ys[0].at) < TABLE * unit:
        return []
    top = np.array([[_drawn(ys[j].parts, xs[i].at, xs[i + 1].at, near) for i in range(nx)] for j in range(ny + 1)])
    left = np.array([[_drawn(xs[i].parts, ys[j].at, ys[j + 1].at, near) for i in range(nx + 1)] for j in range(ny)])
    label = -np.ones((ny, nx), int)
    found: list[Cell] = []
    for j0 in range(ny):
        for i0 in range(nx):
            if label[j0, i0] >= 0:
                continue
            k, todo, boxes, outside = label.max() + 1, [(j0, i0)], [], False
            label[j0, i0] = k
            sides, inner = [], []
            while todo:
                j, i = todo.pop()
                boxes.append((j, i))
                for v, b, a in ((top[j, i], j - 1, i), (top[j + 1, i], j + 1, i), (left[j, i], j, i - 1), (left[j, i + 1], j, i + 1)):
                    if v >= DRAWN:
                        sides.append(v)
                    elif not (0 <= b < ny and 0 <= a < nx):
                        outside = True
                    else:
                        inner.append(v)
                        if label[b, a] < 0:
                            label[b, a] = k
                            todo.append((b, a))
            if outside:
                continue
            j1, i1 = max(b[0] for b in boxes), max(b[1] for b in boxes)
            j0_, i0_ = min(b[0] for b in boxes), min(b[1] for b in boxes)
            x0, y0, x1, y1 = xs[i0_].at, ys[j0_].at, xs[i1 + 1].at, ys[j1 + 1].at
            box = (xs[i0_].near(y0, y1), ys[j0_].near(x0, x1), xs[i1 + 1].near(y0, y1), ys[j1 + 1].near(x0, x1))
            if min(box[2] - box[0], box[3] - box[1]) < SMALL * unit:
                continue
            why = ("shape" if len(boxes) != (j1 - j0_ + 1) * (i1 - i0_ + 1)
                   else "broken" if min(sides) < WHOLE or inner and max(inner) > STRAY else "")
            found.append(Cell(box, not why, why))
    if len(found) < 2:  # a frame around something, a tick box
        return []
    # three rows of text or more at the same heights in cells side by side: rows without rules between them
    rows: dict[int, list] = {}
    for a, c in enumerate(found):
        if c.box[3] - c.box[1] > 3 * SMALL * unit:
            x0, y0, x1, y1 = c.box
            rows[a] = [(p + q) / 2 for p, q in runs((x0 + near, y0 + near, x1 - near, y1 - near), 1)
                       if q - p > 3 * unit]
    for a, b in ((a, b) for a in rows for b in rows if a != b):
        if abs(found[a].box[1] - found[b].box[1]) < near and abs(found[a].box[3] - found[b].box[3]) < near \
                and sum(any(abs(p - q) < 2.5 * unit for q in rows[b]) for p in rows[a]) >= 3:
            for c in (found[a], found[b]):
                c.sure, c.why = False, "rows"
    return found


def _rows_only(alone, unit: float, near: float, runs) -> list[Cell]:
    out: list[Cell] = []
    left = [(ln.at, ln.parts[0][0], ln.parts[-1][1]) for ln in _lines(alone, near)]
    while left:
        first = left[0]
        same = [h for h in left if abs(h[1] - first[1]) < 2 * near and abs(h[2] - first[2]) < 2 * near]
        left = [h for h in left if h not in same]
        if len(same) < 3 or first[2] - first[1] < 3 * TABLE * unit:
            continue
        x0, x1, y0, y1 = first[1], first[2], same[0][0], same[-1][0]
        ink = runs((x0, y0, x1, y1), 0)
        cuts = [(a[1] + b[0]) / 2 for a, b in zip(ink, ink[1:]) if b[0] - a[1] > 5 * unit]
        if not cuts:
            continue
        xs = [x0, *cuts, x1]
        for (ya, *_), (yb, *_) in zip(same, same[1:]):
            out += [Cell((a, ya, b, yb), False, "guess") for a, b in zip(xs, xs[1:])]
    return out


# ------------------------------------------------------------------ the rules of a PDF page

MOST = 20000  # a page with more shapes than this is a drawing, not a form


def page_rules(page: pymupdf.Page) -> Rules:
    """What a page draws, in the coordinates of its glyphs (``/Rotate`` does not turn them)."""
    r = Rules([], [])
    solids: list[tuple[int, tuple[float, float, float, float]]] = []
    order: list[tuple[int, bool, tuple[float, float, float]]] = []  # (when it was drawn, is it across, the rule)

    def add(n: int, x0, y0, x1, y1) -> None:
        across = x1 - x0 >= y1 - y0
        rule = ((y0 + y1) / 2, x0, x1) if across else ((x0 + x1) / 2, y0, y1)
        (r.across if across else r.down).append(rule)
        order.append((n, across, rule))

    drawings = page.get_cdrawings()
    if len(drawings) > MOST:
        return r
    for n, d in enumerate(drawings):
        colour, fill = d.get("color"), d.get("fill")
        stroke = colour is not None and (d.get("stroke_opacity") or 0) > 0 and min(colour) < 0.93
        filled = fill is not None and (d.get("fill_opacity") or 0) > 0 and min(fill) < 0.97
        if not stroke and not filled:
            continue
        for item in d["items"]:
            if item[0] == "l" and stroke:
                (ax, ay), (bx, by) = item[1], item[2]
                if min(abs(ax - bx), abs(ay - by)) <= 0.01 * max(abs(ax - bx), abs(ay - by)):
                    add(n, min(ax, bx), min(ay, by), max(ax, bx), max(ay, by))
            elif item[0] == "re":
                x0, y0, x1, y1 = item[1]
                if min(x1 - x0, y1 - y0) < 3:  # a rule drawn as a thin box
                    add(n, x0, y0, x1, y1)
                else:
                    r.across += [(y0, x0, x1), (y1, x0, x1)]
                    r.down += [(x0, y0, y1), (x1, y0, y1)]
                    if filled:
                        solids.append((n, (x0, y0, x1, y1)))
    r.solids = _bars(solids, order)
    return r


def _bars(solids, order) -> list[tuple[float, float, float, float]]:
    """The filled boxes that are bars of a chart: they hide the grid behind them, or several stand
    on one line and are not equally high. The ground of a cell or a row does neither."""
    out = []
    for n, b in solids:
        x0, y0, x1, y1 = b
        if any(k < n and (y0 + NEAR < at < y1 - NEAR if across else x0 + NEAR < at < x1 - NEAR)
               and min(p1, x1 if across else y1) - max(p0, x0 if across else y0) > 0.8 * (x1 - x0 if across else y1 - y0)
               for k, across, (at, p0, p1) in order):
            out.append(b)
    for foot, free, side in ((3, 1, 0), (1, 3, 0), (0, 2, 1), (2, 0, 1)):  # standing, hanging, to the right, to the left
        line: dict[int, list] = defaultdict(list)
        for _n, b in solids:
            line[round(b[foot])].append(b)
        for v in line.values():
            v.sort(key=lambda b: b[side])
            apart = all(b[side] - a[side + 2] > NEAR for a, b in zip(v, v[1:]))
            if len(v) >= 3 and apart and len({round(b[free]) for b in v}) > len(v) / 2:
                out += v
    return out


def page_cells(page: pymupdf.Page) -> list[Cell]:
    """The cells of a PDF page as it is now, sure or not."""
    words = [w[:4] for w in page.get_text("words")] if not page.rotation else [
        tuple(pymupdf.Rect(w[:4]) * page.derotation_matrix) for w in page.get_text("words")]

    def runs(box, along: int) -> list[tuple[float, float]]:
        x0, y0, x1, y1 = box
        out: list[list[float]] = []
        for w in sorted((w for w in words if x0 < (w[0] + w[2]) / 2 < x1 and y0 < (w[1] + w[3]) / 2 < y1),
                        key=lambda w: w[along]):
            pad = 0.2 * (w[3] - w[1]) if along else 0.0
            a, b = w[along] + pad, w[along + 2] - pad
            if out and a <= out[-1][1]:
                out[-1][1] = max(out[-1][1], b)
            else:
                out.append([a, b])
        return [(a, b) for a, b in out]

    def crossed(box) -> bool:
        x0, y0, x1, y1 = box
        return any(w[1] < y1 - 2 and w[3] > y0 + 2 and any(w[0] < x - 2 and w[2] > x + 2 for x in (x0, x1))
                   for w in words)

    rules = page_rules(page)
    if not rules.across or not rules.down:
        return []
    cells = cells_of(rules, 1.0, runs, crossed)
    for c in cells:
        x0, y0, x1, y1 = c.box
        c.quad = [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]
    return cells
