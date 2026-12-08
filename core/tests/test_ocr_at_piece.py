"""Clicking a line picks the piece of it under the click.

Recognition splits a detected line at wide gaps; ocr.at used to offer the
first piece, which on a contract was a comma read as nothing, so clicking
anywhere on the line said there was no text.
"""

from reglyph_core.rpc.server import _piece_at


def _ln(text, x0, x1, y0=67.0, y1=79.0):
    return {"text": text, "quad": [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]}


LINE = [_ln("", 21, 26), _ln("如", 31, 42), _ln("《企业财税综合服务协议》", 48, 180), _ln("终止或解除，", 186, 250)]


def test_the_piece_under_the_click():
    assert _piece_at(LINE, (100, 73))["text"] == "《企业财税综合服务协议》"
    assert _piece_at(LINE, (35, 73))["text"] == "如"
    assert _piece_at(LINE, (200, 73))["text"] == "终止或解除，"


def test_a_blank_piece_is_never_offered():
    assert _piece_at(LINE, (23, 73))["text"] == "如"  # the comma read as nothing: the nearest real piece
    assert _piece_at([_ln("", 21, 26), _ln(" ", 30, 40)], (23, 73)) is None


def test_between_pieces_the_nearest_one():
    assert _piece_at(LINE, (185, 73))["text"] == "终止或解除，"
    assert _piece_at(LINE, (46, 73))["text"] == "《企业财税综合服务协议》"
    assert _piece_at([], (10, 10)) is None
