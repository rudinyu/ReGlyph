"""Breaking text into the lines of a text box.

Pure functions: widths come from the caller. Chinese text may break between
any two characters except where a punctuation mark would start or end a line
wrongly (kinsoku); Latin words and numbers stay whole unless one alone is
wider than the box.
"""

from __future__ import annotations

import unicodedata

NOT_AT_START = set("，。、；：？！）」』】》〉〕］｝”’…—～·,.;:?!)]}%％°℃々ー")
NOT_AT_END = set("（「『【《〈〔［｛“‘([{$¥￥€£@#＠")


def _wide(ch: str) -> bool:
    return unicodedata.east_asian_width(ch) in "WF"


def can_break(text: str, i: int) -> bool:
    """Whether a line may end before character ``i``."""
    if i <= 0 or i >= len(text):
        return False
    a, b = text[i - 1], text[i]
    if b.isspace():  # a blank stays at the end of its line
        return False
    if b in NOT_AT_START or a in NOT_AT_END:
        return False
    return a.isspace() or _wide(a) or _wide(b) or a == "-" and b.isalpha()


def wrap(text: str, widths: list[float], box: float | None) -> list[tuple[int, int]]:
    """``text`` as lines ``(start, end)`` no wider than ``box``, blanks at the
    end of a line not counted. Every character belongs to exactly one line. A
    piece that cannot be broken is cut where the box ends."""
    lines: list[tuple[int, int]] = []
    start, n = 0, len(text)
    while start < n:
        x, end = 0.0, start
        while end < n:
            w = widths[end]
            if box is not None and end > start and not text[end].isspace() and x + w > box + 1e-6:
                break
            x += w
            end += 1
        if end < n:
            cut = next((i for i in range(end, start, -1) if can_break(text, i)), None)
            end = cut if cut is not None else end
        lines.append((start, end))
        start = end
    return lines or [(0, 0)]
