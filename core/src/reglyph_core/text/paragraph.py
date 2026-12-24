"""Which lines of a page belong to one paragraph (ADR 0022, step 3).

Pure functions on where the lines stand. The frame is that of the writing, made
level: ``left`` and ``right`` along the text, ``mid`` from line to line. Vertical
text comes in turned, so that its columns are lines from right to left.

Lines are taken for one paragraph only when print of one size runs on at an even
distance from one edge to the other: what cannot be told is not guessed at.
"""

from __future__ import annotations

import math
import re
import statistics
from dataclasses import dataclass

from .wrap import can_break

SIZE = 0.78  # characters smaller than this part of the others are other print
SIZE_LATIN = 0.68  # ... where a line may have no tall letters
EDGE = 0.6  # of a character: lines start at the same edge
INDENT = (0.8, 4.5)  # characters a first line may stand in
PITCH = 0.18  # how much the distance between lines may vary
APART = 2.6  # characters: lines further apart are not one paragraph
OVERLAP = 0.3  # of the shorter line: lines sharing this much stand one below the other
EVEN = 0.08  # characters: how far boxes may be off lines set at an even distance
SPARE = 0.35  # characters: room left by the inexact boxes of a line
REACH = 1.3  # characters: a line ending this near the edge is full; words are longer
REACH_LATIN = 0.2  # ... of the line's length
PIECES = 1.6  # characters: pieces of one line this close are one line (brackets leave room around them)
OPENING = set("（「『【《〈〔［｛“‘")  # they stand in the right half of their room
STOPS = "。．.；;：:！!？?"
ITEM = re.compile(r"\s*(?:[（(〔][一二三四五六七八九十百\d０-９a-zA-Z]{1,3}[)）〕]|"
                  r"[一二三四五六七八九十百]{1,3}[、.．)）]|[\d０-９]{1,2}[、.．)）](?![\d０-９])|[•●○■◆※＊*-]\s?)")


@dataclass(frozen=True)
class Row:
    text: str
    left: float
    right: float
    mid: float
    size: float  # the height of the print


LABEL = re.compile(r"\s*[^\s：:，。、；]{1,8}\s*[：:]")


@dataclass(frozen=True)
class Paragraph:
    lines: tuple[int, ...]  # from its first line to its last, as numbers of ``rows``
    left: float  # where its lines start (the first may stand in), and the furthest they go
    right: float
    pitch: float  # from line to line


def _latin(text: str) -> bool:
    return sum(ord(c) < 0x2E80 for c in text) > 0.7 * len(text)


def _same_print(a: Row, b: Row) -> bool:
    least = SIZE_LATIN if _latin(a.text) and _latin(b.text) else SIZE
    return min(a.size, b.size) >= least * max(a.size, b.size)


def _first_piece(row: Row) -> float:
    """How wide what a line starts with is, up to where it may be broken."""
    n = next((i for i in range(1, len(row.text)) if can_break(row.text, i)), len(row.text))
    wide = [1.0 if ord(c) > 0x2E7F else 0.5 for c in row.text]
    return (row.right - row.left) * sum(wide[:n]) / max(0.5, sum(wide))


def pieces(rows: list[Row]) -> list[list[int]]:
    """The rows that are pieces of one line, from left to right."""
    out: list[list[int]] = []
    for i in sorted(range(len(rows)), key=lambda i: rows[i].left):
        r = rows[i]
        for line in out:
            a = rows[line[-1]]
            big = max(a.size, r.size)
            mark = not any(c.isalnum() for c in r.text)  # its box is small, and low in the line
            if abs(a.mid - r.mid) < (0.6 if mark else 0.25) * big and (mark or _same_print(a, r)) \
                    and -0.3 * big < r.left - a.right < PIECES * big:
                line.append(i)
                break
        else:
            out.append([i])
    return out


def joined(quads: list[list]) -> list[list[float]]:
    """The quad (corners from the top left, clockwise) of a line whose pieces have ``quads``,
    from left to right. A full stop or a colon read by itself has a small, low box: the edges
    of the longest piece run on to its end instead, or the line would pass for smaller print."""
    def high(q) -> float:
        return (math.dist(q[0], q[3]) + math.dist(q[1], q[2])) / 2

    main = max(quads, key=lambda q: math.dist(q[0], q[1]))

    def end(q, i: int, j: int) -> list[list[float]]:
        if high(q) >= SIZE * high(main):
            return [list(q[i]), list(q[j])]
        x = (q[i][0] + q[j][0]) / 2
        out = []
        for a, b in ((main[0], main[1]), (main[3], main[2])):
            out.append([x, a[1] + (b[1] - a[1]) * (x - a[0]) / ((b[0] - a[0]) or 1.0)])
        return out

    (tl, bl), (tr, br) = end(quads[0], 0, 3), end(quads[-1], 1, 2)
    return [tl, tr, br, bl]


