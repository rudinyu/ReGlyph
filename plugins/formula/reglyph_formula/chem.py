r"""Chemical formulas and units, written as in LaTeX's mhchem, turned into plain LaTeX.

``ce`` takes what stands in ``\ce{...}``: ``2H2 + O2 -> 2H2O``, ``SO4^2-``,
``^{227}_{90}Th+``, ``A ->[\Delta] B``, ``CuSO4*5H2O``, ``N2 + 3H2 <=> 2NH3``.
``pu`` takes what stands in ``\pu{...}``: ``9.8 m/s2``, ``1.2e3 kg m^-3``.
The everyday part of mhchem, not all of it; what is not known is refused.
"""

from __future__ import annotations

import re

ARROWS = {"->": "rightarrow", "<-": "leftarrow", "<->": "leftrightarrow", "<=>": "rightleftharpoons",
          "<-->": "rightleftarrows", "→": "rightarrow", "←": "leftarrow", "⇌": "rightleftharpoons", "↔": "leftrightarrow"}
_ARROW = re.compile(r"(<-->|<=>|<->|->|<-|[→←⇌↔])")
_AMOUNT = re.compile(r"(\d+/\d+|\(\d+/\d+\)|\d*[.,]\d+|\d+|[a-z](?=[A-Z(\[]))(?=\s*[A-Za-z(\[{^_\\])")
UNICODE = {**{c: str(i) for i, c in enumerate("₀₁₂₃₄₅₆₇₈₉")}}
SUP = {**{c: str(i) for i, c in enumerate("⁰¹²³⁴⁵⁶⁷⁸⁹")}, "⁺": "+", "⁻": "-"}


class ChemError(ValueError):
    pass


def _group(s: str, i: int, open_: str = "{", close: str = "}") -> tuple[str, int]:
    """What stands in the brackets that open at ``i``, and where it goes on."""
    depth = 0
    for k in range(i, len(s)):
        if s[k] == "\\":
            continue
        if s[k] == open_ and (k == 0 or s[k - 1] != "\\"):
            depth += 1
        elif s[k] == close and (k == 0 or s[k - 1] != "\\"):
            depth -= 1
            if depth == 0:
                return s[i + 1:k], k + 1
    raise ChemError(f"a {open_} is not closed")


def _script(s: str, i: int) -> tuple[str, int]:
    """The raised or lowered part after ``^`` or ``_`` at ``i``."""
    i += 1
    if i >= len(s):
        raise ChemError("nothing follows the ^ or _")
    if s[i] == "{":
        inner, i = _group(s, i)
        return inner, i
    m = re.match(r"\\[A-Za-z]+|[0-9]+[+\-−]+|[+\-−]?[0-9]+|[+\-−]+|[A-Za-z.•*]", s[i:])
    if not m:
        raise ChemError("nothing follows the ^ or _")
    return m.group(0), i + m.end()


def _raised(t: str) -> str:
    return re.sub(r"[A-Za-z]{2,}", lambda m: r"\mathrm {" + m.group(0) + "}", t.replace("−", "-").replace("•", r"\bullet ")) \
        if "\\" not in t else t


def _plain(s: str) -> str:
    """Unicode subscripts and superscripts as they would be typed."""
    s = re.sub("[" + "".join(SUP) + "]+", lambda m: "^{" + "".join(SUP[c] for c in m.group(0)) + "}", s)
    return "".join(UNICODE.get(c, c) for c in s)


