"""Which fonts a PDF uses, and which of them this computer does not have.

The report reads the font resources of every page (PyMuPDF ``get_fonts``) and
looks each font up in the local font index. Nothing here goes online: when a
font is missing the report says so and says what that costs; where to get the
font is left to the person, who is shown the exact name to look for.

A font is one of:

``installed``  a copy is installed here (editing can use all of its glyphs)
``missing``    not installed. ``embedded`` tells whether the file carries a
               subset of it (the page still looks right, but new characters
               cannot be set in it) or nothing at all (other viewers will
               substitute it as well)
``builtin``    needs nothing: one of the 14 standard PDF fonts, or a Type 3 font
               whose glyphs are drawn inside the file
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .index import FontFace, FontIndex
from .substitute import readable_name, substitute

# The 14 fonts every PDF viewer has built in (ISO 32000-1, 9.6.2.2), by their
# names without spaces, hyphens and case.
_STANDARD_14 = {
    "helvetica", "helveticabold", "helveticaoblique", "helveticaboldoblique",
    "timesroman", "timesbold", "timesitalic", "timesbolditalic",
    "courier", "courierbold", "courieroblique", "courierboldoblique",
    "symbol", "zapfdingbats",
}
# Families published under the SIL Open Font License (free to download and
# use). Only families whose license is known are listed; every other name is
# reported as "source unknown". Names are matched without spaces and hyphens.
_OPEN_LICENSE = ("notosans", "notoserif", "notosanscjk", "notoserifcjk", "sourcehansans", "sourcehanserif",
                 "sourcesans", "sourceserif", "sourcecode")

_SUBSET = re.compile(r"^[A-Z]{6}\+")


def _key(name: str) -> str:
    return "".join(c for c in name.lower() if c.isalnum())


def strip_subset_tag(name: str) -> str:
    """``ABCDEF+MingLiU`` -> ``MingLiU``."""
    return _SUBSET.sub("", name)


@dataclass
class DocFont:
    name: str  # base font name, subset tag removed
    kind: str  # Type1, TrueType, Type0, Type3, ...
    embedded: bool
    subset: bool
    pages: list[int] = field(default_factory=list)  # zero-based, ascending
    status: str = "missing"  # installed | missing | builtin
    installed_as: str = ""  # PostScript name of the local copy
    embeddable: bool = True  # the local copy's license allows embedding
    stand_in: str = ""  # PostScript name used instead when new text is typed
    free: bool = False  # the family is known to be freely downloadable


def _installed(index: FontIndex) -> dict[str, FontFace]:
    """Local faces by the names a PDF may use for them."""
    names: dict[str, FontFace] = {}
    for f in sorted(index.faces(), key=lambda f: (-f.glyph_count, f.path, f.index)):
        if f.postscript_name.startswith(".") or f.family.startswith("."):
            continue
        style = "" if f.style.lower() in ("regular", "normal", "roman", "book") else f.style
        # PDFs name a face by PostScript name, by family, or by full name ("Liberation Sans Regular")
        for n in (f.postscript_name, f.family + style, f.family + f.style):
            names.setdefault(_key(n), f)
    return names


def document_fonts(path: str, index: FontIndex) -> list[DocFont]:
    """The fonts of a PDF, each with where it is used and whether it is installed."""
    import pymupdf

    found: dict[tuple[str, str], DocFont] = {}
    with pymupdf.open(path) as doc:
        for number in range(doc.page_count):
            for entry in doc[number].get_fonts(full=True):
                ext, kind, basefont = entry[1], entry[2], entry[3]  # (xref, ext, type, basefont, ...)
                name = readable_name(strip_subset_tag(basefont or ""))
                if not name:
                    continue
                f = found.setdefault((name, kind), DocFont(
                    name=name, kind=kind, embedded=ext != "n/a" or kind == "Type3",
                    subset=bool(_SUBSET.match(basefont))))
                # one name can be embedded in one place and not in another
                f.embedded = f.embedded and (ext != "n/a" or kind == "Type3")
                f.subset = f.subset and bool(_SUBSET.match(basefont))
                if number not in f.pages:
                    f.pages.append(number)
    local = _installed(index)
    for f in found.values():
        k = _key(f.name)
        face = local.get(k)
        if face is not None:
            f.status, f.installed_as, f.embeddable = "installed", face.postscript_name, face.embeddable
        elif f.kind == "Type3" or k in _STANDARD_14:
            f.status = "builtin"
        else:
            f.free = any(k.startswith(p) for p in _OPEN_LICENSE)
            # the face that would stand in for it when text is typed in it
            sample = "合" if f.kind == "Type0" else "A"
            stand = substitute(index, f.name, sample)
            f.stand_in = stand.postscript_name if stand else ""
    return sorted(found.values(), key=lambda f: (f.pages[0], f.name))
