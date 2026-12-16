"""Search in recognised (OCR) lines.

A match lies within one recognised line, as a native match lies within one run
of text. Characters are compared in the same normalised form as native text
(``for_matching``), and blanks are ignored on both sides: the recogniser leaves
out the spaces between scripts and can add one inside a number. Traditional and
Simplified forms are different characters here as everywhere; nothing is
converted.
"""

from __future__ import annotations

from typing import NamedTuple, Sequence

from .normalize import for_matching


class Span(NamedTuple):
    start: int  # in the line's text
    end: int
    uncertain: bool  # a character matched only by one of its other possible readings


def find_spans(text: str, query: str, case_sensitive: bool = False,
               alternatives: Sequence[Sequence[str]] | None = None) -> list[Span]:
    """Where ``query`` is in ``text``, left to right, not overlapping.
    ``alternatives``: for each character, what else it may be."""
    norm = for_matching(text, case_sensitive)
    at = [i for i, c in enumerate(norm) if not c.isspace()]  # the characters compared
    want = [c for c in for_matching(query, case_sensitive) if not c.isspace()]
    if not want:
        return []
    other = None
    if alternatives is not None and len(alternatives) == len(text):
        other = [{for_matching(a, case_sensitive) for a in alternatives[i]} for i in at]
    out, k = [], 0
    while k + len(want) <= len(at):
        uncertain = False
        for j, c in enumerate(want):
            if norm[at[k + j]] == c:
                continue
            if other is None or c not in other[k + j]:
                break
            uncertain = True
        else:
            out.append(Span(at[k], at[k + len(want) - 1] + 1, uncertain))
            k += len(want)
            continue
        k += 1
    return out


def span_rect(quad, char_quads, length: int, start: int, end: int) -> list[float]:
    """The box [x0, y0, x1, y1] of characters [start, end) of a line of ``length``
    characters: from the characters' own quads, or a share of the line's when
    they are not known one by one. The recogniser's character boxes can start
    late after a blank, so the box reaches a little into free space beside it."""
    if len(char_quads) == length and all(len(q) == 4 for q in char_quads[start:end]):
        pts = [p for q in char_quads[start:end] for p in q]
        (x0, y0), (x1, y1) = quad[0], quad[1]
        if abs(y1 - y0) < 0.2 * abs(x1 - x0):  # a level line; others keep their boxes
            left, right = min(p[0] for p in pts), max(p[0] for p in pts)
            reach = 0.3 * (max(p[1] for p in pts) - min(p[1] for p in pts))
            before = max((p[0] for q in char_quads[start - 1:start] for p in q), default=min(p[0] for p in quad))
            after = min((p[0] for q in char_quads[end:end + 1] for p in q), default=max(p[0] for p in quad))
            pts += [(min(left, max(left - reach, before)), pts[0][1]), (max(right, min(right + reach, after)), pts[0][1])]
    else:
        a, b = start / max(1, length), end / max(1, length)
        (tl, tr, br, bl) = quad

        def between(p, q, t):
            return p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t

        pts = [between(tl, tr, a), between(tl, tr, b), between(bl, br, b), between(bl, br, a)]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return [min(xs), min(ys), max(xs), max(ys)]
