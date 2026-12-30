"""Matching normalisation for search (architecture plan section 10).

PDFs map the same visible character to different code points (ToUnicode
often gives U+00A0 for a space, or U+2011 or U+00AD for a hyphen, Spike A
finding 3), and
documents mix full-width and half-width forms. Search compares normalised
text, but never changes what is stored or written back.

The mapping is one character to one character, so a match position in the
normalised text is the same position in the original.
"""

from __future__ import annotations

_MAP: dict[int, str] = {
    0x00A0: " ", 0x2007: " ", 0x202F: " ", 0x3000: " ", 0x2002: " ", 0x2003: " ", 0x2009: " ",
    0x00AD: "-", 0x2010: "-", 0x2011: "-", 0x2012: "-", 0x2013: "-", 0x2212: "-", 0xFE63: "-", 0xFF0D: "-",
    0x2018: "'", 0x2019: "'", 0x201C: '"', 0x201D: '"',
}
# full-width ASCII (U+FF01..U+FF5E) -> ASCII
for cp in range(0xFF01, 0xFF5F):
    _MAP.setdefault(cp, chr(cp - 0xFEE0))

_TABLE = {k: v for k, v in _MAP.items()}

# what a font may call the glyph of a typed character: the same shape, another code point
SAME_GLYPH = {"-": "\u00ad\u2010\u2011", " ": "\u00a0"}
_HYPHENS = {ord(c): "-" for c in SAME_GLYPH["-"]}


def plain_hyphens(text: str) -> str:
    """``text`` with every hyphen as the one that is typed."""
    return text.translate(_HYPHENS)


def for_matching(text: str, case_sensitive: bool = False) -> str:
    out = text.translate(_TABLE)
    if not case_sensitive:
        # casefold may change lengths (ß -> ss); lower() keeps one-to-one for what PDFs contain
        out = "".join(c.lower() if len(c.lower()) == 1 else c for c in out)
    assert len(out) == len(text)
    return out