def _chain(rows: list[Row], k: int, step: int) -> list[int]:
    """The lines below (step 1) or above (-1) line ``k`` that run on from it."""
    out, at, pitch = [], k, None
    while True:
        a = rows[at]
        near = [i for i, r in enumerate(rows) if (r.mid - a.mid) * step > 0.3 * a.size
                and min(r.right, a.right) - max(r.left, a.left) > OVERLAP * min(r.right - r.left, a.right - a.left)]
        if not near:
            return out
        i = min(near, key=lambda i: abs(rows[i].mid - a.mid))
        b, gap = rows[i], abs(rows[i].mid - a.mid)
        if not _same_print(b, rows[k]) or gap > APART * a.size or \
                pitch is not None and abs(gap / pitch - 1) > PITCH or \
                abs(b.left - a.left) > INDENT[1] * a.size:
            return out
        out.append(i)
        pitch, at = pitch or gap, i


def find(rows: list[Row], k: int) -> Paragraph | None:
    """The paragraph line ``k`` is in, or None when there is no telling."""
    if not rows[k].text.strip():
        return None
    block = [*reversed(_chain(rows, k, -1)), k, *_chain(rows, k, 1)]
    here = block.index(k)
    if len(block) < 2:
        return None
    size = statistics.median(rows[i].size for i in block)
    gaps = [rows[b].mid - rows[a].mid for a, b in zip(block, block[1:])]
    pitch = statistics.median(gaps)
    # of the two chains one may have had another distance between its lines
    a = here
    while a > 0 and abs(gaps[a - 1] / pitch - 1) <= PITCH:
        a -= 1
    z = here
    while z < len(gaps) and abs(gaps[z] / pitch - 1) <= PITCH:
        z += 1
    block, here = block[a:z + 1], here - a
    if len(block) < 2:
        return None
    left = min(rows[i].left for i in block)
    if any(EDGE * size < rows[i].left - left < INDENT[0] * size for i in block):
        return None  # neither at the edge nor standing in: centred, or no paragraph at all
    right = max(rows[i].right for i in block)

    # the entries of a form: a name and a colon on most lines, whatever their length
    entries = sum(bool(LABEL.match(rows[i].text)) for i in block) * 2 > len(block)

    def starts(n: int) -> bool:
        r, before = rows[block[n]], rows[block[n - 1]]
        room = right - before.right
        # (a line may start with a number in the middle of a sentence)
        return r.left - left >= INDENT[0] * size or room > _first_piece(r) + SPARE * size \
            or entries and bool(LABEL.match(r.text)) or bool(ITEM.match(r.text)) and before.text.rstrip()[-1:] in STOPS

    a = here
    while a > 0 and not starts(a):
        a -= 1
    z = here
    while z + 1 < len(block) and not starts(z + 1):
        z += 1
    if a == z:
        return None  # a line of its own: a heading, an entry of a form
    # that there is an edge shows only where more than one line ends at it: the longest of
    # the entries of a form says nothing
    reach = max(REACH * size, REACH_LATIN * (right - left) if _latin("".join(rows[i].text for i in block)) else 0.0)
    if sum(abs(r.right - right) <= reach and _same_print(r, rows[k]) for r in rows) < 2:
        return None
    return Paragraph(tuple(block[a:z + 1]), left, right, pitch)


def even(mids: list[float], size: float) -> list[float]:
    """Where the lines of a paragraph stand, by the even distance between them: the box
    of a line with no y or g in it is a little higher than the next. Lines that are not
    that even are left as they were measured."""
    n = len(mids)
    if n < 3:
        return list(mids)
    a = (n - 1) / 2
    m = sum(mids) / n
    step = sum((i - a) * (y - m) for i, y in enumerate(mids)) / sum((i - a) ** 2 for i in range(n))
    fit = [m + (i - a) * step for i in range(n)]
    return fit if max(abs(x - y) for x, y in zip(fit, mids)) <= EVEN * size else list(mids)
