"""A stand-in for a font that is not installed, or lacks the new characters
(architecture plan section 4, step 4): an installed face of the same class
(Ming, Hei, Kai; serif, sans, monospace) and weight that holds every character
and may be embedded. Only well-known text faces are chosen, never whatever
happens to cover the characters, and the choice depends only on the installed
fonts, so replaying an edit picks the same face.
"""

from __future__ import annotations

import unicodedata

from .index import FontFace, FontIndex

# PostScript name beginnings (lower case, letters and digits only), best first
CJK = {
    ("kai", "TC"): ("dfkaisb", "dfkaishu", "biaukaitc", "stkaititc", "twkai", "stkaiti", "kaiti"),
    ("kai", "SC"): ("stkaitisc", "kaiti", "stkaiti", "simkai"),
    # SimSun / SimHei when installed, else the bundled Noto CJK faces
    ("serif", "TC"): ("simsun", "nsimsun", "notoserifcjktc", "stsongtitc", "sourcehanseriftc", "pmingliu",
                      "mingliu", "lisongpro", "twsung", "stsongtisc", "stsong"),
    ("serif", "SC"): ("simsun", "nsimsun", "stsongtisc", "stsong", "sourcehanserifsc", "notoserifcjksc",
                      "notoserifcjktc"),
    ("sans", "TC"): ("simhei", "notosanscjktc", "sourcehansanstc", "microsoftjhenghei", "pingfangtc",
                     "stheititc", "liheipro"),
    ("sans", "SC"): ("simhei", "sourcehansanssc", "notosanscjksc", "microsoftyahei", "pingfangsc", "stheitisc",
                     "hiraginosansgb", "notosanscjktc"),
}
# STXihei (named STHeiti Light on macOS), else the bundled light sans
XIHEI = ("stxihei", "stheititclight", "stheitisclight", "notosanscjktclight")
# digits and amounts: Times New Roman, then STXihei, then SimHei, else bundled Liberation Serif
NUMERIC = ("timesnewromanps", "stxihei", "stheititclight", "stheitisclight", "simhei", "liberationserif")
CJK_LAST = ("arialunicodems",)
LATIN = {
    "serif": ("timesnewromanps", "timesroman", "times", "liberationserif"),
    "sans": ("arial", "helvetica", "liberationsans"),
    "mono": ("couriernewps", "courier", "liberationmono"),
}
HEAVY = ("bold", "semibold", "demibold", "heavy", "black", "w6", "w7", "w8", "w9")
LIGHT = ("light", "thin", "ultralight", "extralight", "w0", "w1", "w2")


def _key(name: str) -> str:
    return "".join(c for c in name.lower() if c.isalnum())


def _is_wide(ch: str) -> bool:
    return unicodedata.east_asian_width(ch) in "WF"


def _is_numeric(text: str) -> bool:
    """Digits with only punctuation, signs, currency symbols and spaces."""
    return any(c.isdigit() for c in text) and not any(c.isalpha() or _is_wide(c) for c in text)


def _classify(base_font: str, wide: bool, looks: str | None = None) -> tuple[str, str]:
    """(class, Chinese variant) the original font's name suggests. ``looks``
    ("serif" or "sans", from the shape of its strokes) decides when the name
    says nothing."""
    k = _key(base_font)
    region = "SC" if any(s in k for s in ("simsun", "simhei", "yahei", "pingfangsc", "songtisc", "heitisc",
                                          "kaitisc", "cjksc", "gb2312")) else "TC"
    if wide and any(s in k for s in ("kai", "biau")):
        return "kai", region
    if any(s in k for s in ("courier", "mono", "consol")):
        return ("serif" if wide else "mono"), region
    if any(s in k for s in ("hei", "gothic", "sans", "arial", "helvetica", "pingfang", "verdana", "calibri",
                            "tahoma")):
        return "sans", region
    if any(s in k for s in ("ming", "song", "sun", "serif", "times", "roman", "georgia", "cambria", "garamond")):
        return "serif", region
    if looks:
        return looks, region
    # unnamed or unknown: Ming is the usual Chinese text face
    return ("serif" if wide else "sans"), region


def usual_faces(index: FontIndex, text: str) -> list[FontFace]:
    """The Song and Hei faces documents are most often set in, as installed, for
    a line of Chinese or of amounts: candidates for matching a line in an image."""
    if not any(_is_wide(c) for c in text) and not _is_numeric(text):
        return []
    found = []
    for name in ("SimSun", "SimHei"):
        face = index.by_postscript_name(name) or substitute(index, name, text)
        if face is not None and index.covers(face, text) and face.id not in {f.id for f in found}:
            found.append(face)
    return found


def substitute(index: FontIndex, base_font: str, text: str, looks: str | None = None) -> FontFace | None:
    """The installed face to draw ``text`` with in place of ``base_font``."""
    wide = any(_is_wide(c) for c in text)
    cls, region = _classify(base_font, wide, looks)
    wanted = CJK[(cls, region)] + CJK_LAST if wide else LATIN[cls]
    k = _key(base_font)
    if "xihei" in k:
        wanted = XIHEI + wanted
    if _is_numeric(text):
        wanted = NUMERIC + wanted
    bold = any(s in k for s in HEAVY)
    italic = "italic" in k or "oblique" in k
    faces = [f for f in index.covering(text) if f.embeddable]
    for start in wanted:
        family = [f for f in faces if _key(f.postscript_name).startswith(start)]
        if family:
            def rank(f: FontFace):
                name = _key(f.postscript_name + f.style)
                heavy = f.weight >= 600 or any(s in name for s in HEAVY)
                return (heavy != bold, f.italic != italic, any(s in name for s in LIGHT) and bold,
                        abs(f.weight - (700 if bold else 400)), len(f.postscript_name), f.postscript_name, f.path)

            return min(family, key=rank)
    return None
