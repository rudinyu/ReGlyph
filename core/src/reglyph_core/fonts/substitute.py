"""A stand-in for a font that is not installed, or lacks the new characters
(architecture plan section 4, step 4): an installed face of the same class
(Ming, Hei, Kai; serif, sans, monospace) and weight that holds every character
and may be embedded. Only well-known text faces are chosen, never whatever
happens to cover the characters, and the choice depends only on the installed
fonts, so replaying an edit picks the same face.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Callable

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
# digits and amounts of a serif font, or one whose class is not known: Times New Roman,
# then STXihei, then SimHei, else bundled Liberation Serif
NUMERIC = ("timesnewromanps", "stxihei", "stheititclight", "stheitisclight", "simhei", "liberationserif")
CJK_LAST = ("arialunicodems",)
LATIN = {
    "serif": ("timesnewromanps", "timesroman", "times", "liberationserif"),
    "sans": ("arial", "helvetica", "liberationsans"),
    "mono": ("couriernewps", "courier", "liberationmono"),
}
# ... of a Chinese sans font (the first as thick as the original's own digits is taken)
NUMERIC_HEI = XIHEI + ("simhei",) + LATIN["sans"]
HEAVY = ("粗", "bold", "semibold", "demibold", "heavy", "black", "w6", "w7", "w8", "w9")
# Chinese font names (楷体, 標楷體, 微軟正黑體, 仿宋, 新細明體): these characters say the class
CHINESE_NAMES = (("楷", "kai"), ("黑圓圆蘋苹等", "sans"), ("宋明", "serif"))
# common fonts whose names do not say their class (keys as ``_key`` gives them; the short
# ones only at the beginning, as they may stand inside another name)
KNOWN = {
    "sans": ("dengxian", "youyuan", "segoe", "trebuchet", "aptos", "roboto", "candara", "corbel", "futura", "avenir",
             "myriad", "univers", "frutiger", "meiryo", "ubuntu", "sfpro", "lucidagrande", "geneva", "carlito", "arimo",
             "dotum", "gulim", "montserrat", "poppins", "nunito", "raleway", "akzidenz", "swiss721", "nimbussan"),
    "mono": ("menlo", "monaco", "sourcecode", "cousine"),
    "serif": ("mincho", "batang", "antiqua", "baskerville", "didot", "bodoni", "constantia", "schoolbook", "tinos",
              "caladea", "merriweather", "rockwell", "perpetua", "palatino", "nimbusrom"),
}
KNOWN_START = ("lato", "inter", "deng", "impact")  # sans
STEM_RATIO = 1.15  # strokes this much thicker or thinner than the original's are told apart ...
STEM_CLOSE = 10.0  # ... unless they differ by no more than this (1/1000 em)
LIGHT = ("light", "thin", "ultralight", "extralight", "w0", "w1", "w2")


def readable_name(name: str) -> str:
    """A font's name as text. A Chinese name in a PDF is often in the bytes of the
    writer's Windows code page: MuPDF gives those as lone surrogates, or one
    Latin-1 character each. The encoding is the one in which they are a font's name."""
    if any("\udc80" <= c <= "\udcff" for c in name):
        raw = name.encode("utf-8", "surrogateescape")
    elif any(c >= "\x80" for c in name) and all(c <= "\xff" for c in name):
        raw = name.encode("latin-1")
    else:
        return name
    for encoding in ("utf-8", "gb18030", "big5"):
        try:
            text = raw.decode(encoding)
        except UnicodeDecodeError:
            continue
        if any(c in text for signs, _cls in CHINESE_NAMES for c in signs):
            return text
    return raw.decode("latin-1")


def _key(name: str) -> str:
    return "".join(c for c in name.lower() if c.isalnum())


def _is_wide(ch: str) -> bool:
    return unicodedata.east_asian_width(ch) in "WF"


def _is_numeric(text: str) -> bool:
    """Digits with only punctuation, signs, currency symbols and spaces."""
    return any(c.isdigit() for c in text) and not any(c.isalpha() or _is_wide(c) for c in text)


def _region(k: str) -> str:
    """Chinese variant of the font with key ``k``."""
    return "SC" if any(s in k for s in ("simsun", "simhei", "yahei", "pingfangsc", "songtisc", "heitisc",
                                        "kaitisc", "cjksc", "gb2312", "dengxian", "youyuan", *"体华软圆简苹仪线")) else "TC"


def _named_class(k: str, wide: bool) -> str | None:
    """The class the name with key ``k`` says, or None when it says nothing."""
    if wide and any(s in k for s in ("kai", "biau")):
        return "kai"
    chinese = next((cls for signs, cls in CHINESE_NAMES if any(c in k for c in signs)), None)
    if chinese:
        return chinese if wide or chinese != "kai" else "serif"
    known = "sans" if k.startswith(KNOWN_START) else next(
        (cls for cls, names in KNOWN.items() if any(s in k for s in names)), None)
    if known == "mono" or not known and any(s in k for s in ("courier", "mono", "consol")):
        return "serif" if wide else "mono"
    if known:
        return known
    if any(s in k for s in ("hei", "gothic", "sans", "arial", "helvetica", "pingfang", "verdana", "calibri",
                            "tahoma")):
        return "sans"
    if any(s in k for s in ("ming", "song", "sun", "serif", "times", "roman", "georgia", "cambria", "garamond")):
        return "serif"
    return None


def _classify(base_font: str, wide: bool, looks: str | None = None) -> tuple[str, str]:
    """(class, Chinese variant) the original font's name suggests. ``looks``
    ("serif" or "sans", from the shape of its strokes) decides when the name
    says nothing."""
    k = _key(base_font)
    # unnamed or unknown: Ming is the usual Chinese text face
    return _named_class(k, wide) or looks or ("serif" if wide else "sans"), _region(k)


