"""ADR 0012: a scanned page rebuilt as PDF text."""

from reglyph_core.rpc.server import _on_grid, _page_pitch


def test_typewriter_lines_get_columns_and_spaces():
    pitch = 19.4
    # "TYPE : YS150" on a typewriter: OCR places the letters roughly (±3 px)
    cols = [0, 1, 2, 3, 5, 7, 8, 9, 10, 11, 12]
    xs = [100 + pitch * k + (3, -2, 1, -3, 2, 0, -1, 3, -2, 1, 0)[i] for i, k in enumerate(cols)]
    first, ks = _on_grid(xs, pitch)
    assert ks == cols and abs(first - 100) < 2


def test_proportional_lines_are_not_typewritten():
    # "Description of Goods" in a book face: steps of 8 to 28 px
    xs = [597, 626, 640, 654, 668, 682, 696, 710, 724, 738, 759, 787, 802, 837, 858, 879, 893, 913]
    assert _on_grid(xs, 19.4) is None


def test_page_pitch_found_from_typed_lines_not_from_half_of_it():
    pitch, lines = 19.4, []
    for start, cols in ((210, [0, 1, 2, 3, 5, 6, 8, 9, 10, 11, 12]), (513, [0, 1, 2, 3, 5, 7, 8, 9, 10, 11, 12, 13]),
                        (1396, list(range(13)) + list(range(14, 27)))):
        lines.append([start + pitch * k for k in cols])
    assert abs(_page_pitch(lines, 28) - pitch) < 0.3
    assert _page_pitch([[100, 117, 141, 150, 178, 186, 212]], 28) == 0.0


def test_spaces_put_back_where_letters_stand_apart():
    from reglyph_core.rpc.server import _with_gaps

    chars = list("SAMEASCONSIGNEE")
    xs = [0, 10, 20, 30, 55, 65, 90, 100, 110, 120, 130, 140, 150, 160, 170]
    assert _with_gaps("".join(chars), chars, xs) == "SAME AS CONSIGNEE"
    assert _with_gaps("SAME AS", list("SAMEAS"), [0, 10, 20, 30, 55, 65]) == "SAME AS"
