r"""Formulas written the simple way, turned into LaTeX.

As one would type them in a message: ``(-b ± sqrt(b^2-4ac))/(2a)``,
``int_0^inf e^(-x^2) dx = sqrt(pi)/2``, ``vec F = m vec a``, ``[[a,b],[c,d]]``.
The rules are those of AsciiMath, for its common part: what stands in brackets
after ``/``, ``^``, ``_`` or a function belongs together, and those brackets are
not shown. Words are names (``alpha``, ``sin``, ``sqrt``); other letters are
variables, each by itself. Text in "quotes", and Chinese, is written as text.
"""

from __future__ import annotations

import re

from .chem import SUP, UNICODE, ChemError

GREEK = ("alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu nu xi pi rho sigma tau upsilon phi chi psi "
         "omega Gamma Delta Theta Lambda Xi Pi Sigma Upsilon Phi Psi Omega").split()
WORDS = {**{g: "\\" + g for g in GREEK}, "epsilon": r"\varepsilon", "phi": r"\varphi",
         "inf": r"\infty", "infinity": r"\infty", "oo": r"\infty", "nabla": r"\nabla", "grad": r"\nabla", "hbar": r"\hbar",
         "deg": r"{}^\circ", "degree": r"{}^\circ", "pm": r"\pm", "xx": r"\times", "times": r"\times", "cdot": r"\cdot",
         "approx": r"\approx", "ne": r"\ne", "le": r"\le", "ge": r"\ge", "to": r"\to", "in": r"\in", "notin": r"\notin",
         "subset": r"\subset", "union": r"\cup", "cap": r"\cap", "cup": r"\cup", "forall": r"\forall", "exists": r"\exists",
         "perp": r"\perp", "parallel": r"\parallel", "angle": r"\angle", "propto": r"\propto", "dots": r"\dots",
         "RR": r"\mathbb{R}", "NN": r"\mathbb{N}", "ZZ": r"\mathbb{Z}", "QQ": r"\mathbb{Q}", "CC": r"\mathbb{C}"}
BIG = {"sum": r"\sum", "prod": r"\prod", "int": r"\int", "iint": r"\iint", "iiint": r"\iiint", "oint": r"\oint", "lim": r"\lim"}
FUNCTIONS = ("arcsin arccos arctan sinh cosh tanh sin cos tan cot sec csc log ln exp det max min").split()
ACCENTS = {"vec": r"\vec", "hat": r"\hat", "bar": r"\overline", "dot": r"\dot", "ddot": r"\ddot", "tilde": r"\tilde"}
SIGNS = {"<=>": r"\Leftrightarrow", "->": r"\to", "<-": r"\leftarrow", "=>": r"\Rightarrow", "<=": r"\le", ">=": r"\ge",
         "!=": r"\ne", "~=": r"\approx", "~~": r"\approx", "+-": r"\pm", "-+": r"\mp", "...": r"\dots", "*": r"\cdot", "±": r"\pm", "×": r"\times",
         "÷": r"\div", "·": r"\cdot", "∞": r"\infty", "≤": r"\le", "≥": r"\ge", "≠": r"\ne", "≈": r"\approx", "→": r"\to",
         "⇒": r"\Rightarrow", "∂": r"\partial", "∇": r"\nabla", "°": r"{}^\circ", "−": "-", "<": r"\lt", ">": r"\gt", "∈": r"\in",
         "∑": r"\sum", "∫": r"\int", "∮": r"\oint", "√": "sqrt", "π": r"\pi", "%": r"\%", "&": r"\&", "#": r"\#"}
OPEN, CLOSE = {"(": ")", "[": "]", "{": "}"}, ")]}"
_TOKEN = re.compile(r'\s+|"[^"]*"|\d+(?:[.,]\d+)*|[A-Za-z]+|<=>|->|<-|=>|<=|>=|!=|~=|~~|\+-|-\+|\.\.\.|[\u3400-\u9fff\u3040-\u30ff\uac00-\ud7af]+|.')


def _words(run: str) -> list[str]:
    """A run of letters: one name, or a function and what follows it (sinx), or variables."""
    known = (*WORDS, *BIG, *FUNCTIONS, *ACCENTS, "sqrt", "cbrt", "root", "partial", "from", "abs")
    if run in known or re.fullmatch(r"d[a-z]", run):
        return [run]
    for name in sorted((*FUNCTIONS, "sqrt", "vec", "pi", "theta", "omega", "lambda", "Delta", "alpha", "beta", "gamma"), key=len, reverse=True):
        if run.startswith(name) and len(run) > len(name):
            return [name, *_words(run[len(name):])]
    return list(run)


def _tokens(s: str) -> list[str]:
    s = re.sub("[" + "".join(SUP) + "]+", lambda m: "^(" + "".join(SUP[c] for c in m.group(0)) + ")", s)
    s = re.sub("[" + "".join(UNICODE) + "]+", lambda m: "_(" + "".join(UNICODE[c] for c in m.group(0)) + ")", s)
    out = []
    for m in _TOKEN.finditer(s):
        t = m.group(0)
        if not t.isspace():
            out += _words(t) if t.isascii() and t.isalpha() else [t]
    return out


