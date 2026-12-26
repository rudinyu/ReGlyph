"""Number edit mode keeps the original's formatting (plan section 12)."""

import pytest

from reglyph_core.text.numbers import Seen, Style, decimal_at, find_number, page_style, parse_input, reformat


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


# ------------------------------------------------------------------ other ways of writing numbers

@pytest.mark.parametrize("original,typed,expected", [
    ("1.234,56", "2345.67", "2.345,67"),            # typed either way
    ("1.234,56", "2.345,67", "2.345,67"),
    ("1.234,56 €", "980", "980,00 €"),
    ("1.234.567", "2345678", "2.345.678"),
    ("R$ 1.250,00", "3500", "R$ 3.500,00"),
    ("99,50 €", "120,75", "120,75 €"),
    ("99,50 €", "1.250,75", "1.250,75 €"),
    ("1 234,56", "12345,6", "12 345,60"),
    ("1\u202f234,56 €", "2 345,67", "2\u202f345,67 €"),
    ("1\u00a0234\u00a0567", "7654321", "7\u00a0654\u00a0321"),
    ("1'234.50", "2345.5", "2'345.50"),
    ("1’234.50", "1'000'000", "1’000’000.00"),
    ("12,34,567", "123456789", "12,34,56,789"),
    ("₹1,23,456.00", "2345", "₹2,345.00"),
    ("₩1,250", "3500", "₩3,500"),
    ("Rs. 1,250", "3500", "Rs. 3,500"),
    ("1.234", "2345", "2345"),                      # more or less than two? as typed
    ("1.234", "2.345", "2.345"),
])
def test_reformat_in_other_styles(original, typed, expected):
    assert reformat(original, typed) == expected


@pytest.mark.parametrize("original,typed", [("0912345678", "0987654321"), ("007", "008"), ("1250", "0912345678"),
                                            ("00-12", "0013"), ("99,50", "1,2,3")])
def test_codes_are_left_as_typed(original, typed):
    assert reformat(original, typed) is None


def test_the_dash_of_a_code_or_a_date_is_no_minus():
    for text, at, number in (("AB-12345678", 5, "12345678"), ("02-12345678", 5, "12345678"),
                             ("2026-12-24", 6, "12"), ("金額-500", 4, "-500"), ("USD-500", 5, "USD-500")):
        s, e = find_number(text, at)
        assert text[s:e] == number


def test_words_that_end_in_a_currency_code_are_not_one():
    s, e = find_number("FORM 12", 5)
    assert "FORM 12"[s:e] == "12"


@pytest.mark.parametrize("text,at,style,number", [
    ("Total 1.234,56 EUR", 7, None, "1.234,56 EUR"),
    ("Total 1 234,56 €", 8, None, "1 234,56 €"),
    ("1'234.50", 0, None, "1'234.50"),
    ("第1,2條", 1, None, "1"),                       # a list, not a decimal comma
    ("99,50", 0, Style(".", ","), "99,50"),
    ("12 500", 0, None, "12"),                      # two numbers, unless the page writes them so
    ("12 500", 0, Style(" ", ","), "12 500"),
])
def test_find_number_in_other_styles(text, at, style, number):
    s, e = find_number(text, at, style)
    assert text[s:e] == number


@pytest.mark.parametrize("texts,style", [
    (["1,234.56", "980"], Style()),
    (["單價 1,250", "980"], Style()),
    (["1.234,56", "99,50 €"], Style(".", ",")),
    (["99,50 €", "7,00 €"], Style("", ",")),
    (["1'234.50", "12.50"], Style("'", ".")),
    (["1\u00a0234", "12,5 %"], Style("\u00a0", ",")),
    (["1,23,456.00", "12,345.00"], Style(",", ".", True)),
    (["2026-12-24", "24.12.2026", "v1.25.3", "0912345678", "980"], None),
    (["1.234,56", "1,234.56"], None),               # they do not agree
])
def test_the_page_tells_how_it_writes_numbers(texts, style):
    assert page_style(texts) == style


@pytest.mark.parametrize("text,at", [("1,234.56", 5), ("1.234,56", 5), ("1,234", None), ("1,234,567", None),
                                     ("99,5", 2), ("3.50", 1), ("980", None), ("1'234.50", 5)])
def test_decimal_at(text, at):
    assert decimal_at(text) == at


def around(*column, page=(), style=None):
    from reglyph_core.text.numbers import formats
    seen = Seen(style or page_style([*column, *page]))
    for texts, count in ((column, seen.column), (page, seen.page)):
        for t in texts:
            for _, _, f in formats(t, seen.style):
                count.add(f)
    return seen


@pytest.mark.parametrize("original,typed,seen,expected", [
    ("980", "1250", around("1,200", "12,000"), "1,250"),
    ("980", "1250", around("1200", "3500"), "1250"),
    ("980", "1250", around("450"), "1250"),                                       # nothing tells
    ("980", "1250", around("1200", page=("1,200.00",)), "1250"),                  # the column first
    ("980.00", "1250", around(page=("1,200.00",)), "1,250.00"),
    ("$980", "1250", around(page=("$1,200",)), "$1,250"),
    ("980", "1250", around(page=("1,200.00",)), "1250"),                          # a bare number may be a code
    ("980", "1250", around("1200", "1,300"), "1250"),                             # they do not agree
    ("980,00", "1250", around("1200,00", "12.500,00"), "1250,00"),                # Spanish: from five digits on
    ("980,00", "12500", around("1200,00", "12.500,00"), "12.500,00"),
    ("1200,00", "12500", around("1300,00", "12.500,00"), "12.500,00"),
    ("12.500,00", "1250", around("1300,00"), "1250,00"),
    ("980,00", "1250", around("12.500,00"), "1250,00"),                           # Spanish or German? as typed
    ("980,00", "1250", around("1.200,00"), "1.250,00"),
    ("1.234", "2345", around("1.200,00"), "2.345"),
    ("1.234", "2.5", around("1,200.00"), "2.500"),
    ("12,345", "234567", around("1,23,456.00"), "2,34,567"),
    ("2026", "2027", around("1,200", "12,000"), "2027"),
    ("12345678", "87654321", around("1,200", "12,000"), "87654321"),
])
def test_what_the_original_leaves_open_the_numbers_around_it_answer(original, typed, seen, expected):
    assert reformat(original, typed, seen) == expected
