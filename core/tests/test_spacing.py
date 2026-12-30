"""Letters set apart (or together) by the numbers of a TJ array keep their places
when the text around them changes (``document.pdf.spacing``)."""

from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest

from reglyph_core.document.pdf.editor import Anchor, EditStatus, Layout, PdfEditor, TextStyle
from reglyph_core.document.pdf.spacing import respace, tracking

SIZE = 20
HELV = pymupdf.Font("helv")
EVEN = "BT /helv 20 Tf 50 200 Td [(A)-82(B)-87(C)-82(D)-80(E)] TJ [-4000(|)] TJ ET"  # spaced letters, then a mark


def page(content: str) -> pymupdf.Document:
    d = pymupdf.open()
    p = d.new_page(width=400, height=300)
    p.insert_text((1, 1), " ", fontname="helv")
    d.update_stream(p.get_contents()[0], content.encode())
    return d


def places(d) -> list[tuple[str, float]]:
    return [(chr(c[0]), c[2][0]) for s in d[0].get_texttrace() for c in s["chars"]]


def gaps(d) -> list[float]:
    """What stands between the characters beyond their widths, in 1/1000 of the size."""
    p = places(d)
    return [round((b - a) / SIZE * 1000 - HELV.glyph_advance(ord(ch)) * 1000)
            for (ch, a), (_c, b) in zip(p, p[1:])]


def edit(content: str, old: str, new: str, layout=Layout.ALIGN_LEFT, fallback: bool = False, **kw):
    d = page(content)
    fonts = None
    if fallback:
        from reglyph_core.fonts.embed import FallbackFonts
        from reglyph_core.fonts.index import FontIndex, bundled_font_dir

        index = FontIndex(Path(kw.pop("tmp")) / "f.sqlite", [bundled_font_dir()])
        index.rebuild()
        if not list(bundled_font_dir().glob("*.otf")):
            pytest.skip("bundled fonts not fetched")
        fonts = FallbackFonts(d, index)
    e = PdfEditor(d, fonts)
    text = e.op_text(0, 0)
    at = text.index(old)
    before = places(d)
    out = e.replace(Anchor(0, 0, at, at + len(old), old), new, layout, **kw)
    assert out.status == EditStatus.OK, out
    return d, before, places(d)


def test_the_other_letters_of_a_spaced_word_stay_where_they_are():
    d, before, after = edit(EVEN, "ABCDE", "ABDDE")  # C and D are equally wide
    assert [c for c, _ in after] == list("ABDDE|")
    assert [x for _, x in after] == pytest.approx([x for _, x in before], abs=0.01)


def test_a_letter_more_or_less_keeps_the_words_spacing():
    d, before, after = edit(EVEN, "ABCDE", "ABCXDE")
    assert "".join(c for c, _ in after) == "ABCXDE|"
    assert all(-90 < -g < -75 for g in gaps(d)[:5]), gaps(d)
    assert after[-1][1] == pytest.approx(before[-1][1], abs=0.01)  # what follows does not move
    d, before, after = edit(EVEN, "ABCDE", "ABE")
    assert "".join(c for c, _ in after) == "ABE|" and all(75 < g < 90 for g in gaps(d)[:2]), gaps(d)
    d, _, _ = edit(EVEN, "ABCDE", "HKNRTU")  # nothing stays
    assert all(75 < g < 90 for g in gaps(d)[:5]), gaps(d)


def test_one_letter_replaced_by_two_takes_the_spacing_of_the_line():
    d, _, after = edit(EVEN, "C", "II")
    assert "".join(c for c, _ in after) == "ABIIDE|" and 75 < gaps(d)[2] < 90, gaps(d)


def test_kerning_of_a_pair_is_not_taken_over_by_another():
    d, before, after = edit("BT /helv 20 Tf 50 200 Td [(TA)80(VERN)] TJ ET", "TAVERN", "TANERN")
    assert gaps(d)[:5] == [0, 0, 0, 0, 0]
    d, before, after = edit("BT /helv 20 Tf 50 200 Td [(TA)80(VERN)] TJ ET", "TAVERN", "TAVEEN")
    assert gaps(d)[:5] == [0, -80, 0, 0, 0]


def test_words_apart_by_a_number_stay_apart():
    content = "BT /helv 20 Tf 50 200 Td [(One)-600(two)-500(six)] TJ ET"
    d, _, after = edit(content, "Onetwosix", "Onetensix")
    assert gaps(d)[2] == 600 and gaps(d)[5] == 500, gaps(d)
    d, _, _ = edit(content, "Onetwosix", "Onestwosix")  # a letter more: the blank comes after it
    assert gaps(d)[2:4] == [0, 600], gaps(d)
    d, _, _ = edit(content, "Onetwosix", "One twosix")  # a real blank takes its place
    assert gaps(d)[2:4] == [0, 0] and gaps(d)[6] == 500, gaps(d)


