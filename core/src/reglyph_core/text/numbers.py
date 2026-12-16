"""Number edit mode (architecture plan section 12).

When the user edits a number, ReGlyph keeps the way the original was written:
thousands separators, number of decimals, currency symbol and its position,
percent sign, negative style (minus sign or parentheses) and full-width
digits. ``parse_format`` reads the style from the original text and
``apply_format`` writes a new value in that style.

The edited value itself is never rounded silently: if the user types more
decimals than the original had, the original's decimal count is widened. Nor are
decimals added against what was typed: 297029.70 in place of 99009.900990099 (the
raw result of a division, not a format) stays as it is.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, localcontext

FULLWIDTH = str.maketrans("０１２３４５６７８９，．－＋％", "0123456789,.-+%")
TO_FULLWIDTH = str.maketrans("0123456789,.-+%", "０１２３４５６７８９，．－＋％")
MINUS_SIGNS = "-−‒–－"

CURRENCY = ("NT$", "US$", "HK$", "RMB", "NTD", "USD", "TWD", "CNY", "$", "¥", "￥", "€", "£", "元", "圓")

_NUMBER_RE = re.compile(
    r"(?P<open>\()?"
    r"(?P<sign>[-+−‒–])?"
    r"(?:(?P<pre>NT\$|US\$|HK\$|RMB|NTD|USD|TWD|CNY|[$¥￥€£])\s?)?"
    r"(?P<sign2>[-+−‒–])?"
    r"(?P<int>\d{1,3}(?:,\d{3})+|\d+)"
    r"(?:\.(?P<frac>\d+))?"
    r"(?:\s?(?P<pct>%))?"
    r"(?:\s?(?P<post>元|圓))?"
    r"(?P<close>\))?"
)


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


def find_number(text: str, index: int) -> tuple[int, int] | None:
    """[start, end) of the number expression in ``text`` that covers ``index``."""
    norm = text.translate(FULLWIDTH)
    for m in _NUMBER_RE.finditer(norm):
        if m.start("int") <= index < m.end() or m.start() <= index < m.end():
            start, end = m.start(), m.end()
            # a lone "(" or ")" belongs to the number only as a pair
            if (m.group("open") is None) != (m.group("close") is None):
                if m.group("open"):
                    start += 1
                else:
                    end -= 1
            return start, end
    return None


def parse_format(original: str) -> tuple[Decimal, NumberFormat] | None:
    """Value and style of a number expression, or None if it is not one."""
    full = any(c in original for c in "０１２３４５６７８９")
    s = original.translate(FULLWIDTH).strip()
    m = _NUMBER_RE.fullmatch(s)
    if not m:
        return None
    parens = bool(m.group("open") and m.group("close"))
    if bool(m.group("open")) != bool(m.group("close")):
        return None
    sign = m.group("sign") or m.group("sign2") or ""
    digits = m.group("int").replace(",", "") + ("." + m.group("frac") if m.group("frac") else "")
    try:
        value = Decimal(digits)
    except InvalidOperation:
        return None
    negative = parens or (sign != "" and sign in MINUS_SIGNS)
    if negative:
        value = -value
    # Prefix/suffix are copied literally (currency, %, 元 and the spaces around them).
    p_from = m.end("sign") if m.group("sign") else (m.end("open") if m.group("open") else 0)
    p_to = m.start("sign2") if m.group("sign2") else m.start("int")
    pre = s[p_from:p_to]
    num_end = m.end("frac") if m.group("frac") else m.end("int")
    suffix = s[num_end:m.start("close") if m.group("close") else m.end()]
    int_digits = m.group("int").replace(",", "")
    grouping = True if "," in m.group("int") else (False if len(int_digits) >= 4 else None)
    fmt = NumberFormat(grouping=grouping, decimals=len(m.group("frac") or ""), prefix=pre, suffix=suffix,
                       negative_parens=parens, minus=sign if sign and sign in MINUS_SIGNS else "-",
                       explicit_plus=sign == "+", fullwidth=full)
    return value, fmt


def parse_input(text: str) -> Decimal | None:
    """Value the user typed in the number editor. Accepts separators, currency,
    a leading minus or parentheses; returns None for anything else."""
    s = text.translate(FULLWIDTH).strip()
    for c in CURRENCY:
        s = s.replace(c, "")
    s = s.replace(" ", "").replace("%", "")
    neg = False
    if s.startswith("(") and s.endswith(")"):
        neg, s = True, s[1:-1]
    if s and s[0] in MINUS_SIGNS:
        neg, s = True, s[1:]
    elif s.startswith("+"):
        s = s[1:]
    if not re.fullmatch(r"\d{1,3}(,\d{3})+(\.\d+)?|\d+(\.\d+)?|\.\d+", s):
        return None
    v = Decimal(s.replace(",", ""))
    return -v if neg else v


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


def apply_format(value: Decimal, fmt: NumberFormat, group_if_unknown: bool = False) -> str:
    decimals = _decimals(value, fmt)
    q = Decimal(1).scaleb(-decimals)
    with localcontext() as ctx:  # default precision (28 digits) is too small for long numbers
        ctx.prec = max(28, len(value.as_tuple().digits) + decimals + 2)
        mag = abs(value).quantize(q)
    group = fmt.grouping if fmt.grouping is not None else group_if_unknown
    body = f"{mag:,.{decimals}f}" if group else f"{mag:.{decimals}f}"
    negative = value < 0
    if negative and fmt.negative_parens:
        out = f"({fmt.prefix}{body}{fmt.suffix})"
    else:
        sign = fmt.minus if negative else ("+" if fmt.explicit_plus else "")
        out = f"{sign}{fmt.prefix}{body}{fmt.suffix}"
    return out.translate(TO_FULLWIDTH) if fmt.fullwidth else out


def reformat(original: str, typed: str) -> str | None:
    """New text for a number edit: ``typed`` written in the style of ``original``.
    None if either is not a number (the caller then edits as plain text)."""
    parsed = parse_format(original)
    value = parse_input(typed)
    if parsed is None or value is None:
        return None
    # When the original cannot show grouping, follow what the user typed.
    return apply_format(value, parsed[1], group_if_unknown="," in typed.translate(FULLWIDTH))
