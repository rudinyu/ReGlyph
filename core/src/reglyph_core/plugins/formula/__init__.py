"""Formula plugin: LaTeX mathematics, physics and (mhchem) chemistry, set by ziamath.

ziamath and its parts (ziafont, latex2mathml) are pure Python under the MIT
licence and use no network; the letters are STIX Two Math's (OFL). Characters
that font lacks, Chinese above all, come from the Noto font shipped with ReGlyph.
What is drawn are outlines: they look the same everywhere and need no font in
the document.
"""

from __future__ import annotations

import re
import threading
import xml.etree.ElementTree as ET
from importlib.metadata import version

from .. import Drawing, FormulaError
from . import chem, simple

MAX_SOURCE = 2000
MAX_DEPTH = 40
SIZE = 100.0  # drawn at this size, then scaled to 1: the engine rounds to 1/1000
MML = "{http://www.w3.org/1998/Math/MathML}"
FOREIGN = 0x200000  # glyph numbers from here on are characters of the Noto font

_PATH = re.compile(r"([MLQCZ])([^MLQCZ]*)")


def load() -> FormulaPlugin:
    return FormulaPlugin()


def _make_font():
    """The engine's math font, taking what it lacks from the Noto font."""
    import importlib.resources as res

    from fontTools.pens.recordingPen import DecomposingRecordingPen
    from fontTools.ttLib import TTFont
    from ziafont.fonttypes import BBox
    from ziafont.glyph import SimpleGlyph
    from ziafont.svgpath import Cubic, Lineto, Moveto, Point, Quad
    from ziamath.mathfont import MathFont

    from ...fonts.index import bundled_font_dir

    class Font(MathFont):
        _other = None

        def _noto(self):
            if self._other is None:
                f = bundled_font_dir() / "NotoSerifCJKtc-Regular.otf"
                if not f.is_file():
                    self._other = (None, {}, None, 1.0)
                else:
                    tt = TTFont(str(f), lazy=True)
                    self._other = (tt, tt.getBestCmap(), tt.getGlyphSet(),
                                   self.info.layout.unitsperem / tt["head"].unitsPerEm)
            return self._other

        def glyphindex(self, char: str) -> int:
            gid = super().glyphindex(char)
            if not gid and len(char) == 1 and ord(char) in self._noto()[1]:
                return FOREIGN + ord(char)
            return gid

        def glyph_fromid(self, glyphid: int):
            if glyphid < FOREIGN:
                return super().glyph_fromid(glyphid)
            if glyphid not in self._glyphs:
                _tt, cmap, glyphs, k = self._noto()
                pen = DecomposingRecordingPen(glyphs)
                glyphs[cmap[glyphid - FOREIGN]].draw(pen)
                ops, xs, ys = [], [], []
                for op, pts in pen.value:
                    p = [Point(x * k, y * k) for x, y in pts]
                    xs += [q.x for q in p]
                    ys += [q.y for q in p]
                    if op == "moveTo":
                        ops.append(Moveto(*p))
                    elif op == "lineTo":
                        ops.append(Lineto(*p))
                    elif op == "curveTo":
                        ops.append(Cubic(*p))
                    elif op == "qCurveTo" and len(p) == 2:
                        ops.append(Quad(*p))
                box = BBox(min(xs), max(xs), min(ys), max(ys)) if xs else BBox(0, 0, 0, 0)
                self._glyphs[glyphid] = SimpleGlyph(glyphid, ops, box, self)
            return self._glyphs[glyphid]

        def advance(self, glyph: int, glyph2: int | None) -> int:
            if glyph >= FOREIGN:
                _tt, cmap, glyphs, k = self._noto()
                return round(glyphs[cmap[glyph - FOREIGN]].width * k)
            return super().advance(glyph, None if glyph2 is not None and glyph2 >= FOREIGN else glyph2)

    with res.as_file(res.files("ziamath.fonts") / "STIXTwoMath-Regular.ttf") as f:
        return Font(str(f), SIZE)


def _depth(source: str) -> int:
    deep = now = 0
    for c in source:
        now += (c == "{") - (c == "}")
        deep = max(deep, now)
    return deep


