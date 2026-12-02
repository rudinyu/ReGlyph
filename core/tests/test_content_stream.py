from reglyph_core.document.pdf.content_stream import (encode_string_token, show_strings,
                                                      tokenize)
from reglyph_core.document.pdf.font_codec import parse_tounicode


def test_literal_string_escapes_and_nesting():
    toks = list(tokenize(rb"(a\(b\)c (nested) \101\n\\) Tj"))
    assert toks[0].kind == "str"
    assert toks[0].value == b"a(b)c (nested) A\n\\"
    assert toks[1].value == b"Tj"


def test_hex_string_with_whitespace_and_odd_length():
    (t, _) = list(tokenize(b"<00 12 a3 0> Tj"))
    assert t.value == bytes([0x00, 0x12, 0xA3, 0x00])  # odd digit count pads with 0


def test_inline_image_data_is_skipped():
    data = b"BI /W 2 /H 1 /BPC 8 /CS /G ID \x28\x29\x00EIx EI\nBT /F1 9 Tf (hi) Tj ET"
    shows, _ = show_strings([data])
    assert [s.token.value for s in shows] == [b"hi"]


def test_tj_array_font_state_and_q_restore():
    data = (b"q BT /F1 9 Tf [(ab) -120 <0001>] TJ ET Q "
            b"BT (cd) Tj ET q /F2 8 Tf Q BT (ef) ' ET")
    shows, notes = show_strings([data])
    assert [(s.token.value, s.font_resource, s.operator) for s in shows] == [
        (b"ab", "F1", "TJ"), (b"\x00\x01", "F1", "TJ"), (b"cd", None, "Tj"), (b"ef", None, "'")]
    assert notes == []


def test_font_state_carries_across_content_streams():
    shows, _ = show_strings([b"BT /F3 10 Tf", b"(x) Tj ET"])
    assert shows[0].font_resource == "F3" and shows[0].stream_index == 1


def test_token_spans_point_at_original_bytes():
    data = b"BT /F1 9 Tf (abc) Tj <0102> Tj ET"
    shows, _ = show_strings([data])
    assert data[shows[0].token.start:shows[0].token.end] == b"(abc)"
    assert data[shows[1].token.start:shows[1].token.end] == b"<0102>"


def test_encode_preserves_syntax():
    shows, _ = show_strings([b"BT /F 1 Tf (a) Tj <00ff> Tj ET"])
    assert encode_string_token(shows[0].token, b"(\x01") == rb"(\(\001)"
    assert encode_string_token(shows[1].token, b"\x00\x10") == b"<0010>"


def test_tounicode_bfchar_and_bfrange():
    cmap = b"""
    2 beginbfchar
    <0003> <0020>
    <0011> <0030>
    endbfchar
    2 beginbfrange
    <0012> <0014> <0031>
    <0020> <0021> [<91D1> <984D>]
    endbfrange
    """
    m = parse_tounicode(cmap)
    assert m[0x03] == " " and m[0x11] == "0"
    assert [m[c] for c in (0x12, 0x13, 0x14)] == ["1", "2", "3"]
    assert m[0x20] == "金" and m[0x21] == "額"


def test_damaged_streams_never_hang_or_crash():
    """Found by fuzzing (phase 10): a stray ")" stopped the tokenizer from advancing."""
    from reglyph_core.document.pdf.content_stream import show_strings, text_ops, tokenize

    for data in (b"BT /F1 12 Tf ) (Hi) Tj ET", b"BT ] (Hi) Tj ET", b"BT /F1 12 Tf [(a) 5 (b)]] TJ ) ET"):
        toks = list(tokenize(data))
        assert len(toks) < 20
        ops, _ = text_ops([data])
        assert [o.operator for o in ops] in (["Tj"], ["TJ"])
        show_strings([data])


def test_damaged_width_arrays_are_read_up_to_the_damage():
    """Found by fuzzing (phase 10)."""
    from reglyph_core.document.pdf.font_codec import _parse_w_array

    assert _parse_w_array("[1 [500 600] 10 12 700]") == {1: 500.0, 2: 600.0, 10: 700.0, 11: 700.0, 12: 700.0}
    assert _parse_w_array("[1 [500 600] 10") == {1: 500.0, 2: 600.0}  # truncated
    assert _parse_w_array("[1 [500") == {}  # unterminated inner array: nothing safe to keep
    assert _parse_w_array("[0 999999999 500]") == {}  # absurd range: ignored, not allocated
