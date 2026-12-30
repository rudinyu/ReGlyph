"""The spacing between letters that a PDF writes as numbers in its ``TJ`` arrays.

A number between two glyphs can be kerning (this pair only), letter spacing
(the same between all letters, by a program that does not use ``Tc``), or the
blank between two words. When text is replaced, letters that stay beside each
other keep what is between them; where a new letter comes in, the letters'
common spacing is used, and the blank between words stays a blank.

Everything here is in TJ units (1/1000 of the font size) and counts forwards:
a positive number moves the next glyph away.
"""

from __future__ import annotations

from difflib import SequenceMatcher
from statistics import median

APART = 200.0  # more than this beyond the letters' own spacing is a blank between words, not kerning
ALIKE = 30.0  # letter spacing differs by no more than this: programs round the places of the letters


def tracking(gaps: list[float]) -> float:
    """The spacing the ``gaps`` between letters have in common; 0 when they have
    none (then what is there is kerning, which a new letter does not take over)."""
    if not gaps:
        return 0.0
    mid = median(gaps)
    if len(gaps) == 1:  # kerning of one pair brings it together
        return mid if 0 < mid <= APART else 0.0
    return mid if sum(abs(g - mid) <= ALIKE for g in gaps) >= 0.75 * len(gaps) else 0.0


def letter_gaps(text: list[str], gaps: list[float], inner: list[bool]) -> list[float]:
    """The ``gaps`` (after each character) that stand between two letters.
    ``inner``: the character is drawn in one shape with the next."""
    return [g for i, g in enumerate(gaps[:-1])
            if not inner[i] and not text[i].isspace() and not text[i + 1].isspace()]


def respace(old: list[str], gaps: list[float], new: str, inner: list[bool], common: float, exact: bool) -> list[float]:
    """The spacing after each character of ``new``, which replaces ``old`` with
    ``gaps`` after its characters. ``inner``: the new character is drawn in one
    shape with the next. ``common``: the letters' ``tracking``. ``exact``: the
    letters that stay are drawn as wide as before, so their kerning fits still."""
    out = [0.0] * len(new)
    came_from: dict[int, int] = {}
    for i, j, n in SequenceMatcher(None, old, list(new), autojunk=False).get_matching_blocks():
        came_from.update((j + k, i + k) for k in range(n))
    stay = set(came_from.values())

    def at_blank(i: int) -> bool:
        return old[i].isspace() or old[i + 1].isspace()

    def apart(i: int) -> bool:
        return gaps[i] - common > APART

    for j in range(len(new) - 1):
        if inner[j]:
            continue
        i, k = came_from.get(j), came_from.get(j + 1)
        if i is not None and k == i + 1:
            out[j] = gaps[i] if exact or at_blank(i) or apart(i) else common
            continue
        beside = []  # the old gaps this one takes the place of
        if i is not None and i + 1 < len(old) and i + 1 not in stay:  # (else it goes to what follows the new text)
            beside.append(i)
        if k is not None and k > 0:
            beside.append(k - 1)
        blank = new[j].isspace() or new[j + 1].isspace()
        keep = [gaps[g] for g in beside if (blank if at_blank(g) else apart(g) and not blank)]
        if not keep and common and exact:  # the place's own share of the rounding, so that what follows stays put
            keep = [gaps[g] for g in beside if abs(gaps[g] - common) <= ALIKE][:1]
        out[j] = max(keep, default=common)
    return out