def _plain_text(e: ET.Element, caret: bool) -> str:
    """The formula on one line: (a+b)/2, x^2, Zn2+ (``caret`` False)."""
    tag = e.tag.replace(MML, "")
    parts = [_plain_text(c, caret) for c in e]

    def held(s: str) -> str:
        return s if len(s) <= 1 or re.fullmatch(r"[\w.]+", s) else f"({s})"

    def up(s: str) -> str:
        s = s.replace(" ", "")
        return (f"^{held(s)}" if caret else s) if s else ""

    if tag in ("mi", "mn", "mo", "mtext", "ms"):
        s = (e.text or "").strip("\n")
        s = "".join(c for c in s if c.isprintable())
        if tag != "mo":
            return s
        return f" {s} " if s and s in "+=→←⇌↔<>≤≥≈" else "−" if s == "-" else s
    if tag == "mspace":
        return " "
    if tag == "mfrac" and len(parts) == 2:
        return f"{held(parts[0])}/{held(parts[1])}"
    if tag == "msqrt":
        return "√" + held("".join(parts))
    if tag == "mroot" and len(parts) == 2:
        return f"{parts[1]}√{held(parts[0])}"
    if tag == "msup" and len(parts) == 2:
        return parts[0] + up(parts[1])
    if tag in ("msub", "munder") and len(parts) == 2:
        return parts[0] + (f"_{held(parts[1])}" if caret and parts[1] else parts[1])
    if tag in ("msubsup", "munderover") and len(parts) == 3:
        return parts[0] + (f"_{held(parts[1])}" if caret and parts[1] else parts[1]) + up(parts[2])
    if tag == "mtr":
        return " ".join(parts) + "; "
    return "".join(parts)


class FormulaPlugin:
    name = "formula"
    license = "MIT, OFL-1.1"

    def __init__(self):
        import ziamath
        from ziamath.tex import tex2mml

        ziamath.config.svg2 = False  # plain paths
        self.version = "ziamath " + version("ziamath")
        self._tex2mml = tex2mml
        self._font = _make_font()
        self._lock = threading.Lock()  # the engine keeps state in its font
        self._done: dict[tuple[str, str], Drawing] = {}

    def guess(self, text: str) -> tuple[str, str]:
        """A draft of the formula that OCR read as ``text``, and its notation."""
        if re.search(r"[→⇌←]|->|<=>|\((?:s|l|g|aq)\)|\b(?:[A-Z][a-z]?\d*){2,}\b", text):
            return chem.guess(text), "chem"
        return " ".join(text.split()), "simple"

    def draw(self, source: str, notation: str = "math") -> Drawing:
        key = (notation, source)
        with self._lock:
            if key not in self._done:
                while len(self._done) >= 64:
                    self._done.pop(next(iter(self._done)))
                self._done[key] = self._draw(source, notation)
            return self._done[key]

    @staticmethod
    def latex(source: str, notation: str) -> str:
        """The formula as LaTeX (with mhchem), to be shown and taken elsewhere."""
        try:
            return simple.to_latex(source) if notation == "simple" else r"\ce{%s}" % source.strip() if notation == "chem" else source
        except chem.ChemError as e:
            raise FormulaError(str(e)) from e
        except RecursionError as e:
            raise FormulaError("the formula is nested too deeply") from e

    def _mathml(self, source: str, notation: str) -> ET.Element:
        if len(source) > MAX_SOURCE:
            raise FormulaError("the formula is too long")
        if _depth(source.translate(str.maketrans("([)]", "{{}}")) if notation != "math" else source) > MAX_DEPTH:
            raise FormulaError("the formula is nested too deeply")
        if source.count("{") - source.count(r"\{") != source.count("}") - source.count(r"\}"):
            raise FormulaError("the braces { } do not match")
        try:
            tex = chem.ce(source) if notation == "chem" else chem.expand(self.latex(source, notation))
        except chem.ChemError as e:
            raise FormulaError(str(e)) from e
        if not tex.strip():
            raise FormulaError("there is nothing to draw")
        # & separates cells, and breaks the engine's output outside of a table
        if "&" in tex.replace(r"\&", "") and r"\begin" not in tex:
            raise FormulaError("& can only stand in a matrix or a table")
        tex = tex.replace("<", r"\lt ").replace(">", r"\gt ") if r"\begin" not in tex else tex
        try:
            root = ET.fromstring(self._tex2mml(tex))
        except RecursionError as e:
            raise FormulaError("the formula is nested too deeply") from e
        except Exception as e:  # noqa: BLE001  the converter's errors are named for what is wrong
            raise FormulaError(_reason(e)) from e
        for el in root.iter():
            m = re.search(r"\\[A-Za-z]+", el.text or "")
            if m:
                raise FormulaError(f"the command {m.group(0)} is not known")
        return root

    def _draw(self, source: str, notation: str) -> Drawing:
        from ziamath import Math

        root = self._mathml(source, notation)
        missing = [c for el in root.iter() for c in (el.text or "")
                   if c.isprintable() and not c.isspace() and not self._font.glyphindex(c) and c not in "⁡⁢⁣"]
        if missing:
            raise FormulaError("no font has " + " ".join(dict.fromkeys(missing)))
        from ziamath import zmath

        zmath.loadedfonts["reglyph"] = self._font
        try:
            m = Math(root, size=SIZE, font="reglyph")
            svg = ET.Element("svg")
            m.drawon(svg)
        except RecursionError as e:
            raise FormulaError("the formula is nested too deeply") from e
        except Exception as e:  # noqa: BLE001
            raise FormulaError(_reason(e)) from e
        paths = _paths(svg)
        if not paths:
            raise FormulaError("there is nothing to draw")
        xs = [v for p in paths for _, c in p for v in c[0::2]]
        ys = [v for p in paths for _, c in p for v in c[1::2]]
        left = min(xs)
        if left:
            paths = [tuple((op, tuple(v - left if k % 2 == 0 else v for k, v in enumerate(c))) for op, c in p) for p in paths]
        text = re.sub(r"\s+", " ", _plain_text(root, notation != "chem" and r"\ce" not in source)).strip(" ;")
        return Drawing(tuple(paths), max(xs) - left, max(0.0, max(ys)), max(0.0, -min(ys)), text)


