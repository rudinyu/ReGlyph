"""Number edit mode (architecture plan section 12).

When the user edits a number, ReGlyph tells how the document would write it (what
is written is what was typed; the edit box offers this as a hint). That is the way
the original was written:
thousands separators, number of decimals, currency symbol and its position,
percent sign, negative style (minus sign or parentheses) and full-width
digits. ``parse_format`` reads the style from the original text and
``apply_format`` writes a new value in that style.

Numbers are written in more ways than one: 1,234.56 (Taiwan, China, Japan, the
US), 1.234,56 (Germany, Spain, Brazil), 1 234,56 (France, Poland), 1'234.50
(Switzerland) and 12,34,567 (India), and some languages separate the thousands
from five digits on only. No rule goes by country here: the document says how it
writes numbers. What the original leaves open (980 becoming 1250) the figures of
its column answer, then those of the page (``Seen``); what they leave open too
stays as typed. A number that starts with a zero is no amount (a telephone
number, a code) and is never reformatted.

The edited value itself is never rounded silently: if the user types more
decimals than the original had, the original's decimal count is widened. Nor are
decimals added against what was typed: 297029.70 in place of 99009.900990099 (the
raw result of a division, not a format) stays as it is, and so does 3 in place of
2.5 in a column of 10, 2.5 and 1, as quantities and unit prices are written.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field, replace
from decimal import Decimal, localcontext
from functools import lru_cache

FULLWIDTH = str.maketrans("０１２３４５６７８９，．－＋％", "0123456789,.-+%")
TO_FULLWIDTH = str.maketrans("0123456789,.-+%", "０１２３４５６７８９，．－＋％")
MINUS_SIGNS = "-−‒–－"
SPACES = "\u00a0\u202f\u2009"  # that do not break a line; an ordinary space may as well part two numbers
APOSTROPHES = "'’"

_CODES = r"(?<![A-Za-z])(?:RMB|NTD|USD|TWD|CNY|EUR|CHF|GBP|JPY|KRW|HKD|SGD|INR|Rs\.?|Rp\.?|RM)"
_PRE = rf"NT\$|US\$|HK\$|R\$|S\$|A\$|C\$|{_CODES}|[$¥￥€£₩₹฿₫₱]"
_POST_COMMA = r"€|(?:EUR|zł|Kč|Ft|kr|PLN|CZK|HUF|SEK|NOK|DKK)(?![A-Za-z])"  # where the comma is the decimal mark
_POST = rf"元|圓|円|원|₫|CHF(?![A-Za-z])|{_POST_COMMA}"


@dataclass(frozen=True)
class Style:
    """The marks a document writes its numbers with."""

    group: str = ","  # between the thousands; "" when not known
    point: str = "."
    indian: bool = False  # 12,34,567


STANDARD = Style()


@dataclass(frozen=True)
class NumberFormat:
    grouping: bool | None  # 1,234; None = original too short to tell (< 1000)
    decimals: int
    prefix: str  # currency before the digits, including a following space if any
    suffix: str  # %, 元 ...
    negative_parens: bool  # (1,234)
    minus: str  # the minus character used, e.g. "-" or "−"
    explicit_plus: bool
    fullwidth: bool
    style: Style = STANDARD
    digits: int = 1  # before the decimal mark
    code: bool = False  # starts with a zero: no amount
    unsure: bool = False  # 1.234, and nothing says whether that is more or less than two

    @property
    def amount(self) -> bool:
        """Whether it is written as a sum of money or a measure, not as a bare whole number."""
        return self.decimals > 0 or bool((self.prefix + self.suffix).strip().strip("%"))


@dataclass
class Count:
    """How some numbers are written: their whole parts with separators or without, and with how many decimals."""

    four: list[int] = field(default_factory=lambda: [0, 0])  # of four digits
    more: list[int] = field(default_factory=lambda: [0, 0])
    places: Counter[int] = field(default_factory=Counter)  # numbers by their decimals

    def add(self, fmt: NumberFormat) -> None:
        if not fmt.code and not fmt.unsure:
            self.places[fmt.decimals] += 1
        if fmt.digits >= 4 and not fmt.code and not fmt.unsure:
            (self.four if fmt.digits == 4 else self.more)[0 if fmt.grouping else 1] += 1

    def as_needed(self, decimals: int) -> bool:
        """Whether each has the decimals it needs, not all as many as this one."""
        return self.places.total() > 1 and 2 * self.places[decimals] < self.places.total()

    def says(self, digits: int, group: str) -> bool | None:
        """Whether a number of so many digits gets separators; None: they do not agree or do not tell."""
        with_, without = self.four if digits == 4 else self.more
        if with_ or without:
            return None if with_ and without else with_ > 0
        with_, without = self.more if digits == 4 else self.four
        if digits > 4:  # what four digits have, more have; without there, they may still have them
            return True if with_ and not without else None
        if without and not with_:
            return False
        # 12.345 says nothing of 1234 in Spanish, Polish or Portuguese; with commas both have them
        return True if with_ and not without and group == "," else None


@dataclass
class Seen:
    """What the page says of how its numbers are written."""

    style: Style | None = None
    column: Count = field(default_factory=Count)
    page: Count = field(default_factory=Count)  # of its amounts: years and codes have no separators anywhere

    def groups(self, digits: int, group: str, amount: bool) -> bool | None:
        said = self.column.says(digits, group)
        return self.page.says(digits, group) if said is None and amount else said


# ------------------------------------------------------------------ reading

def _shapes(style: Style | None) -> Iterator[tuple[str, Style | None, bool]]:
    """The ways a number can be written, the surest first: the pattern of its
    digits, the marks it shows (None: those of the page) and whether it is sure of them."""
    end = r"(?!\d)"
    known = style is not None
    yield rf"\d{{1,3}}(?:(?P<nb>[{SPACES}])\d{{3}})(?:(?P=nb)\d{{3}})*{end}(?:[.,]\d+)?", Style("nb"), True
    yield rf"(?<![\d.,])\d{{1,3}}(?: \d{{3}})+,\d{{1,2}}{end}", Style(" ", ","), True
    if known and style.group and style.group in SPACES + " ":
        yield rf"(?<![\d.,])\d{{1,3}}(?: \d{{3}})+{end}(?:{re.escape(style.point)}\d+)?", Style(" ", style.point), True
    yield rf"\d{{1,3}}(?:(?P<ap>[{APOSTROPHES}])\d{{3}})(?:(?P=ap)\d{{3}})*{end}(?:[.,]\d+)?", Style("ap"), True
    yield rf"\d{{1,3}}(?:\.\d{{3}})+,\d+", Style(".", ","), True
    yield rf"\d{{1,3}}(?:\.\d{{3}}){{2,}}(?!\.?\d)", Style(".", ","), True
    yield rf"\d{{1,2}}(?:,\d{{2}})+,\d{{3}}{end}(?:\.\d+)?", Style(",", ".", True), True
    if known and style.point == ",":
        if style.group == ".":
            yield rf"\d{{1,3}}(?:\.\d{{3}})+{end}", Style(".", ","), True
        yield r"\d+,\d+(?![\d,])", None, True
    yield rf"\d+,\d{{1,2}}(?=\s?(?:%|{_POST_COMMA}))", Style("", ","), True
    yield r"\d{4,},\d{1,2}(?![\d,])", Style("", ","), True
    yield rf"\d{{1,3}}(?:,\d{{3}})+{end}(?:\.\d+)?", Style(",", ".", bool(known and style.indian)), True
    if not known:
        yield rf"[1-9]\d{{0,2}}\.\d{{3}}{end}", STANDARD, False
    yield r"\d+(?:\.\d+)?", None, True


@lru_cache(maxsize=64)
def _patterns(style: Style | None) -> tuple[re.Pattern, tuple[tuple[re.Pattern, Style | None, bool], ...]]:
    shapes = [(re.compile(p), s, sure) for p, s, sure in _shapes(style)]
    any_ = "|".join(f"(?:{p})" for p, _, _ in _shapes(style))
    return re.compile(
        r"(?P<open>\()?"
        r"(?P<sign>(?<![0-9A-Za-z])[-+−‒–])?"  # not the dash of 02-12345678 or AB-123
        rf"(?:(?P<pre>{_PRE})\s?(?P<sign2>[-+−‒–])?)?"
        rf"(?P<num>{any_})"
        r"(?:\s?(?P<pct>%))?"
        rf"(?:\s?(?P<post>{_POST}))?"
        r"(?P<close>\))?"), tuple(shapes)


def _read(text: str, at: int, end: int, style: Style | None) -> tuple[str, str, Style, bool, bool]:
    """The digits text[at:end] before and after the decimal mark, the marks, whether
    there are separators and whether that is the only way to read it."""
    for pattern, shown, sure in _patterns(style)[1]:
        m = pattern.match(text, at)  # in its place: what stands beside it counts
        if m is None or m.end() != end:
            continue
        body = m.group()
        if shown is None:
            shown = style or STANDARD
            if "." in body and shown.point != ".":
                shown = STANDARD  # 12.50 on a page of 1.234,56
        elif shown.group in ("nb", "ap"):
            mark = m.group(shown.group)
            point = "," if "," in body else "." if "." in body else None
            if point is None:
                point = style.point if style else "." if mark in APOSTROPHES else ","
            shown = Style(mark, point)
        whole, _, frac = body.rpartition(shown.point) if shown.point in body else (body, "", "")
        digits = "".join(c for c in whole if c.isdigit())
        return digits, frac, shown, digits != whole, sure
    raise ValueError(text)


def _numbers(text: str, style: Style | None) -> Iterator[re.Match]:
    return _patterns(style)[0].finditer(text)


def find_number(text: str, index: int, style: Style | None = None) -> tuple[int, int] | None:
    """[start, end) of the number expression in ``text`` that covers ``index``.
    ``style``: how the page writes its numbers, if that is known."""
    norm = text.translate(FULLWIDTH)
    for m in _numbers(norm, style):
        if m.start() <= index < m.end():
            start, end = m.start(), m.end()
            # a lone "(" or ")" belongs to the number only as a pair
            if (m.group("open") is None) != (m.group("close") is None):
                if m.group("open"):
                    start += 1
                else:
                    end -= 1
            return start, end
    return None


def _format(s: str, m: re.Match, full: bool, style: Style | None) -> tuple[Decimal, NumberFormat]:
    parens = bool(m.group("open") and m.group("close"))
    sign = m.group("sign") or m.group("sign2") or ""
    whole, frac, shown, grouped, sure = _read(s, m.start("num"), m.end("num"), style)
    value = Decimal(whole + ("." + frac if frac else ""))
    if parens or (sign != "" and sign in MINUS_SIGNS):
        value = -value
    # Prefix/suffix are copied literally (currency, %, 元 and the spaces around them).
    p_from = m.end("sign") if m.group("sign") else m.end("open") if m.group("open") else m.start()
    p_to = m.start("sign2") if m.group("sign2") else m.start("num")
    suffix = s[m.end("num"):m.start("close") if m.group("close") else m.end()]
    fmt = NumberFormat(grouping=True if grouped else (False if len(whole) >= 4 else None), decimals=len(frac),
                       prefix=s[p_from:p_to], suffix=suffix, negative_parens=parens,
                       minus=sign if sign and sign in MINUS_SIGNS else "-", explicit_plus=sign == "+", fullwidth=full,
                       style=shown, digits=len(whole), code=len(whole) > 1 and whole[0] == "0", unsure=not sure)
    return value, fmt


def parse_format(original: str, style: Style | None = None) -> tuple[Decimal, NumberFormat] | None:
    """Value and style of a number expression, or None if it is not one."""
    full = any(c in original for c in "０１２３４５６７８９")
    s = original.translate(FULLWIDTH).strip()
    m = _patterns(style)[0].fullmatch(s)
    if not m or bool(m.group("open")) != bool(m.group("close")):
        return None
    return _format(s, m, full, style)


def formats(text: str, style: Style | None = None) -> Iterator[tuple[int, int, NumberFormat]]:
    """The numbers in a piece of text, but not the parts of a date, a version or a code."""
    norm = text.translate(FULLWIDTH)
    for m in _numbers(norm, style):
        a, b = m.start("num"), m.end("num")
        if re.search(r"[0-9A-Za-z][-./:]?$|\d,$", norm[:a]) and not m.group("pre") and not m.group("sign") \
                or re.match(r"[-./:,]?\d|[A-Za-z]", norm[b:]):
            continue
        yield m.start(), m.end(), _format(norm, m, False, style)[1]


def page_style(texts: Iterable[str]) -> Style | None:
    """The marks the numbers in these texts are written with; None if they do not tell or do not agree."""
    points: Counter[str] = Counter()
    groups: Counter[tuple[str, bool]] = Counter()
    weak = 0
    for text in texts:
        if not any(c.isdigit() for c in text):
            continue
        for _, _, f in formats(text):
            if f.unsure or f.code:
                continue
            if f.grouping:
                if f.style == STANDARD and not f.decimals and f.digits <= 6:
                    weak += 1  # 1,234: could be decimals
                    continue
                groups[f.style.group, f.style.indian] += 1
                if f.decimals or f.style.group in ".,":
                    points[f.style.point] += 3
            elif f.decimals:
                points[f.style.point] += 1
    if weak and points["."] >= points[","]:
        points["."] += weak
        groups[",", False] += weak
    if not points:  # 1 234 or 1'234 and nothing with decimals
        if not groups:
            return None
        points["." if next(iter(groups))[0] in APOSTROPHES else ","] += 1
    (point, n), *rest = points.most_common()
    if rest and rest[0][1] * 2 >= n:
        return None
    fits = [g for g, _ in groups.most_common() if g[0] != point]
    if (",", True) in fits:  # 1,23,456 and 12,345 are the same way of writing
        return Style(",", ".", True)
    return Style(fits[0][0] if fits else "," if point == "." else "", point)


def decimal_at(text: str) -> int | None:
    """Where the decimal mark of a number stands in it: the last of its commas
    and points, unless that parts thousands."""
    s = text.translate(FULLWIDTH)
    found = [m.start() for m in re.finditer(r"(?<=\d)[.,](?=\d)", s)]
    if not found:
        return s.find(".") if "." in s else None
    at = found[-1]
    if len({s[i] for i in found}) == 1 and (len(found) > 1 or s[at] == "," and re.match(r"\d{3}(?!\d)", s[at + 1:])):
        return None
    return at


# ------------------------------------------------------------------ writing

def _typed(text: str, style: Style = STANDARD) -> tuple[Decimal, str] | None:
    """The value the user typed, in the page's way of writing or the usual one,
    and the separator typed in it ("" if none); None for anything else."""
    s = text.translate(FULLWIDTH).strip()
    s = re.sub(rf"^([(]?[-+−‒–]?)(?:{_PRE})\s?", r"\1", s)
    s = re.sub(rf"\s?(?:{_POST})(?=[)]?$)", "", s).replace("%", "").strip()
    neg = False
    if s.startswith("(") and s.endswith(")"):
        neg, s = True, s[1:-1]
    if s and s[0] in MINUS_SIGNS:
        neg, s = True, s[1:]
    elif s.startswith("+"):
        s = s[1:]
    used = ""
    if style.group in APOSTROPHES and style.group and re.fullmatch(rf"\d{{1,3}}(?:[{APOSTROPHES}]\d{{3}})+(?:[.,]\d+)?", s):
        used, s = style.group, re.sub(f"[{APOSTROPHES}]", "", s)
    if re.search(rf"\d[ {SPACES}]\d", s) and style.group and style.group in SPACES + " ":
        used = style.group
    s = re.sub(rf"[ {SPACES}]", "", s)
    m = None
    if style.point == ",":
        if not used and style.group in (".", "") and re.fullmatch(r"\d{1,3}(?:\.\d{3})+(?:,\d+)?", s):
            used, s = ".", s.replace(".", "")
        if m := re.fullmatch(r"\d*(?:,\d+)?", s):
            s = s.replace(",", ".")
    if m is None or not s:
        if not re.fullmatch(r"\d{1,3}(,\d{3})+(\.\d+)?|\d{1,2}(,\d{2})+,\d{3}(\.\d+)?|\d+(\.\d+)?|\.\d+", s):
            return None
        used = used or ("," if "," in s else "")
        s = s.replace(",", "")
    v = Decimal(s)
    return (-v if neg else v), used


def parse_input(text: str, style: Style = STANDARD) -> Decimal | None:
    """Value the user typed in the number editor. Accepts separators, currency,
    a leading minus or parentheses; returns None for anything else."""
    got = _typed(text, style)
    return got[0] if got else None


MAX_STYLE_DECIMALS = 4  # more than prices and rates are written with: digits of a calculation


def _decimals(value: Decimal, fmt: NumberFormat) -> int:
    """How many decimals the new number gets: the original's, so that 98765.4
    becomes 98,765.40, but never fewer than typed; and exactly those typed when
    the original's are no format, or the typed ones end in a zero nobody types
    without meaning it (5.10 for 4.1250)."""
    typed = max(0, -value.as_tuple().exponent)
    if fmt.decimals > MAX_STYLE_DECIMALS or (typed >= 2 and value.as_tuple().digits[-1] == 0):
        return typed
    return max(fmt.decimals, typed)


def _grouped(whole: str, style: Style) -> str:
    head, last = whole[:-3], whole[-3:]
    size = 2 if style.indian else 3
    parts = [head[max(0, i - size):i] for i in range(len(head), 0, -size)][::-1]
    return style.group.join([*parts, last])


def apply_format(value: Decimal, fmt: NumberFormat, group_if_unknown: bool = False) -> str:
    decimals = _decimals(value, fmt)
    q = Decimal(1).scaleb(-decimals)
    with localcontext() as ctx:  # default precision (28 digits) is too small for long numbers
        ctx.prec = max(28, len(value.as_tuple().digits) + decimals + 2)
        mag = abs(value).quantize(q)
    whole, _, frac = f"{mag:.{decimals}f}".partition(".")
    if fmt.grouping if fmt.grouping is not None else group_if_unknown:
        whole = _grouped(whole, fmt.style)
    body = whole + (fmt.style.point + frac if frac else "")
    negative = value < 0
    if negative and fmt.negative_parens:
        out = f"({fmt.prefix}{body}{fmt.suffix})"
    else:
        sign = fmt.minus if negative else ("+" if fmt.explicit_plus else "")
        out = f"{sign}{fmt.prefix}{body}{fmt.suffix}"
    return out.translate(TO_FULLWIDTH) if fmt.fullwidth else out


def reformat(original: str, typed: str, seen: Seen | None = None) -> str | None:
    """New text for a number edit: ``typed`` written in the style of ``original``
    and, where that does not tell, of the numbers around it (``seen``).
    None if either is not a number (the caller then edits as plain text)."""
    seen = seen or Seen()
    parsed = parse_format(original, seen.style)
    if parsed is None:
        return None
    fmt = parsed[1]
    got = _typed(typed, fmt.style)
    if got is None or fmt.code or re.match(r"\D*0\d", typed.translate(FULLWIDTH)):
        return None
    value, used = got
    if fmt.unsure and not re.search(r"[.,．，]", typed):
        return apply_format(value, replace(fmt, decimals=0, grouping=False))
    amount = fmt.amount
    if fmt.decimals and not (fmt.prefix + fmt.suffix).strip() and parsed[0].as_tuple().digits[-1] \
            and seen.column.as_needed(fmt.decimals):  # (a zero at its end, or a currency, tells of a fixed number)
        fmt = replace(fmt, decimals=0)
    digits = len(str(int(abs(value))))
    group = fmt.grouping
    if digits < 4:
        group = False
    elif group is None:
        group = bool(used) or bool(seen.groups(digits, fmt.style.group, amount))
        if used and not fmt.style.group:
            fmt = replace(fmt, style=replace(fmt.style, group=used))
    elif group and digits == 4 and fmt.digits > 4:  # 12.500 becoming 1250, not 1.250, where those have none
        group = seen.groups(4, fmt.style.group, True) is not False
    elif not group and fmt.digits == 4 and digits > 4:
        for c in (seen.column, seen.page) if amount else (seen.column,):
            if c.more[0] and not c.more[1] and not c.four[0] and (c.four[1] or fmt.style.group != ","):
                group = True
    return apply_format(value, replace(fmt, grouping=bool(group and fmt.style.group)))
