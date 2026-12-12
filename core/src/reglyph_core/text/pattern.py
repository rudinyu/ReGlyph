"""Regular-expression search and replacement templates.

A pattern is matched against the normalised text (``normalize.for_matching``
without lower-casing; case is handled by ``re.IGNORECASE``), so a pattern
finds the same characters a plain search does: a no-break space is a space,
a full-width digit is a digit. Characters of the pattern itself that
normalise to something else are turned into the escaped normalised
character, so a full-width 「（」 in a pattern is the literal 「(」 of the
text, never a group; escaped (``\\（``) it is the same literal.

``^`` and ``$`` anchor to the text of one text-show operator, which is often
a cell or part of a line rather than a whole line.

A replacement template refers to groups as ``\\1`` … ``\\99``, ``\\g<n>`` or
``\\g<name>`` and writes a backslash as ``\\\\``. Groups are filled from the
*original* text, not the normalised one, so full-width digits stay
full-width.
"""

from __future__ import annotations

import re

from .normalize import _MAP


class PatternError(ValueError):
    """The pattern or the replacement template is not valid."""


def _translate(query: str) -> str:
    """The pattern with every character that normalises to another turned
    into that character, escaped. An escape (backslash and the character
    after it) is kept as one piece, so ``\\（`` is the literal 「(」 and not a
    backslash followed by a group."""
    out, i = [], 0
    while i < len(query):
        c = query[i]
        if c == "\\" and i + 1 < len(query):
            nxt = query[i + 1]
            out.append(re.escape(_MAP[ord(nxt)]) if ord(nxt) in _MAP else c + nxt)
            i += 2
            continue
        out.append(re.escape(_MAP[ord(c)]) if ord(c) in _MAP else c)
        i += 1
    return "".join(out)


def compile_pattern(query: str, case_sensitive: bool) -> re.Pattern:
    src = _translate(query)
    try:
        rx = re.compile(src, 0 if case_sensitive else re.IGNORECASE)
    except re.error as e:
        raise PatternError(f"invalid regular expression: {e}") from None
    return rx


_TEMPLATE_PART = re.compile(r"\\(?:g<([^>]*)>|(\d{1,2})|(.))|\\$", re.S)


def check_template(template: str, rx: re.Pattern) -> None:
    """Raise PatternError if ``template`` names a group ``rx`` does not have."""
    _parts(template, rx)


def _parts(template: str, rx: re.Pattern) -> list[str | int]:
    out: list[str | int] = []
    pos = 0
    for m in _TEMPLATE_PART.finditer(template):
        out.append(template[pos:m.start()])
        pos = m.end()
        name, digits, other = m.groups()
        if name is not None:
            if name.isdigit():
                g = int(name)
            elif name in rx.groupindex:
                g = rx.groupindex[name]
            else:
                raise PatternError(f"unknown group name in the replacement: {name!r}")
        elif digits is not None:
            g = int(digits)
        elif other == "\\":
            out.append("\\")
            continue
        else:
            raise PatternError("a backslash in the replacement must start \\1, \\g<name> or \\\\")
        if g > rx.groups:
            raise PatternError(f"the replacement refers to group {g}; the pattern has {rx.groups}")
        out.append(g)
    out.append(template[pos:])
    return out


def expand(template: str, m: re.Match, original: str) -> str:
    """The replacement for one match: ``template`` with each group taken from
    ``original`` (same positions as the normalised text that was matched).
    A group that did not take part in the match gives an empty string."""
    return expand_spans(template, m.re, [m.span(g) for g in range(m.re.groups + 1)], original)


def expand_spans(template: str, rx: re.Pattern, spans: list[tuple[int, int]], original: str) -> str:
    """``expand`` for a match given as the spans of its groups (group 0 first),
    as a search in another process returns it."""
    out = []
    for part in _parts(template, rx):
        if isinstance(part, int):
            a, b = spans[part]
            out.append(original[a:b] if a >= 0 else "")
        else:
            out.append(part)
    return "".join(out)