def test_the_blanks_of_a_justified_line_keep_their_width():
    content = "BT /helv 20 Tf 50 200 Td [(one )-150(two )-150(six)] TJ ET"
    d, _, _ = edit(content, "one two six", "one ten six")
    assert gaps(d)[3] == 150 and gaps(d)[7] == 150, gaps(d)


@pytest.mark.parametrize("layout", [Layout.ALIGN_RIGHT, Layout.ALIGN_CENTER, Layout.ALIGN_DECIMAL])
def test_spaced_digits_line_up_as_before(layout):
    content = "BT /helv 20 Tf 50 200 Td [(1)-100(2)-100(.)-100(5)] TJ [-4000(|)] TJ ET"
    d, before, after = edit(content, "12.5", "17.5", layout)
    assert [x for _, x in after] == pytest.approx([x for _, x in before], abs=0.01)
    d, before, after = edit(content, "12.5", "712.5", layout)
    if layout != Layout.ALIGN_CENTER:
        assert [x for _, x in after[1:]] == pytest.approx([x for _, x in before], abs=0.01)
    assert after[-1][1] == pytest.approx(before[-1][1], abs=0.01) and all(g == 100 for g in gaps(d)[:3])


def test_a_new_colour_or_size_keeps_the_spacing():
    d, before, after = edit(EVEN, "ABCDE", "ABCDE", style=TextStyle(color=(1.0, 0.0, 0.0)))
    assert [x for _, x in after] == pytest.approx([x for _, x in before], abs=0.02)
    d, before, after = edit(EVEN, "ABCDE", "ABCDE", style=TextStyle(width=0.5))
    assert [x - 50 for _, x in after[:5]] == pytest.approx([(x - 50) / 2 for _, x in before[:5]], abs=0.02)
    assert after[-1][1] == pytest.approx(before[-1][1], abs=0.02)


def test_lines_of_a_box_end_without_the_spacing_after_them():
    d, _, after = edit(EVEN, "ABCDE", "ABC\nDE", Layout.ALIGN_RIGHT, allow_overflow=True)
    ends = [after[k][1] + HELV.glyph_advance(ord(after[k][0])) * SIZE for k in (2, 4)]
    assert ends[0] == pytest.approx(ends[1], abs=0.05)


def test_another_font_takes_the_spacing_too(tmp_path):
    d, before, after = edit(EVEN, "ABCDE", "AB漢DE", fallback=True, tmp=tmp_path)
    p = [(c, x) for c, x in after if c != "|"]
    assert "".join(c for c, _ in p) == "AB漢DE" and after[-1][1] == pytest.approx(before[-1][1], abs=0.05)
    spans = [c for s in d[0].get_texttrace() for c in s["chars"] if chr(c[0]) == "漢"]
    han = next(x for c, x in p if c == "漢")
    assert spans and next(x for c, x in p if c == "D") - han == pytest.approx(1.082 * SIZE, abs=0.1)


def test_letters_move_together_before_the_text_is_said_not_to_fit():
    content = "BT /helv 20 Tf 50 200 Td [(H)-200(H)-200(H)-200(H)] TJ [-400(|)] TJ ET"
    for layout in (Layout.ALIGN_LEFT, Layout.ALIGN_CENTER):
        d, before, after = edit(content, "HHHH", "HHHHH", layout)  # 922 more, 400 free and 800 between the letters
        assert after[-1][1] == pytest.approx(before[-1][1], abs=0.01)
        assert len({round(g / 5) for g in gaps(d)[:4]}) == 1 and 0 < gaps(d)[0] < 200, gaps(d)  # evenly
    d, _, _ = edit(content, "HHHH", "HHIHH")  # no more than it takes
    assert 100 < gaps(d)[0] < 200, gaps(d)
    e = PdfEditor(page(content))
    out = e.replace(Anchor(0, 0, 0, 4, "HHHH"), "HHHHHHH")
    assert out.status == EditStatus.OVERFLOW


def test_common_spacing():
    assert tracking([]) == 0 and tracking([80, 82, 87]) == 82 and tracking([0, 0, -80, 0]) == 0
    assert tracking([-80]) == 0 and tracking([80]) == 80 and tracking([600]) == 0  # kerning; spacing; a blank
    assert tracking([10, 200, -90, 400]) == 0  # nothing in common
    # a substitute font's letters do not take the kerning of the old ones
    assert respace(list("AVE"), [-80, 0, 0], "AVE", [False] * 3, 0.0, exact=False) == [0, 0, 0]
    assert respace(list("AVE"), [-80, 0, 0], "AVE", [False] * 3, 0.0, exact=True) == [-80, 0, 0]
