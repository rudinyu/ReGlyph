"""Spike A subset of the core data model (architecture plan section 9).

All coordinates are PDF user space: points, origin bottom-left.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


@dataclass(frozen=True)
class Quad:
    pts: tuple[tuple[float, float], ...]  # 4 points, user space

    @property
    def rect(self) -> tuple[float, float, float, float]:
        xs = [p[0] for p in self.pts]
        ys = [p[1] for p in self.pts]
        return min(xs), min(ys), max(xs), max(ys)


@dataclass(frozen=True)
class FontRef:
    source: str  # "embedded" for Spike A
    postscript_name: str  # without the ABCDEF+ subset tag
    subset_tag: str | None
    pdf_resource: str
    xref: int


@dataclass(frozen=True)
class TextStyle:
    font: FontRef
    size_pt: float
    fill: tuple[str, tuple[float, ...]]  # (colour space, components)


@dataclass(frozen=True)
class Glyph:
    char: str
    glyph_id: int
    quad: Quad


@dataclass(frozen=True)
class ContentRef:
    """Where a glyph's code lives in the page content."""

    stream_xref: int
    token_start: int
    token_end: int
    code_index: int  # index of the code within the string operand
    operator: str


@dataclass(frozen=True)
class HitResult:
    page: int
    glyph: Glyph
    style: TextStyle
    run_text: str  # text of the MuPDF span containing the glyph
    index_in_run: int
    number_range: tuple[int, int] | None  # [start, end) of the digit group in run_text
    content: ContentRef


class EditStatus(Enum):
    OK = "ok"
    MISSING_GLYPH = "missing_glyph"  # font subset cannot encode the new char
    OVERFLOW = "overflow"  # new glyph wider than the old one; not applied
    UNSUPPORTED = "unsupported"


@dataclass(frozen=True)
class EditResult:
    status: EditStatus
    old_char: str
    new_char: str
    width_delta_pt: float = 0.0
    detail: str = ""