def _term(s: str) -> str:
    """One formula without blanks: an amount, isotopes, elements, charge."""
    out, i = [], 0
    m = _AMOUNT.match(s)
    if m:
        a = m.group(1).strip("()")
        out.append((r"\frac{%s}{%s}" % tuple(a.split("/")) if "/" in a else a) + r"\,")
        i = m.end()
    base = False  # something a number or a charge can belong to has come
    while i < len(s):
        c = s[i]
        if c in "^_":
            if c == "^" and i + 1 == len(s):
                out.append(r"\uparrow ")
                i += 1
                continue
            part, i = _script(s, i)
            if not base:  # ^{227}_{90}Th: stands before its element
                low = None
                if i < len(s) and s[i] in "^_" and s[i] != c:
                    other, i = _script(s, i)
                    part, low = (part, other) if c == "^" else (other, part)
                    out.append("{}_{%s}^{%s}" % (_raised(low), _raised(part)))
                else:
                    out.append("{}%s{%s}" % (c, _raised(part)))
            else:
                out.append("{}%s{%s}" % (c, _raised(part)))
        elif c == "\\":
            m = re.match(r"\\([A-Za-z]+|.)", s[i:])
            out.append(m.group(0) + " ")
            i += m.end()
            base = True
        elif c == "$":
            end = s.find("$", i + 1)
            if end < 0:
                raise ChemError("a $ is not closed")
            out.append("{" + s[i + 1:end] + "}")
            i, base = end + 1, True
        elif c == "{":
            inner, i = _group(s, i)
            out.append(r"\text{" + inner + "}")
            base = True
        elif c.isalpha():
            m = re.match(r"[A-Z][a-z]*|[a-z]+|.", s[i:])
            word = m.group(0)
            out.append((r"\mathrm {" if word.isascii() else r"\text{") + word + "}")
            i += m.end()
            base = True
        elif c.isdigit():
            m = re.match(r"\d+(?:[.,]\d+)?", s[i:])
            out.append(("_{%s}" if base else "%s") % m.group(0))
            i += m.end()
        elif c in "+-−":
            rest = s[i:]
            m = re.match(r"[+\-−]+$", rest) or (re.match(r"[+\-−](?=[)\]])", rest))
            if m and base:  # at the end: a charge
                out.append("{}^{%s}" % m.group(0).replace("−", "-"))
                i += m.end()
            elif c == "+":
                out.append("+")
                i += 1
                base = False
            else:  # between atoms: a bond
                out.append(r"\text{–}")
                i += 1
        elif c in "=#":
            out.append("=" if c == "=" else r"\equiv ")
            i += 1
        elif c in "([":
            inner, i = _group(s, i, c, ")" if c == "(" else "]")
            if c == "(" and inner in ("s", "l", "g", "aq"):
                out.append(r"\,(\mathrm {%s})" % inner if base else r"(\mathrm {%s})" % inner)
            else:
                out.append(c + _term_all(inner) + (")" if c == "(" else "]"))
            base = True
        elif c in "*.·":
            out.append(r"\cdot ")
            i += 1
            m = _AMOUNT.match(s, i)
            if m:
                out.append(m.group(1) + r"\,")
                i = m.end()
            base = False
        elif c in ",;:/|'":
            out.append(c + (r"\," if c in ",;" else ""))
            i += 1
        else:
            raise ChemError(f"\"{c}\" is not known in a chemical formula")
    return "".join(out)


def _term_all(s: str) -> str:
    return r"\ ".join(_term(p) for p in s.split()) if s.strip() else ""


def _split(s: str) -> list[str]:
    """At blanks outside of brackets and $...$."""
    out, depth, cur, math = [], 0, "", False
    for k, c in enumerate(s):
        if c == "$":
            math = not math
        if c in "{[(" and (k == 0 or s[k - 1] != "\\"):
            depth += 1
        elif c in "}])" and (k == 0 or s[k - 1] != "\\"):
            depth -= 1
        if c.isspace() and depth <= 0 and not math:
            if cur:
                out.append(cur)
            cur = ""
        else:
            cur += c
    return [*out, cur] if cur else out


def ce(source: str) -> str:
    s = _plain(source.strip())
    if not s:
        raise ChemError("there is nothing to draw")
    out, rest = [], s
    while rest:
        m = _ARROW.search(rest)
        # an arrow may stand without blanks, but not inside braces
        while m and rest[:m.start()].count("{") != rest[:m.start()].count("}"):
            m = _ARROW.search(rest, m.end())
        part, rest2 = (rest[:m.start()], rest[m.end():]) if m else (rest, "")
        for t in _split(part):
            if t in ("+", "−", "-"):
                out.append(" %s " % t.replace("−", "-"))
            elif t in ("v", "^", "↓", "↑"):
                out.append(r"\downarrow " if t in "v↓" else r"\uparrow ")
            elif t in ("=", "*", ".", "·"):
                out.append(" = " if t == "=" else r"\cdot ")
            elif t in ("(^)", "(v)"):
                out.append(r"\uparrow " if t == "(^)" else r"\downarrow ")
            else:
                if out and not out[-1].endswith(" "):
                    out.append(r"\ ")
                out.append(_term(t))
        if m:
            above = below = ""
            if rest2.startswith("["):
                above, k = _group(rest2, 0, "[", "]")
                rest2 = rest2[k:]
                if rest2.startswith("["):
                    below, k = _group(rest2, 0, "[", "]")
                    rest2 = rest2[k:]
            name = ARROWS[m.group(1)]
            if above or below:
                over = _term_all(above) if above else r"\ "
                if name == "rightarrow":
                    arrow = r"\xrightarrow%s{%s}" % ("[%s]" % _term_all(below) if below else "", over)
                elif name == "leftarrow":
                    arrow = r"\xleftarrow%s{%s}" % ("[%s]" % _term_all(below) if below else "", over)
                else:
                    arrow = r"\overset{%s}{\%s}" % (over, name)
                    if below:
                        arrow = r"\underset{%s}{%s}" % (_term_all(below), arrow)
            else:
                arrow = "\\" + name
            out.append(r"\; " + arrow + r"\; ")
        rest = rest2.strip()
    return "".join(out).strip()