class _Parser:
    def __init__(self, tokens: list[str]):
        self.t, self.i = tokens, 0

    def peek(self) -> str:
        return self.t[self.i] if self.i < len(self.t) else ""

    def next(self) -> str:
        self.i += 1
        return self.t[self.i - 1]

    def many(self, stop: tuple[str, ...] = ()) -> str:
        out = []
        while self.peek() and self.peek() not in stop:
            if self.peek() in CLOSE:
                raise ChemError(f"a {self.peek()} has no opening bracket")
            out.append(self.fraction())
        return " ".join(out)

    def fraction(self) -> str:
        left, bare = self.scripted()
        while self.peek() == "/":
            self.next()
            if not self.peek():
                raise ChemError("nothing follows the /")
            right, bare_right = self.scripted()
            left = r"\frac{%s}{%s}" % (bare, bare_right)
            bare = left
        return left

    def scripted(self) -> tuple[str, str]:
        """One symbol with what is raised and lowered: as it stands, and without its brackets."""
        head = self.peek()
        base, bare = self.symbol()
        plain = True
        low = high = None
        if head in BIG and self.peek() == "from":
            self.next()
            low = self.many(("to", "→", "->")) if "to" in self.t[self.i:] else self.symbol()[1]
            if self.peek() == "to":
                self.next()
                high = self.symbol()[1]
        while self.peek() in ("_", "^"):
            op = self.next()
            if not self.peek():
                raise ChemError("nothing follows the ^ or _")
            sign = self.next() if self.peek() in "+-−" and self.i + 1 <= len(self.t) else ""
            part = (sign.replace("−", "-") + self.symbol()[1]) if self.peek() and (not sign or self.peek() not in (")", "+", "=")) else sign
            if op == "_" and low is None:
                low = part
            elif op == "^" and high is None:
                high = part
            else:
                raise ChemError(f"there are two {op} in a row")
        if low is not None or high is not None:
            plain = False
            base += ("_{%s}" % low if low is not None else "") + ("^{%s}" % high if high is not None else "")
        if head in FUNCTIONS and self.peek() and self.peek() not in "+-−*/=<>,;|)]}_^" and self.peek() not in SIGNS:
            # sin x/x is (sin x)/x: a function holds on to what follows it
            base += (r"\, " if not plain else " ") + self.scripted()[0]
            return base, base
        return base, bare if plain else base

    def argument(self) -> str:
        if not self.peek():
            raise ChemError("a command lacks what belongs to it")
        return self.symbol()[1]

    def symbol(self) -> tuple[str, str]:
        if not self.peek():
            raise ChemError("a command lacks what belongs to it")
        t = self.next()
        if t in OPEN:
            if t == "[" and self.peek() == "[":
                m = self.matrix()
                return m, m
            inner = self.many((")", "]", "}"))
            if not self.peek():
                raise ChemError(f"a {t} is not closed")
            end = self.next()
            show = {"{": r"\{", "}": r"\}"}
            return r"\left%s %s \right%s" % (show.get(t, t), inner, show.get(end, end)), inner
        if t in ("_", "^", "/"):
            raise ChemError(f"nothing stands before the {t}")
        s = self.named(t)
        return s, s

    def matrix(self) -> str:
        rows = []
        while self.peek() == "[":
            self.next()
            cells = [self.many((",", "]"))]
            while self.peek() == ",":
                self.next()
                cells.append(self.many((",", "]")))
            if not self.peek():
                raise ChemError("a [ is not closed")
            self.next()
            rows.append(" & ".join(cells))
            if self.peek() == ",":
                self.next()
        if self.peek() != "]":
            raise ChemError("a [ is not closed")
        self.next()
        return r"\begin{pmatrix}" + r" \\ ".join(rows) + r"\end{pmatrix}"

    def named(self, t: str) -> str:
        t = SIGNS.get(t, t)
        if t == "sqrt":
            return r"\sqrt{%s}" % self.argument()
        if t == "cbrt":
            return r"\sqrt[3]{%s}" % self.argument()
        if t == "root":
            n = self.argument()
            return r"\sqrt[%s]{%s}" % (n, self.argument())
        if t == "abs":
            return r"\left| %s \right|" % self.argument()
        if t == "partial":
            return r"\partial " + (self.symbol()[0] if re.fullmatch(r"[A-Za-z]", self.peek() or "") else "")
        if t in ACCENTS:
            return "%s{%s}" % (ACCENTS[t], self.argument())
        if t in BIG:
            return BIG[t]
        if t in FUNCTIONS:
            return "\\" + t
        if t in WORDS:
            return WORDS[t]
        if t.startswith('"'):
            return r"\text{%s}\ " % re.sub(r"([{}\\$&#%_^])", r"", t.strip('"'))
        if re.fullmatch(r"d[a-z]", t):
            return r"\,d" + t[1] if self.peek() != "/" and (self.i < 2 or self.t[self.i - 2] != "/") else "d" + t[1]
        if len(t) > 1 and not t.isascii():
            return r"\text{%s}" % t
        if t == "from":
            raise ChemError("from can only follow a sum, an integral or a limit")
        return t


def to_latex(source: str) -> str:
    """LaTeX of a formula written the simple way. What holds a backslash is LaTeX already."""
    if "\\" in source:
        return source
    if source.count('"') % 2:
        raise ChemError('a " is not closed')
    p = _Parser(_tokens(source))
    return re.sub(r" +", " ", p.many()).strip()
