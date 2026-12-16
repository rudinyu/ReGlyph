"""Number edit mode keeps the original's formatting (plan section 12)."""

import pytest

from reglyph_core.text.numbers import find_number, parse_input, reformat


@pytest.mark.parametrize("original,typed,expected", [
    ("12,345.67", "98765.4", "98,765.40"),          # grouping and 2 decimals kept
    ("12,345.67", "1.005", "1.005"),                # more decimals typed: widened, not rounded
    ("1234", "56789", "56789"),                     # no grouping stays without
    ("NT$ 1,200", "-3500", "-NT$ 3,500"),
    ("NT$1,200", "980", "NT$980"),
    ("(1,234.00)", "-99", "(99.00)"),               # accounting negatives
    ("(1,234.00)", "50", "50.00"),
    ("45%", "7.25", "7.25%"),
    ("1,000元", "2000000", "2,000,000元"),
    ("−12", "-8", "−8"),                            # keeps U+2212 minus
    ("１２，３４５", "678", "６７８"),               # full-width digits stay full-width
    ("+3.5", "-1", "-1.0"),
    ("2026", "2027", "2027"),
    ("$5", "1,250", "$1,250"),
    ("99009.900990099", "297029.70", "297029.70"),  # digits of a division are no format to keep
    ("99009.900990099", "5", "5"),
    ("99,009.900990099", "297029.7", "297,029.7"),
    ("1.250", "3.50", "3.50"),                      # a typed final zero is meant
    ("1.250", "3.5", "3.500"),
])
def test_reformat(original, typed, expected):
    assert reformat(original, typed) == expected


@pytest.mark.parametrize("typed", ["abc", "1.2.3", "12,34", "", "--5"])
def test_rejects_non_numbers(typed):
    assert parse_input(typed) is None
    assert reformat("1,234", typed) is None


def test_find_number_covers_currency_and_unit():
    text = "合計 NT$ 12,345.67 元整"
    s, e = find_number(text, text.index("3"))
    assert text[s:e] == "NT$ 12,345.67 元"
    assert find_number("沒有數字", 1) is None
    t = "第(3)項"
    s, e = find_number(t, 2)
    assert t[s:e] == "(3)"