def _for_digits(k: str, looks: str | None) -> tuple[str, ...]:
    """The preference list for digits and amounts set in the font with key ``k``."""
    cls = _named_class(k, False) or looks
    if cls == "sans":
        chinese = any(s in k for s in ("hei", "gothic", "pingfang", "cjk", "hansans", "dengxian", "youyuan", *"黑圓圆蘋苹等"))
        return NUMERIC_HEI if chinese else LATIN["sans"] + NUMERIC_HEI
    return (LATIN["mono"] if cls == "mono" else ()) + NUMERIC + LATIN[cls or "sans"]


def is_kai(name: str) -> bool:
    """Whether a font's name says Kai (楷)."""
    return _classify(name, True)[0] == "kai"


def usual_faces(index: FontIndex, text: str) -> list[FontFace]:
    """The Song and Hei faces documents are most often set in, as installed, for
    a line of Chinese or of amounts: candidates for matching a line in an image."""
    if not any(_is_wide(c) for c in text) and not _is_numeric(text):
        return []
    found = []
    for name in ("SimSun", "SimHei"):
        # amounts without SimHei: Times New Roman, as for SimSun
        face = index.by_postscript_name(name) or substitute(index, "SimSun" if _is_numeric(text) else name, text)
        if face is not None and index.covers(face, text) and face.id not in {f.id for f in found}:
            found.append(face)
    return found


# typewriter faces, most like a typewriter's print first (Courier Prime is bundled)
TYPEWRITER = ("Courier Prime", "Courier New", "Courier")
TYPEWRITER_FACES = 4  # tried at most (each costs a fit)
MONO_SPREAD = 0.15  # steps between characters this even (interquartile range / median): a monospaced line


def monospaced(boxes) -> bool:
    """Whether a line's characters (boxes ``(x0, y0, x1, y1)``, in order) stand at
    an even pitch, as a typewriter's or a fax printer's do."""
    centres = [(b[0] + b[2]) / 2 for b in boxes]
    steps = sorted(b - a for a, b in zip(centres, centres[1:]) if b > a)
    if len(steps) < 4:
        return False
    med = steps[len(steps) // 2]
    q1, q3 = steps[len(steps) // 4], steps[(3 * len(steps)) // 4]
    return med > 0 and (q3 - q1) / med <= MONO_SPREAD


def typewriter_faces(index: FontIndex, text: str) -> list[FontFace]:
    """The upright regular and bold faces of the typewriter families, as installed:
    candidates for a monospaced line in an image, which matching by outline alone
    seldom ranks first (a typed line is blurred and uneven). Full-width forms
    (￥ as OCR reads it) count as covered by their half-width ones, as drawn."""
    text = unicodedata.normalize("NFKC", text)
    faces = index.faces()
    found = [f for fam in TYPEWRITER for f in faces
             if f.family == fam and not f.italic and index.covers(f, text)]
    return found[:TYPEWRITER_FACES]


def substitute(index: FontIndex, base_font: str, text: str, looks: str | None = None,
               stems: Callable[[FontFace], tuple[float, float] | None] | None = None,
               region: str | None = None) -> FontFace | None:
    """The installed face to draw ``text`` with in place of ``base_font``.

    The first family of the preference list that has a face of the original's
    weight; when none has, the nearest. ``stems`` gives the thickness of the
    original's strokes and of a face's (Chinese text, and digits of a sans font):
    a name says bold or not, but regular faces differ by half (SimHei against
    Microsoft JhengHei).
    ``region`` ("TC" or "SC"): the Chinese variant wanted, when not the original's."""
    wide = any(_is_wide(c) for c in text)
    cls, own_region = _classify(base_font, wide, looks)
    region = region or own_region
    wanted = CJK[(cls, region)] + CJK_LAST if wide else LATIN[cls]
    k = _key(base_font)
    if "xihei" in k:
        wanted = XIHEI + wanted
    numeric = _is_numeric(text)
    if numeric:
        wanted = _for_digits(k, looks)
    bold = any(s in k for s in HEAVY)
    italic = "italic" in k or "oblique" in k
    faces = [f for f in index.covering(text) if f.embeddable]
    families = [fam for start in wanted if (fam := [f for f in faces if _key(f.postscript_name).startswith(start)])]

    def heavy(f: FontFace) -> bool:
        return f.weight >= 600 or any(s in _key(f.postscript_name + f.style) for s in HEAVY)

    def rank(f: FontFace):
        name = _key(f.postscript_name + f.style)
        return (heavy(f) != bold, f.italic != italic, any(s in name for s in LIGHT) and bold,
                abs(f.weight - (700 if bold else 400)), len(f.postscript_name), f.postscript_name, f.path)

    if stems is not None and (wide or numeric and (_named_class(k, False) or looks) == "sans"):
        nearest: tuple[float, FontFace] | None = None
        for family in families:
            upright = [f for f in family if f.italic == italic] or family
            if not wide:  # its regular and its bold, not a narrow or rounded one that happens to be as thick
                upright = [min(of, key=rank) for b in (False, True) if (of := [f for f in upright if heavy(f) == b])]
            sized = [(max(a, b) / min(a, b), abs(a - b), f) for f in sorted(upright, key=rank)
                     if (s := stems(f)) is not None for a, b in (s,)]
            if not sized:
                continue
            ratio, apart, face = min(sized, key=lambda r: r[0])  # the first by rank of equals
            if ratio <= STEM_RATIO or apart <= STEM_CLOSE:
                return face
            if nearest is None or ratio < nearest[0]:
                nearest = ratio, face
        if nearest is not None:
            return nearest[1]
    best = [min(family, key=rank) for family in families]
    return next((f for f in best if heavy(f) == bold), best[0] if best else None)