def guess(text: str) -> str:
    """What OCR read of a chemical formula, as it would be typed: a draft for the user
    to check, since raised and lowered characters are read as ordinary ones."""
    s = re.sub(r"\s+", " ", _plain(text)).strip().replace("−", "-").replace("—", "-").replace("＋", "+")
    s = re.sub(r"\s*(<=>|⇌|<->|↔|->|→|<-|←)\s*", lambda m: " %s " % {"→": "->", "←": "<-", "⇌": "<=>", "↔": "<->"}.get(m.group(1), m.group(1)), s)
    s = re.sub(r"([A-Za-z)\]])\s+\((s|l|g|aq)\)", r"\1(\2)", s)
    s = re.sub(r"\be\s*-\s*(1?)(?=\s|$)", lambda m: "e^{-1}" if m.group(1) else "e-", re.sub(r"(\d)e\b", r"\1 e", s))
    s = re.sub(r"(\d) e(?=-|\^)", r"\1e", s)

    def charged(m: re.Match) -> str:
        body, digits, sign = m.groups()
        if re.fullmatch(r"\d*[A-Z][a-z]?", body) or body.endswith("]"):  # one element: the number is its charge (Cu2+)
            return f"{body}^{digits}{sign}"
        # several: the last of two digits is (SO42-), a single one counts atoms (NH4+)
        return f"{body}{digits[:-1]}^{digits[-1]}{sign}" if len(digits) > 1 else f"{body}{digits}^{sign}"

    s = re.sub(r"(?<![A-Za-z0-9(\[])((?:\d*[(\[]*[A-Z][a-z]?(?:\d*[A-Z(\[)\]][a-z]?)*))(\d*)([+-])(?=\s|$|\()", charged, s)
    s = re.sub(r"([+-]) \((s|l|g|aq)\)", r"\1(\2)", s)
    return re.sub(r"\)\+", ") +", s).strip()


_NUMBER = re.compile(r"\s*([+\-−±]?\s*\d+(?:[.,]\d+)?(?:\s*±\s*\d+(?:[.,]\d+)?)?)(?:[eE]([+\-−]?\d+))?\s*")


def pu(source: str) -> str:
    s = source.strip()
    m = _NUMBER.match(s)
    out = []
    if m:
        out.append(m.group(1).replace("±", r"\pm ").replace("−", "-"))
        if m.group(2):
            out.append(r"\times 10^{%s}" % m.group(2).replace("−", "-"))
        s = s[m.end():]
    unit, i = [], 0
    while i < len(s):
        c = s[i]
        if c.isspace():
            unit.append(r"\,")
            i += 1
        elif c in "*.·":
            unit.append(r"\cdot ")
            i += 1
        elif c == "/":
            unit.append("/")
            i += 1
        elif c == "%":
            unit.append(r"\%")
            i += 1
        elif c == "°" or c == "℃":
            unit.append(r"{}^\circ " + (r"\mathrm {C}" if c == "℃" else ""))
            i += 1
        elif c in "μµΩ":
            unit.append(r"\mu " if c != "Ω" else r"\Omega ")
            i += 1
        elif c == "^":
            part, i = _script(s, i)
            unit.append("^{%s}" % part.replace("−", "-"))
        elif c.isascii() and c.isalpha():
            m = re.match(r"([A-Za-z]+)([\-−]?\d+)?", s[i:])
            unit.append(r"\mathrm {%s}" % m.group(1) + ("^{%s}" % m.group(2).replace("−", "-") if m.group(2) else ""))
            i += m.end()
        elif c == "(" or c == ")":
            unit.append(c)
            i += 1
        else:
            raise ChemError(f"\"{c}\" is not known in a unit")
    if out and unit and not "".join(unit).startswith((r"\%", "{}^")):
        out.append(r"\,")
    if not out and not unit:
        raise ChemError("there is nothing to draw")
    return "".join(out + unit)


def expand(source: str) -> str:
    r"""LaTeX with each ``\ce{...}`` and ``\pu{...}`` written out."""
    out, i = [], 0
    for m in iter(lambda: re.compile(r"\\(ce|pu)\s*\{").search(source, i), None):
        inner, end = _group(source, m.end() - 1)
        out += [source[i:m.start()], "{" + (ce if m.group(1) == "ce" else pu)(inner) + "}"]
        i = end
    return "".join([*out, source[i:]])