def _reason(e: Exception) -> str:
    name = re.sub(r"Error$", "", type(e).__name__)
    known = {"MissingSuperScriptOrSubscript": "nothing follows the ^ or _", "DoubleSubscripts": "there are two _ in a row",
             "DoubleSuperscripts": "there are two ^ in a row", "ExtraLeftOrMissingRight": r"a \left has no \right",
             "MissingEnd": r"a \begin has no \end", "NoAvailableTokens": "there is nothing to draw",
             "DenominatorNotFound": "a fraction needs two parts", "NumeratorNotFound": "a fraction needs two parts",
             "Assertion": "a command lacks what belongs to it"}
    return known.get(name, "the formula cannot be read")


def _paths(svg: ET.Element) -> list[tuple]:
    """Filled paths at size 1 with y up; quadratic curves raised to cubic ones."""
    k, out = 1 / SIZE, []
    for e in svg.iter():
        if e.tag == "rect" and e.get("fill") not in ("none", None):
            x, y, w, h = (float(e.get(a, "0")) for a in ("x", "y", "width", "height"))
            out.append((("m", (x * k, -y * k)), ("l", ((x + w) * k, -y * k)), ("l", ((x + w) * k, -(y + h) * k)),
                        ("l", (x * k, -(y + h) * k)), ("h", ())))
        elif e.tag == "path" and e.get("d"):
            ops, at = [], (0.0, 0.0)
            for op, args in _PATH.findall(e.get("d")):
                v = [float(a) for a in args.replace(",", " ").split()]
                p = [(v[i] * k, -v[i + 1] * k) for i in range(0, len(v) - 1, 2)]
                if op == "M":
                    ops.append(("m", p[0]))
                elif op == "L":
                    ops.append(("l", p[0]))
                elif op == "C":
                    ops.append(("c", (*p[0], *p[1], *p[2])))
                elif op == "Q":
                    q, z = p
                    ops.append(("c", (at[0] + 2 / 3 * (q[0] - at[0]), at[1] + 2 / 3 * (q[1] - at[1]),
                                      z[0] + 2 / 3 * (q[0] - z[0]), z[1] + 2 / 3 * (q[1] - z[1]), *z)))
                else:
                    ops.append(("h", ()))
                if p:
                    at = p[-1]
            out.append(tuple(ops))
        elif e.tag not in ("svg", "g", "rect", "path"):
            raise FormulaError("the formula cannot be read")
    return out
